"""Expose a Project Dodo ldn_mitm island through a pokeldn ESP32-C3 radio.

The Switch joins the LDN access point on the ESP32-C3. Project Dodo hosts the island on
loopback and learns the Switch node as 127.0.0.2. Pia UDP :12345 is translated between the
userspace LDN data plane and that loopback address, so no virtual network adapter is needed.
"""

from __future__ import annotations

import argparse
import os
import socket
import struct
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "ldn-bridge" / "src"))
sys.path.insert(0, str(ROOT / "pokeldn"))

ACNH_GAME_KEY = bytes.fromhex("827d9c159f1506688fd9a4c676b13711")
PIA_MAGIC = b"\x32\xab\x98\x64"
PIA_VERSION = 9
PIA_HEADER_SIZE = 0x20
PIA_TAG_SIZE = 8
PIA_FOOTER_SIZE_OFFSET = 0x0F
PIA_NONCE_OFFSET = 0x10
PIA_TAG_OFFSET = 0x18
PIA_CIPHERTEXT_OFFSET = 0x20
PIA_ENCRYPTED_FLAG = 0x80


def log(message: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {message}", flush=True)


class AcnhPiaAddressRewriter:
    """Translate Project Dodo's public LAN address into its C3 link-local address."""

    def __init__(
        self,
        advertise_data: bytes,
        source_mac: bytes,
        game_private_ip: str,
        ldn_host_ip: str,
    ):
        if len(advertise_data) < 16:
            raise ValueError("Animal Crossing application data is shorter than 16 bytes")

        from pokeldn.ldn import pia5

        self._pia5 = pia5
        self.network_id_le = bytes(advertise_data[0:4])
        self.session_seed = struct.unpack_from("<I", advertise_data, 0x0C)[0]
        self.session_key = pia5.ldn_session_key(ACNH_GAME_KEY, self.session_seed)
        self.station_crc = pia5.ldn_nonce_crc(
            self.network_id_le, bytes(source_mac)
        )
        self.game_private_ip = game_private_ip
        self.ldn_host_ip = ldn_host_ip

    def rewrite(
        self,
        packet: bytes,
        switch_proxy_ip: str | None = None,
        switch_ldn_ip: str | None = None,
    ) -> tuple[bytes, tuple[int, ...], tuple[tuple[str, str, int], ...]]:
        """Return the rewritten packet, its protocols, and applied address mappings."""
        if (
            len(packet) < PIA_HEADER_SIZE
            or packet[:4] != PIA_MAGIC
            or packet[4] & 0x7F != PIA_VERSION
        ):
            return packet, (), ()

        footer_size = packet[PIA_FOOTER_SIZE_OFFSET]
        footer_start = len(packet) - footer_size if footer_size else len(packet)
        if footer_start < PIA_CIPHERTEXT_OFFSET:
            return packet, (), ()

        nonce = packet[PIA_NONCE_OFFSET:PIA_TAG_OFFSET]
        tag = packet[PIA_TAG_OFFSET:PIA_CIPHERTEXT_OFFSET]
        ciphertext = packet[PIA_CIPHERTEXT_OFFSET:footer_start]
        source_variable = int.from_bytes(packet[9:13], "big")
        iv = self._pia5.gcm_iv(self.station_crc, source_variable, nonce)

        encrypted = bool(packet[4] & PIA_ENCRYPTED_FLAG)
        if encrypted:
            plaintext = self._pia5.decrypt_payload(
                self.session_key, iv, ciphertext, tag
            )
            if plaintext is None:
                return packet, (), ()
        else:
            plaintext = ciphertext

        mappings = [(self.game_private_ip, self.ldn_host_ip)]
        if switch_proxy_ip and switch_ldn_ip and switch_proxy_ip != switch_ldn_ip:
            mappings.append((switch_proxy_ip, switch_ldn_ip))

        rewritten = plaintext
        applied = []
        for old_ip, new_ip in mappings:
            old_bytes = socket.inet_aton(old_ip)
            new_bytes = socket.inet_aton(new_ip)
            if len(old_bytes) != len(new_bytes):
                raise ValueError("Pia IP replacement must preserve packet length")
            count = rewritten.count(old_bytes)
            if count:
                rewritten = rewritten.replace(old_bytes, new_bytes)
                applied.append((old_ip, new_ip, count))
        if not applied:
            return packet, (), ()

        protocols = tuple(
            sorted({message.protocol for message in self._pia5.parse_messages(rewritten)})
        )
        if encrypted:
            rewritten_body, rewritten_tag = self._pia5.encrypt_payload(
                self.session_key, iv, rewritten
            )
            packet = (
                packet[:PIA_TAG_OFFSET]
                + rewritten_tag
                + rewritten_body
                + packet[footer_start:]
            )
        else:
            packet = (
                packet[:PIA_CIPHERTEXT_OFFSET]
                + rewritten
                + packet[footer_start:]
            )
        return packet, protocols, tuple(applied)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", required=True, help="ESP32 serial port")
    parser.add_argument(
        "--keys",
        required=True,
        help="prod.keys path",
    )
    parser.add_argument(
        "--passphrase-file",
        default=str(ROOT / ".acnh_ldn_passphrase.hex"),
    )
    parser.add_argument("--game-ip", default="127.0.0.1")
    parser.add_argument(
        "--control-ip",
        help="PC LAN address used for ldn_mitm Connect (keeps Project Dodo's host IP stable)",
    )
    parser.add_argument(
        "--switch-ip",
        required=True,
        help="IPv4 address assigned to the PC for the bridged Switch node",
    )
    parser.add_argument(
        "--ldn-host-ip",
        default="127.0.0.1",
        help="IP Project Dodo's virtual LAN uses for its own node",
    )
    parser.add_argument(
        "--game-private-ip",
        required=True,
        help="PC LAN IPv4 address Project Dodo publishes in Pia station records",
    )
    parser.add_argument("--mitm-port", type=int, default=11452)
    parser.add_argument("--pia-port", type=int, default=12345)
    return parser.parse_args()


def read_passphrase(path: Path) -> bytes:
    try:
        value = bytes.fromhex(path.read_text(encoding="ascii").strip())
    except FileNotFoundError:
        raise SystemExit(
            f"Missing {path.name}; run capture_projectdodo_secret.py while Project Dodo "
            "has local play open."
        ) from None
    if not value or len(value) > 0x40:
        raise SystemExit(f"{path.name} does not contain a valid LDN passphrase")
    return value


def main() -> int:
    args = parse_args()
    os.environ["POKELDN_RADIO"] = f"esp32:{args.port}"

    from pokeldn.ldn import esp32, esp32_wlan, userspace_ip

    radio = esp32_wlan.use_from_environment(log=log)
    if radio is None:
        raise SystemExit("POKELDN_RADIO must select an ESP32 board")

    import ldn
    import trio
    from ldn_bridge import convert, emulator_link
    from ldn_bridge import mitm_proto as mp
    from ldn_bridge.hosting import HostTracker
    passphrase = read_passphrase(Path(args.passphrase_file))
    control_ip = args.control_ip or args.game_ip
    stop_request = ROOT / "logs" / f".bridge-stop-{os.getpid()}.request"
    stop_request.unlink(missing_ok=True)

    tx_done_count = 0
    status_count = 0

    def on_radio_message(message_type: int, payload: bytes) -> None:
        nonlocal tx_done_count, status_count
        if message_type == esp32.MSG_TX_DONE and len(payload) >= 36:
            tx_done_count += 1
            _, elapsed_us, acked, interface, length, header = struct.unpack_from(
                "<IIBBH24s", payload
            )
            # Raw advertisement TX_DONE records use an all-ones elapsed value. Keep the
            # log focused on Ethernet frames sent to the station.
            if elapsed_us != 0xFFFFFFFF and (tx_done_count <= 64 or not acked):
                log(
                    f"Radio TX #{tx_done_count}: acked={bool(acked)}, "
                    f"interface={interface}, {length}B, "
                    f"elapsed={elapsed_us / 1000:.1f}ms, "
                    f"header={header[:12].hex()}"
                )
        elif message_type == esp32.MSG_STATUS:
            status_count += 1
            log(f"Radio status: {payload.decode(errors='replace')}")

    radio.subscribe(on_radio_message)

    async def hold_station_from(ip, port, node) -> None:
        """Hold the control TCP open with the address Project Dodo should keep as its host IP."""
        with trio.socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            await sock.bind((control_ip, 0))
            await sock.connect((ip, port))
            async with trio.SocketStream(sock) as stream:
                await stream.send_all(
                    mp.encode_packet(mp.PacketType.CONNECT, node.pack())
                )
                while await stream.receive_some(8192):
                    pass

    async def run() -> None:
        keys = ldn.load_keys(args.keys)
        missing = ldn.missing_keys(keys, protocols=(1,))
        if missing:
            raise SystemExit("prod.keys is missing: " + ", ".join(missing))

        log("Reading Project Dodo's local-play session...")
        info = await emulator_link.scan(args.game_ip, args.mitm_port, 1.5)
        if info is None:
            raise SystemExit(
                "Project Dodo is not hosting local play. Open the airport gate, then run again."
            )
        if info.local_communication_id != 0x01006F8002326000:
            raise SystemExit(
                f"Project Dodo answered for the wrong game: "
                f"0x{info.local_communication_id:016x}"
            )
        if not any(info.security_parameter):
            raise SystemExit("Project Dodo returned an empty LDN SecurityParameter")

        host = info.nodes[0]
        os.environ["POKELDN_ESP32_AP_MAC"] = ":".join(
            f"{byte:02x}" for byte in bytes(host.mac)
        )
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
        param.channel = info.channel if info.channel in (1, 6, 11, 36, 40, 44, 48) else 6
        param.application_data = info.advertise_data
        param.max_participants = min(8, max(2, info.node_count_max))
        param.password = passphrase
        param.name = host.user_name[:32] or b"ProjectDodo"
        param.ssid = bytes(info.session_id)[:16].ljust(16, b"\0")
        param.server_random = bytes(info.security_parameter)[:16].ljust(16, b"\0")
        param.accept_policy = ldn.ACCEPT_ALL
        # The ESP32-C3 driver can report frames after hardware decryption while
        # retaining the protected-frame flag. Pass those plaintext frames through
        # instead of trying to decrypt (and MIC-check) them a second time.
        param.accept_decrypted_ccmp = True

        log(
            f"Starting C3 LDN access point on channel {param.channel}, "
            f"session {param.ssid.decode(errors='replace')}"
        )
        async with ldn.create_network(param) as ap:
            from pokeldn.ldn import ldntrace

            stack = userspace_ip.lookup(param.ifname_tap)
            if stack is None:
                raise RuntimeError("pokeldn did not create the userspace LDN stack")

            # Keep the real LDN addresses on the radio. The Switch assigns the
            # host and itself link-local addresses (for example 169.254.53.1
            # and .2). Project Dodo lives on a different virtual address space,
            # so only its control node is rewritten to args.switch_ip.
            host_participant = ap.participant()
            stack.proxy_arp = True
            stack.accept_unaddressed_udp = True
            original_register = ap._register_participant

            async def register_participant(address, name, app_version, platform):
                await original_register(address, name, app_version, platform)
                participant = next(
                    p
                    for p in ap.info().participants
                    if p.connected and p.mac_address == address
                )
                stack.add_neighbor(participant.ip_address, participant.mac_address)

            ap._register_participant = register_participant
            ap._update_nonce()

            trace_path = ROOT / "logs" / "c3-acnh.trace"
            trace_path.parent.mkdir(exist_ok=True)
            tracer = ldntrace.Tracer(trace_path, log=log)
            ldntrace.attach(ap, tracer, log=log)
            host_ip = host_participant.ip_address
            broadcast_ip = ap.broadcast_address()
            pia_rewriter = AcnhPiaAddressRewriter(
                info.advertise_data,
                bytes(host_participant.mac_address),
                args.game_private_ip,
                host_ip,
            )
            pia_logged_protocols: set[tuple[str, tuple[int, ...]]] = set()
            pia_rewrite_packets = 0
            pia_rewrite_fields = 0
            log(
                f"C3 AP is up. Native LDN host {host_ip}, broadcast {broadcast_ip}; "
                f"Project Dodo sees the Switch as {args.switch_ip}. "
                "On the Switch choose airport -> local play."
            )
            log(
                "Pia v9 address translation armed: "
                f"{args.game_private_ip} -> {host_ip}"
            )

            ldn_udp = stack.udp_socket(args.pia_port)
            pc_udp = trio.socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            pc_udp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            pc_udp.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            await pc_udp.bind((args.switch_ip, args.pia_port))

            links: dict[int, trio.CancelScope] = {}
            traffic = {"pc_to_switch": 0, "switch_to_game": 0}

            async def hold_station(index, participant) -> None:
                with trio.CancelScope() as scope:
                    links[index] = scope
                    node = convert.node_from_participant(index, participant)
                    # Project Dodo's game traffic reaches the bridge at this loopback alias.
                    node.ip = args.switch_ip
                    log(
                        f"Connecting the Switch node to Project Dodo as {node.ip} "
                        f"({participant.mac_address})..."
                    )
                    try:
                        await hold_station_from(control_ip, args.mitm_port, node)
                    except (OSError, trio.BrokenResourceError) as error:
                        log(f"Project Dodo closed the switch control link: {error}")
                    if not scope.cancelled_caught:
                        log("Project Dodo's control link for this Switch ended.")
                links.pop(index, None)

            async def switch_to_game() -> None:
                ldn_udp.setblocking(False)
                while True:
                    moved = False
                    while True:
                        try:
                            payload, source = ldn_udp.recvfrom(65535)
                        except (BlockingIOError, OSError):
                            break
                        traffic["switch_to_game"] += 1
                        if traffic["switch_to_game"] <= 8:
                            log(
                                f"Switch UDP #{traffic['switch_to_game']}: "
                                f"{source[0]}:{source[1]} -> PC, {len(payload)}B, "
                                f"head {payload[:4].hex()}"
                            )
                        await pc_udp.sendto(
                            payload, (args.game_ip, args.pia_port)
                        )
                        moved = True
                    await trio.sleep(0 if moved else 0.003)

            async def game_to_switch() -> None:
                nonlocal pia_rewrite_packets, pia_rewrite_fields
                while True:
                    payload, _source = await pc_udp.recvfrom(65535)
                    traffic["pc_to_switch"] += 1
                    stations = [
                        p
                        for p in ap.info().participants[1:]
                        if p.connected
                    ]
                    if traffic["pc_to_switch"] <= 8:
                        log(
                            f"PC UDP #{traffic['pc_to_switch']}: PC -> "
                            f"{len(stations)} station(s), {len(payload)}B, "
                            f"head {payload[:4].hex()}"
                        )
                    for station in stations:
                        outgoing_payload, protocols, applied = pia_rewriter.rewrite(
                            payload, args.switch_ip, station.ip_address
                        )
                        replacements = sum(count for _, _, count in applied)
                        if replacements:
                            pia_rewrite_packets += 1
                            pia_rewrite_fields += replacements
                            protocol_key = (station.ip_address, protocols)
                            if protocol_key not in pia_logged_protocols:
                                pia_logged_protocols.add(protocol_key)
                                labels = (
                                    ", ".join(f"0x{x:02x}" for x in protocols)
                                    or "unknown"
                                )
                                changes = ", ".join(
                                    f"{old} -> {new}"
                                    for old, new, _ in applied
                                )
                                log(
                                    "Rewrote Project Dodo Pia "
                                    f"{labels} for {station.ip_address}: {changes} "
                                    f"({replacements} field(s), "
                                    f"{pia_rewrite_packets} packet(s) total)"
                                )
                        ldn_udp.sendto(
                            outgoing_payload, (station.ip_address, args.pia_port)
                        )

            async def watch_game() -> None:
                tracker = HostTracker(misses_allowed=3)
                while True:
                    current = await emulator_link.scan(
                        args.game_ip, args.mitm_port, 0.25
                    )
                    if tracker.update(current) and tracker.session is not None:
                        session = tracker.session
                        if bytes(session.session_id)[:16] != bytes(ap.info().ssid)[:16]:
                            log(
                                "Project Dodo opened a different session. Stop this "
                                "bridge and start it again."
                            )
                            return
                        ap.info().scene_id = session.scene_id
                        ap.info().max_participants = session.max_participants
                        ap.participant().name = session.name
                        ap.participant().app_version = session.app_version
                        ap.set_application_data(session.advertise_data)
                        ap.set_accept_policy(ldn.ACCEPT_ALL)
                        log(
                            f"Published the current PC island: scene {session.scene_id}, "
                            f"{session.max_participants} players, {len(session.advertise_data)}B"
                        )
                    await trio.sleep(0.2)

            async def events(nursery) -> None:
                while True:
                    event = await ap.next_event()
                    if isinstance(event, ldn.JoinEvent):
                        log(
                            f"Switch joined LDN as node {event.index} at native "
                            f"address {event.participant.ip_address}; Project Dodo "
                            f"node {args.switch_ip}."
                        )
                        nursery.start_soon(
                            hold_station, event.index, event.participant
                        )
                    elif isinstance(event, ldn.LeaveEvent):
                        log(f"Switch node {event.index} left.")
                        if scope := links.pop(event.index, None):
                            scope.cancel()

            async def watch_stop(cancel_scope: trio.CancelScope) -> None:
                while not stop_request.is_file():
                    await trio.sleep(0.25)
                log("Stop requested. Closing the bridge.")
                cancel_scope.cancel()

            try:
                async with trio.open_nursery() as nursery:
                    nursery.start_soon(watch_stop, nursery.cancel_scope)
                    nursery.start_soon(events, nursery)
                    nursery.start_soon(watch_game)
                    nursery.start_soon(switch_to_game)
                    nursery.start_soon(game_to_switch)
            finally:
                pc_udp.close()
                ldn_udp.close()
                tracer.close()

    try:
        trio.run(run)
    except KeyboardInterrupt:
        log("Stopped.")
    finally:
        stop_request.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
