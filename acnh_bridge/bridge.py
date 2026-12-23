"""Own the radio session and relay Pia traffic between Project Dodo and the Switch."""

from __future__ import annotations

import os
import secrets
import socket
import struct
import time
from typing import TYPE_CHECKING, Any

from .console import log
from .constants import (
    ACNH_LOCAL_COMMUNICATION_ID,
    ACNH_LOCAL_COMMUNICATION_VERSION,
    DEFAULT_CHANNEL,
    FIRST_TRAFFIC_LOG_LIMIT,
    MAX_PARTICIPANTS,
    SESSION_POLL_TIMEOUT_SECONDS,
    SESSION_SCAN_TIMEOUT_SECONDS,
    SESSION_WAIT_INTERVAL_SECONDS,
    STATUS_LOG_INTERVAL_SECONDS,
    TX_LOG_LIMIT,
)
from .credentials import read_passphrase
from .display import BridgeDisplay
from .networking import verify_local_ipv4, verify_pinned_upstreams
from .paths import REPO_ROOT, add_vendor_paths
from .pia import PiaAddressRewriter

if TYPE_CHECKING:
    import trio

    from .config import BridgeOptions


SUPPORTED_CHANNELS = (1, 6, 11)


def select_channel(reported: int) -> int:
    """Keep the AP on a channel both the ESP32 firmware and the LDN stack accept."""
    if reported in SUPPORTED_CHANNELS:
        return reported
    return DEFAULT_CHANNEL


def choose_network_id(avoid: set[int]) -> int:
    """Pick the link-local third octet, away from the loopback aliases in use."""
    candidates = [octet for octet in range(1, 128) if octet not in avoid]
    return secrets.choice(candidates)


def resolve_network_id(explicit: str, avoid: set[int]) -> int:
    """Keep a valid explicit network id, otherwise pick one clear of the aliases."""
    try:
        fixed = int(explicit)
    except ValueError:
        fixed = 0
    if 1 <= fixed <= 127 and fixed not in avoid:
        return fixed
    return choose_network_id(avoid)


class RadioLog:
    """Turn the board's telemetry into a readable log."""

    def __init__(self, message_types: Any) -> None:
        self._message_types = message_types
        self.tx_done = 0
        self.status = 0
        self._status_last_log = 0.0

    def __call__(self, message_type: int, payload: bytes) -> None:
        message_types = self._message_types
        if message_type == message_types.MSG_TX_DONE and len(payload) >= 36:
            self.tx_done += 1
            _, elapsed_us, acked, interface, length, header = struct.unpack_from(
                "<IIBBH24s", payload
            )
            # Raw advertisement TX_DONE records use an all-ones elapsed value. Keep the
            # log focused on Ethernet frames sent to the station.
            if elapsed_us != 0xFFFFFFFF and (self.tx_done <= TX_LOG_LIMIT or not acked):
                log(
                    f"Radio TX #{self.tx_done}: acked={bool(acked)}, "
                    f"interface={interface}, {length}B, "
                    f"elapsed={elapsed_us / 1000:.1f}ms, "
                    f"header={header[:12].hex()}"
                )
        elif message_type == message_types.MSG_STATUS:
            self.status += 1
            # The board reports the same counters twice a second; keep them but not in the way.
            now = time.monotonic()
            if (
                self._status_last_log == 0.0
                or now - self._status_last_log >= STATUS_LOG_INTERVAL_SECONDS
            ):
                self._status_last_log = now
                log(f"Radio status: {payload.decode(errors='replace')}")


class Bridge:
    """One bridge run: one radio, one Project Dodo session, any number of stations."""

    def __init__(
        self,
        options: BridgeOptions,
        passphrase: bytes,
        *,
        display: BridgeDisplay | None = None,
    ) -> None:
        self.options = options
        self.passphrase = passphrase
        self.display = display if display is not None else BridgeDisplay(enabled=options.screen)
        self.stop_request = REPO_ROOT / "logs" / f".bridge-stop-{os.getpid()}.request"
        self.rewriter: PiaAddressRewriter | None = None
        self.ap: Any = None
        self.ldn_udp: Any = None
        self.pc_udp: Any = None
        self.links: dict[int, trio.CancelScope] = {}
        self.traffic = {"pc_to_switch": 0, "switch_to_game": 0}
        self.rewrite_packets = 0
        self.rewrite_fields = 0
        self.logged_protocols: set[tuple[str, tuple[int, ...]]] = set()
        self.logged_leftovers: set[tuple[str, tuple[str, ...]]] = set()
        self.compressed_logged = False
        self.failed_stations: set[str] = set()
        self.logged_errors: set[str] = set()
        self.session_lost = False
        self._trace_started = False
        self._accept_policy: int | None = None
        self._ldn: Any = None

    def _log_once(self, key: str, message: str) -> None:
        """Report a recurring fault once instead of on every packet."""
        if key not in self.logged_errors:
            self.logged_errors.add(key)
            log(message)

    async def run(self) -> None:
        import ldn

        self._ldn = ldn
        options = self.options
        keys = ldn.load_keys(str(options.keys))
        missing = ldn.missing_keys(keys, protocols=(1,))
        if missing:
            raise SystemExit("prod.keys is missing: " + ", ".join(missing))

        first = True
        while True:
            if first:
                log("Reading Project Dodo's local-play session...")
                info = await self._read_session()
                if info is None:
                    raise SystemExit(
                        "Project Dodo is not hosting local play. "
                        "Open the airport gate, then run again."
                    )
                first = False
            else:
                log("Waiting for Project Dodo to open local play again...")
                info = await self._wait_for_session()
                if info is None:
                    log("Stop requested while waiting.")
                    return

            self._check_session(info)
            param = self._network_param(info, keys, self.passphrase)
            log(
                f"Starting C3 LDN access point on channel {param.channel}, "
                f"session {param.ssid.decode(errors='replace')}"
            )
            self.session_lost = False
            async with ldn.create_network(param) as ap:
                self.ap = ap
                outcome = await self._serve(ap, param, info)
            if outcome == "stop":
                return

    def _check_session(self, info: Any) -> None:
        if info.local_communication_id != ACNH_LOCAL_COMMUNICATION_ID:
            raise SystemExit(
                f"Project Dodo answered for the wrong game: 0x{info.local_communication_id:016x}"
            )
        if not any(info.security_parameter):
            raise SystemExit("Project Dodo returned an empty LDN SecurityParameter")

        host = info.nodes[0]
        if host.local_communication_version != ACNH_LOCAL_COMMUNICATION_VERSION:
            raise SystemExit(
                "Project Dodo reports local communication version "
                f"{host.local_communication_version}; this bridge is verified for "
                f"ACNH 3.0.3 (version {ACNH_LOCAL_COMMUNICATION_VERSION})."
            )
        log(f"Project Dodo local communication version: {host.local_communication_version}")

    async def _wait_for_session(self) -> Any:
        """Poll until Project Dodo hosts again, or the stop request arrives."""
        import trio

        while not self.stop_request.is_file():
            info = await self._scan_game()
            if info is not None:
                return info
            await trio.sleep(SESSION_WAIT_INTERVAL_SECONDS)
        return None

    async def _read_session(self) -> Any:
        """Read the initial session, turning a dead endpoint into a clear error."""
        from ldn_bridge import emulator_link

        try:
            return await emulator_link.scan(
                self.options.game_ip,
                self.options.mitm_port,
                SESSION_SCAN_TIMEOUT_SECONDS,
            )
        except OSError as error:
            detail = str(error).rstrip(" .。")
            raise SystemExit(
                f"Could not reach Project Dodo at {self.options.game_ip}:"
                f"{self.options.mitm_port}: {detail}. Start Project Dodo, open the "
                "airport gate, then run again."
            ) from None

    def _network_param(self, info: Any, keys: Any, passphrase: bytes) -> Any:
        """Describe the access point that mirrors Project Dodo's session."""
        import ldn

        host = info.nodes[0]
        os.environ["POKELDN_ESP32_AP_MAC"] = ":".join(f"{byte:02x}" for byte in bytes(host.mac))
        # The pinned LDN stack picks 169.254.<id>.1 at random; keep that third octet
        # away from the loopback aliases the bridge itself binds.
        aliases = {
            int(address.split(".")[2])
            for address in (
                self.options.game_ip,
                self.options.control_ip,
                self.options.switch_ip,
                self.options.game_private_ip,
            )
            if address.startswith("169.254.")
        }
        explicit = os.environ.get("POKELDN_LDN_NETWORK_ID", "").strip()
        chosen = resolve_network_id(explicit, aliases)
        if explicit and str(chosen) != explicit:
            log(f"POKELDN_LDN_NETWORK_ID={explicit} cannot be used here; using {chosen}.")
        os.environ["POKELDN_LDN_NETWORK_ID"] = str(chosen)
        param = ldn.CreateNetworkParam()
        param.keys = keys
        param.phyname = "esp32"
        param.phyname_monitor = "esp32"
        param.ifname = "c3-ap"
        param.ifname_monitor = "c3-mon"
        param.ifname_tap = "c3-tap"
        param.local_communication_id = info.local_communication_id
        param.scene_id = info.scene_id
        param.app_version = host.local_communication_version
        param.version = 4
        param.protocol = 1
        param.security_mode = info.security_mode
        param.channel = select_channel(info.channel)
        param.application_data = info.advertise_data
        param.max_participants = min(MAX_PARTICIPANTS, max(2, info.node_count_max))
        param.password = passphrase
        param.name = host.user_name[:32] or b"ProjectDodo"
        param.ssid = bytes(info.session_id)[:16].ljust(16, b"\0")
        param.server_random = bytes(info.security_parameter)[:16].ljust(16, b"\0")
        param.accept_policy = ldn.ACCEPT_ALL
        # The ESP32-C3 driver can report frames after hardware decryption while
        # retaining the protected-frame flag. Pass those plaintext frames through
        # instead of trying to decrypt (and MIC-check) them a second time.
        param.accept_decrypted_ccmp = True
        return param

    async def _serve(self, ap: Any, param: Any, info: Any) -> str:
        """Run one access point until the stop request or the session goes away."""
        import trio
        from pokeldn.ldn import userspace_ip

        options = self.options
        stack = userspace_ip.lookup(param.ifname_tap)
        if stack is None:
            raise RuntimeError("pokeldn did not create the userspace LDN stack")
        self.links.clear()
        self._accept_policy = self._ldn.ACCEPT_ALL

        # Keep the real LDN addresses on the radio. The Switch assigns the host and
        # itself link-local addresses (for example 169.254.53.1 and .2). Project Dodo
        # lives on a different virtual address space, so only its control node is
        # rewritten to options.switch_ip.
        host_participant = ap.participant()
        stack.proxy_arp = True
        stack.accept_unaddressed_udp = True
        self._install_register_hook(ap, stack)
        ap._update_nonce()

        tracer = self._attach_trace(ap)
        host_ip = host_participant.ip_address
        broadcast_ip = ap.broadcast_address()
        self.rewriter = PiaAddressRewriter(
            info.advertise_data,
            bytes(host_participant.mac_address),
            options.game_private_ip,
            host_ip,
        )
        log(
            f"C3 AP is up. Native LDN host {host_ip}, broadcast {broadcast_ip}; "
            f"Project Dodo sees the Switch as {options.switch_ip}. "
            "On the Switch choose airport -> local play."
        )
        log(f"Pia v9 address translation armed: {options.game_private_ip} -> {host_ip}")
        self._apply_accept_policy(info.station_accept_policy)
        self.display.start_session(
            param.name,
            param.channel,
            gate_open=self._accept_policy == self._ldn.ACCEPT_ALL,
        )

        self.ldn_udp = stack.udp_socket(options.pia_port)
        self.pc_udp = trio.socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.pc_udp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.pc_udp.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        await self.pc_udp.bind((options.switch_ip, options.pia_port))

        try:
            async with trio.open_nursery() as nursery:
                nursery.start_soon(self._watch_stop, nursery.cancel_scope)
                nursery.start_soon(self._events, nursery)
                nursery.start_soon(self._watch_game, nursery.cancel_scope, info)
                nursery.start_soon(self._switch_to_game)
                nursery.start_soon(self._game_to_switch)
                nursery.start_soon(self.display.run_animation)
        finally:
            self.display.end_session()
            self.pc_udp.close()
            self.ldn_udp.close()
            tracer.close()
        return "stop" if self.stop_request.is_file() else "session-lost"

    def _install_register_hook(self, ap: Any, stack: Any) -> None:
        """Teach the userspace stack about each station as it registers."""

        original_register = ap._register_participant

        async def register_participant(
            address: Any, name: Any, app_version: Any, platform: Any
        ) -> None:
            await original_register(address, name, app_version, platform)
            participant = next(
                p for p in ap.info().participants if p.connected and p.mac_address == address
            )
            stack.add_neighbor(participant.ip_address, participant.mac_address)

        ap._register_participant = register_participant

    def _attach_trace(self, ap: Any) -> Any:
        from pokeldn.ldn import ldntrace

        trace_path = REPO_ROOT / "logs" / "c3-acnh.trace"
        trace_path.parent.mkdir(exist_ok=True)
        # One trace per run: appending sessions together grows logs/ without bound.
        # Rebuilding the access point for a new session keeps the same file.
        if not self._trace_started:
            trace_path.unlink(missing_ok=True)
            self._trace_started = True
        tracer = ldntrace.Tracer(trace_path, log=log)
        ldntrace.attach(ap, tracer, log=log)
        return tracer

    def _control_targets(self) -> list[str]:
        """Project Dodo listens on the control address, or only on the game address."""
        options = self.options
        targets = [options.control_ip]
        if options.game_ip not in targets:
            targets.append(options.game_ip)
        return targets

    async def _hold_station_from(self, node: Any) -> None:
        """Hold the control TCP open with the address Project Dodo should keep as its host IP."""
        import trio
        from ldn_bridge import mitm_proto as mp

        options = self.options
        for target in self._control_targets():
            with trio.socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                await sock.bind((options.control_ip, 0))
                try:
                    await sock.connect((target, options.mitm_port))
                except OSError as error:
                    log(f"Project Dodo is not answering {target}: {error}")
                    continue
                async with trio.SocketStream(sock) as stream:
                    await stream.send_all(mp.encode_packet(mp.PacketType.CONNECT, node.pack()))
                    while await stream.receive_some(8192):
                        pass
                return
        log(
            "Project Dodo accepted no control link on the control or game address; "
            "start it with local play open and check --game-ip."
        )

    async def _hold_station(self, index: int, participant: Any) -> None:
        import trio
        from ldn_bridge import convert

        options = self.options
        with trio.CancelScope() as scope:
            self.links[index] = scope
            node = convert.node_from_participant(index, participant)
            # Project Dodo's game traffic reaches the bridge at this loopback alias.
            node.ip = options.switch_ip
            log(
                f"Connecting the Switch node to Project Dodo as {node.ip} "
                f"({participant.mac_address})..."
            )
            try:
                await self._hold_station_from(node)
            except (OSError, trio.BrokenResourceError) as error:
                log(f"Project Dodo closed the switch control link: {error}")
            if not scope.cancelled_caught:
                log("Project Dodo's control link for this Switch ended.")
        self.links.pop(index, None)

    async def _switch_to_game(self) -> None:
        import trio

        options = self.options
        self.ldn_udp.setblocking(False)
        while True:
            moved = False
            while True:
                try:
                    payload, source = self.ldn_udp.recvfrom(65535)
                except (BlockingIOError, OSError):
                    break
                self.traffic["switch_to_game"] += 1
                if self.traffic["switch_to_game"] <= FIRST_TRAFFIC_LOG_LIMIT:
                    log(
                        f"Switch UDP #{self.traffic['switch_to_game']}: "
                        f"{source[0]}:{source[1]} -> PC, {len(payload)}B, "
                        f"head {payload[:4].hex()}"
                    )
                try:
                    await self.pc_udp.sendto(payload, (options.game_ip, options.pia_port))
                except OSError as error:
                    # Windows reports ICMP port-unreachable as a reset on the next call.
                    self._log_once(
                        "game-send",
                        f"Project Dodo is not accepting game traffic: {error}",
                    )
                moved = True
            await trio.sleep(0 if moved else 0.003)

    async def _game_to_switch(self) -> None:
        import trio

        options = self.options
        rewriter = self.rewriter
        if rewriter is None:
            raise RuntimeError("the Pia rewriter is not initialised")
        while True:
            try:
                payload, _source = await self.pc_udp.recvfrom(65535)
            except OSError as error:
                self._log_once(
                    "game-recv",
                    f"Project Dodo's game socket reset: {error}. Retrying.",
                )
                await trio.sleep(0.05)
                continue
            self.traffic["pc_to_switch"] += 1
            stations = [p for p in self.ap.info().participants[1:] if p.connected]
            if self.traffic["pc_to_switch"] <= FIRST_TRAFFIC_LOG_LIMIT:
                log(
                    f"PC UDP #{self.traffic['pc_to_switch']}: PC -> "
                    f"{len(stations)} station(s), {len(payload)}B, "
                    f"head {payload[:4].hex()}"
                )
            for station in stations:
                result = rewriter.rewrite(payload, options.switch_ip, station.ip_address)
                self._log_rewrite(station.ip_address, result)
                try:
                    self.ldn_udp.sendto(result.packet, (station.ip_address, options.pia_port))
                except OSError as error:
                    if station.ip_address not in self.failed_stations:
                        self.failed_stations.add(station.ip_address)
                        log(f"Switch station {station.ip_address} is no longer reachable: {error}")

    def _log_rewrite(self, station_ip: str, result: Any) -> None:
        rewriter = self.rewriter
        if rewriter is None:
            return
        replacements = sum(count for _, _, count in result.applied)
        if replacements:
            self.rewrite_packets += 1
            self.rewrite_fields += replacements
            protocol_key = (station_ip, result.protocols)
            if protocol_key not in self.logged_protocols:
                self.logged_protocols.add(protocol_key)
                labels = ", ".join(f"0x{x:02x}" for x in result.protocols) or "unknown"
                changes = ", ".join(f"{old} -> {new}" for old, new, _ in result.applied)
                log(
                    "Rewrote Project Dodo Pia "
                    f"{labels} for {station_ip}: {changes} "
                    f"({replacements} field(s), "
                    f"{self.rewrite_packets} packet(s) total)"
                )
        if rewriter.last_leftovers:
            leftover_key = (station_ip, rewriter.last_leftovers)
            if leftover_key not in self.logged_leftovers:
                self.logged_leftovers.add(leftover_key)
                log(
                    "Pia address still present after rewriting for "
                    f"{station_ip}: {', '.join(rewriter.last_leftovers)}. "
                    "Check whether the game added a message layout "
                    "this bridge does not translate."
                )
        if rewriter.last_skipped_compressed and not self.compressed_logged:
            self.compressed_logged = True
            log(
                "A zlib-compressed Pia message carried a translated "
                "address and was left as is. Translation inside "
                "compressed messages is not implemented."
            )

    async def _scan_game(self) -> Any:
        """Poll Project Dodo, treating a reset socket as an ordinary miss."""
        from ldn_bridge import emulator_link

        try:
            current = await emulator_link.scan(
                self.options.game_ip,
                self.options.mitm_port,
                SESSION_POLL_TIMEOUT_SECONDS,
            )
        except OSError as error:
            # Project Dodo closing or restarting its ldn_mitm socket surfaces here as
            # WSAECONNRESET; it must not end the bridge.
            detail = str(error).rstrip(" .。")
            self._log_once(
                "scan",
                f"Project Dodo stopped answering the session scan: {detail}. Retrying.",
            )
            return None
        self.logged_errors.discard("scan")
        return current

    def _apply_accept_policy(self, reported: int) -> None:
        """Mirror Project Dodo's gate state so a closed gate refuses new visitors."""
        ldn = self._ldn
        wanted = ldn.ACCEPT_NONE if reported else ldn.ACCEPT_ALL
        if wanted == self._accept_policy:
            return
        self._accept_policy = wanted
        self.ap.set_accept_policy(wanted)
        if wanted == ldn.ACCEPT_NONE:
            log("Project Dodo closed the airport gate; new visitors are refused.")
        else:
            log("Project Dodo opened the airport gate; visitors can join.")
        self.display.update_gate(gate_open=wanted == ldn.ACCEPT_ALL)

    def _seeded_tracker(self, info: Any) -> Any:
        """Start the tracker from the session the access point was built for."""
        from ldn_bridge.hosting import HostTracker

        tracker = HostTracker(misses_allowed=3)
        tracker.update(info)
        return tracker

    def _publish_session(self, session: Any) -> None:
        self.ap.info().scene_id = session.scene_id
        self.ap.info().max_participants = session.max_participants
        self.ap.participant().name = session.name
        self.ap.participant().app_version = session.app_version
        self.ap.set_application_data(session.advertise_data)
        log(
            f"Published the current PC island: scene {session.scene_id}, "
            f"{session.max_participants} players, {len(session.advertise_data)}B"
        )
        self.display.update_host(session.name)

    async def _watch_game(self, cancel_scope: trio.CancelScope, info: Any) -> None:
        import trio

        tracker = self._seeded_tracker(info)
        while True:
            current = await self._scan_game()
            if current is not None:
                self._apply_accept_policy(current.station_accept_policy)
            changed = tracker.update(current)
            if changed and tracker.session is None:
                log("Project Dodo closed the local-play session; stopping the access point.")
                self.session_lost = True
                cancel_scope.cancel()
                return
            if changed and tracker.session is not None:
                session = tracker.session
                if bytes(session.session_id)[:16] != bytes(self.ap.info().ssid)[:16]:
                    log("Project Dodo opened a different session; restarting the access point.")
                    self.session_lost = True
                    cancel_scope.cancel()
                    return
                self._publish_session(session)
            await trio.sleep(0.2)

    def _connected_visitors(self) -> int:
        if self.ap is None:
            return 0
        return sum(1 for participant in self.ap.info().participants[1:] if participant.connected)

    async def _events(self, nursery: Any) -> None:
        ldn = self._ldn
        options = self.options
        while True:
            event = await self.ap.next_event()
            if isinstance(event, ldn.JoinEvent):
                log(
                    f"Switch joined LDN as node {event.index} at native "
                    f"address {event.participant.ip_address}; Project Dodo "
                    f"node {options.switch_ip}."
                )
                self.display.update_joined(self._connected_visitors())
                nursery.start_soon(self._hold_station, event.index, event.participant)
            elif isinstance(event, ldn.LeaveEvent):
                log(f"Switch node {event.index} left.")
                self.display.update_joined(self._connected_visitors())
                if scope := self.links.pop(event.index, None):
                    scope.cancel()

    async def _watch_stop(self, cancel_scope: trio.CancelScope) -> None:
        import trio

        while not self.stop_request.is_file():
            await trio.sleep(0.25)
        log("Stop requested. Closing the bridge.")
        cancel_scope.cancel()


def run_bridge(options: BridgeOptions) -> int:
    """Prepare the radio, run the session, and clean up the stop request."""
    add_vendor_paths()
    verify_pinned_upstreams()
    verify_local_ipv4("--switch-ip", options.switch_ip)
    verify_local_ipv4("--control-ip", options.control_ip)
    # Read the secret before the radio or Project Dodo is touched, so a missing
    # passphrase fails without opening the serial port.
    passphrase = read_passphrase(options.passphrase_file)
    os.environ["POKELDN_RADIO"] = f"esp32:{options.port}"

    import trio
    from pokeldn.ldn import esp32, esp32_wlan

    radio = esp32_wlan.use_from_environment(log=log)
    if radio is None:
        raise SystemExit("POKELDN_RADIO must select an ESP32 board")
    radio.subscribe(RadioLog(esp32))

    bridge = Bridge(options, passphrase)
    bridge.stop_request.unlink(missing_ok=True)
    try:
        trio.run(bridge.run)
    except KeyboardInterrupt:
        log("Stopped.")
    finally:
        bridge.stop_request.unlink(missing_ok=True)
    return 0
