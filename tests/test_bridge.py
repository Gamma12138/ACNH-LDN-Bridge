"""Resilience of the Project Dodo polling loop."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import support  # noqa: E402,F401  (sets up sys.path for the vendored modules)

import trio  # noqa: E402

from acnh_bridge.bridge import Bridge  # noqa: E402
from acnh_bridge.config import BridgeOptions  # noqa: E402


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
        with mock.patch("ldn_bridge.emulator_link.scan", side_effect=reset):
            with self.assertRaises(SystemExit) as caught:
                trio.run(bridge._read_session)

        self.assertIn("Could not reach Project Dodo", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
