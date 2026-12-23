"""Resilience of the Project Dodo polling loop."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import trio

import support  # noqa: F401  (sets up sys.path for the vendored modules)
from acnh_bridge.bridge import (
    Bridge,
    choose_network_id,
    resolve_network_id,
    select_channel,
)
from acnh_bridge.config import BridgeOptions
from acnh_bridge.display import BridgeDisplay


def make_options() -> BridgeOptions:
    return BridgeOptions(
        port="COM1",
        keys=Path("prod.keys"),
        passphrase_file=Path(".acnh_ldn_passphrase.hex"),
        profile="loopback",
        game_ip="127.0.0.1",
        control_ip="127.0.0.1",
        switch_ip="169.254.49.2",
        game_private_ip="127.0.0.1",
        mitm_port=11452,
        pia_port=12345,
    )


class ScanResilienceTests(unittest.TestCase):
    @mock.patch("acnh_bridge.bridge.log")
    def test_reset_socket_is_a_miss_not_a_crash(self, _log: mock.Mock) -> None:
        bridge = Bridge(make_options(), b"\0" * 16)
        reset = ConnectionResetError(10054, "reset by peer")
        with mock.patch("ldn_bridge.emulator_link.scan", side_effect=reset):
            current = trio.run(bridge._scan_game)

        self.assertIsNone(current)
        self.assertIn("scan", bridge.logged_errors)
        self.assertEqual(_log.call_count, 1)

    @mock.patch("acnh_bridge.bridge.log")
    def test_a_successful_scan_clears_the_report(self, _log: mock.Mock) -> None:
        bridge = Bridge(make_options(), b"\0" * 16)
        bridge.logged_errors.add("scan")
        with mock.patch("ldn_bridge.emulator_link.scan", return_value="session"):
            current = trio.run(bridge._scan_game)

        self.assertEqual(current, "session")
        self.assertNotIn("scan", bridge.logged_errors)
        _log.assert_not_called()

    def test_initial_scan_reports_a_dead_endpoint(self) -> None:
        bridge = Bridge(make_options(), b"\0" * 16)
        reset = ConnectionResetError(10054, "reset by peer")
        with (
            mock.patch("ldn_bridge.emulator_link.scan", side_effect=reset),
            self.assertRaises(SystemExit) as caught,
        ):
            trio.run(bridge._read_session)

        self.assertIn("Could not reach Project Dodo", str(caught.exception))


class ChannelSelectionTests(unittest.TestCase):
    def test_only_the_shared_channels_are_kept(self) -> None:
        for channel in (1, 6, 11):
            self.assertEqual(select_channel(channel), channel)

    def test_every_other_channel_falls_back(self) -> None:
        for channel in (0, 2, 5, 13, 14, 36, 40, 44, 48, 149):
            self.assertEqual(select_channel(channel), 6)

    def test_every_choice_passes_the_ldn_stack_check(self) -> None:
        import ldn

        for channel in (0, 1, 2, 6, 11, 13, 36, 149):
            param = ldn.CreateNetworkParam()
            param.keys = {"a": b"b"}
            param.channel = select_channel(channel)
            param.check()


class ControlTargetTests(unittest.TestCase):
    def test_the_control_address_is_tried_first_then_the_game_address(self) -> None:
        options = make_options()
        options.control_ip = "192.168.1.20"
        bridge = Bridge(options, b"\0" * 16)

        self.assertEqual(bridge._control_targets(), ["192.168.1.20", "127.0.0.1"])

    def test_one_target_when_both_addresses_are_the_same(self) -> None:
        bridge = Bridge(make_options(), b"\0" * 16)

        self.assertEqual(bridge._control_targets(), ["127.0.0.1"])


class WaitForSessionTests(unittest.TestCase):
    @mock.patch("acnh_bridge.bridge.log")
    def test_a_stop_request_ends_the_wait(self, _log: mock.Mock) -> None:
        bridge = Bridge(make_options(), b"\0" * 16)
        with tempfile.TemporaryDirectory() as directory:
            bridge.stop_request = Path(directory) / "stop.request"
            bridge.stop_request.write_text("", encoding="utf-8")

            self.assertIsNone(trio.run(bridge._wait_for_session))

    @mock.patch("acnh_bridge.bridge.log")
    def test_the_next_session_ends_the_wait(self, _log: mock.Mock) -> None:
        bridge = Bridge(make_options(), b"\0" * 16)
        with tempfile.TemporaryDirectory() as directory:
            bridge.stop_request = Path(directory) / "stop.request"
            scan = mock.AsyncMock(side_effect=[None, "session"])
            with mock.patch.object(bridge, "_scan_game", scan):
                self.assertEqual(trio.run(bridge._wait_for_session), "session")

        self.assertEqual(scan.await_count, 2)


class AcceptPolicyTests(unittest.TestCase):
    def make_bridge(self) -> Bridge:
        bridge = Bridge(make_options(), b"\0" * 16)
        bridge.ap = mock.Mock()
        bridge._ldn = mock.Mock(ACCEPT_ALL=0, ACCEPT_NONE=1)
        return bridge

    @mock.patch("acnh_bridge.bridge.log")
    def test_a_closed_gate_refuses_new_visitors(self, _log: mock.Mock) -> None:
        bridge = self.make_bridge()
        bridge._accept_policy = 0

        bridge._apply_accept_policy(1)

        bridge.ap.set_accept_policy.assert_called_once_with(1)
        self.assertEqual(bridge._accept_policy, 1)

    @mock.patch("acnh_bridge.bridge.log")
    def test_an_open_gate_accepts_visitors_again(self, _log: mock.Mock) -> None:
        bridge = self.make_bridge()
        bridge._accept_policy = 1

        bridge._apply_accept_policy(0)

        bridge.ap.set_accept_policy.assert_called_once_with(0)

    @mock.patch("acnh_bridge.bridge.log")
    def test_an_unchanged_gate_leaves_the_radio_alone(self, _log: mock.Mock) -> None:
        bridge = self.make_bridge()
        bridge._accept_policy = 0

        bridge._apply_accept_policy(0)

        bridge.ap.set_accept_policy.assert_not_called()
        _log.assert_not_called()

    @mock.patch("acnh_bridge.bridge.log")
    def test_a_republish_while_the_gate_is_closed_keeps_the_refusal(self, _log: mock.Mock) -> None:
        bridge = self.make_bridge()
        bridge.ap.info.return_value.ssid = b"\0" * 16
        bridge._accept_policy = 0

        def info(policy: int, advertise: bytes) -> mock.Mock:
            return mock.Mock(
                advertise_data=advertise,
                scene_id=0,
                session_id=b"\0" * 16,
                node_count_max=8,
                station_accept_policy=policy,
                nodes=[mock.Mock(user_name=b"host", local_communication_version=34)],
            )

        first = info(0, b"\x01")
        last = info(1, b"\x02")
        scans = iter([first, info(1, b"\x01"), last, last])

        async def run() -> None:
            with trio.CancelScope() as scope:

                async def scan() -> mock.Mock:
                    try:
                        return next(scans)
                    except StopIteration:
                        scope.cancel()
                        return last

                bridge._scan_game = scan
                await bridge._watch_game(scope, first)

        trio.run(run)

        bridge.ap.set_accept_policy.assert_called_once_with(1)
        self.assertEqual(bridge._accept_policy, 1)
        bridge.ap.set_application_data.assert_any_call(b"\x02")

    @mock.patch("acnh_bridge.bridge.log")
    def test_publishing_a_session_keeps_the_gate_policy(self, _log: mock.Mock) -> None:
        bridge = self.make_bridge()
        bridge._accept_policy = 1
        session = mock.Mock(
            scene_id=0,
            max_participants=8,
            name=b"host",
            app_version=0,
            advertise_data=b"",
        )

        bridge._publish_session(session)

        bridge.ap.set_accept_policy.assert_not_called()
        self.assertEqual(bridge._accept_policy, 1)


class BridgeDisplayWiringTests(unittest.TestCase):
    @mock.patch("acnh_bridge.bridge.log")
    def test_gate_and_session_updates_drive_display_scene(self, _log: mock.Mock) -> None:
        from pokeldn.app import screen_render

        scene = screen_render.Scene(version="1.12.0")
        display = BridgeDisplay(
            enabled=True,
            send=lambda payload: scene.command(payload, 1000),
        )
        bridge = Bridge(make_options(), b"\0" * 16, display=display)
        bridge.ap = mock.Mock()
        bridge._ldn = mock.Mock(ACCEPT_ALL=0, ACCEPT_NONE=1)
        bridge._accept_policy = 0

        display.start_session(b"TomNook", 6, gate_open=True)
        bridge._apply_accept_policy(1)
        self.assertEqual(scene.code, b"CLOSED")

        bridge._apply_accept_policy(0)
        self.assertEqual(scene.code, b"OPEN.")

        session = SimpleNamespace(
            scene_id=0,
            max_participants=8,
            name=b"Isabelle",
            app_version=34,
            advertise_data=b"",
        )
        bridge._publish_session(session)
        self.assertEqual(scene.now.line, b"Isabelle")

    def test_connected_visitors_counts_non_host_participants(self) -> None:
        bridge = Bridge(make_options(), b"\0" * 16)
        bridge.ap = mock.Mock()
        bridge.ap.info.return_value.participants = [
            SimpleNamespace(connected=True),
            SimpleNamespace(connected=True),
            SimpleNamespace(connected=False),
        ]

        self.assertEqual(bridge._connected_visitors(), 1)


class SeededTrackerTests(unittest.TestCase):
    def test_a_seeded_tracker_notices_lost_scans(self) -> None:
        bridge = Bridge(make_options(), b"\0" * 16)
        info = mock.Mock(
            advertise_data=b"\0",
            scene_id=0,
            session_id=b"\0" * 16,
            node_count_max=8,
            nodes=[mock.Mock(user_name=b"host", local_communication_version=34)],
        )

        tracker = bridge._seeded_tracker(info)

        self.assertIsNotNone(tracker.session)
        changed = False
        for _ in range(4):
            changed = tracker.update(None)
        self.assertTrue(changed)


class NetworkIdTests(unittest.TestCase):
    def test_the_chosen_octet_avoids_the_loopback_aliases(self) -> None:
        for _ in range(50):
            self.assertNotIn(choose_network_id({49, 50}), {49, 50})

    def test_the_chosen_octet_stays_link_local(self) -> None:
        for _ in range(50):
            self.assertIn(choose_network_id(set()), range(1, 128))

    def test_an_explicit_network_id_is_kept(self) -> None:
        self.assertEqual(resolve_network_id("77", {49}), 77)

    def test_an_explicit_network_id_that_collides_is_replaced(self) -> None:
        for _ in range(20):
            self.assertNotEqual(resolve_network_id("49", {49}), 49)

    def test_a_malformed_network_id_is_replaced(self) -> None:
        for _ in range(20):
            self.assertIn(resolve_network_id("abc", set()), range(1, 128))


if __name__ == "__main__":
    unittest.main()
