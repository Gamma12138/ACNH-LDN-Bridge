"""Check whether a local Project Dodo host answers a local-play search."""

from __future__ import annotations

import argparse
import socket
from ipaddress import IPv4Address

from .constants import ACNH_LOCAL_COMMUNICATION_ID
from .paths import add_vendor_paths

add_vendor_paths()


def scan_legacy(source: IPv4Address, host: IPv4Address) -> bytes | None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
        client.bind((str(source), 0))
        client.settimeout(2)
        client.connect((str(host), 39500))
        try:
            client.send(b"ACNHLDN1?")
            reply = client.recv(2048)
        except (TimeoutError, ConnectionResetError, ConnectionRefusedError):
            return None
    if reply.startswith(b"ACNHLDN1!"):
        return reply[9:]
    return None


def main(argv: list[str] | None = None) -> int:
    from pokeldn.ldn import ldn_mitm

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", type=IPv4Address, default="127.0.0.1")
    parser.add_argument("--source", type=IPv4Address, default="0.0.0.0")
    parser.add_argument(
        "--mitm-only", action="store_true", help="Require the ldn_mitm protocol"
    )
    args = parser.parse_args(argv)
    info = ldn_mitm.scan_once(str(args.source), str(args.host), timeout=2)
    protocol = "ldn_mitm (11452)"
    if info is None and not args.mitm_only:
        info = scan_legacy(args.source, args.host)
        protocol = "ACNHLDN1 (39500)"
    if info is None:
        print(f"No local-play reply from {args.host}.")
        return 1
    if len(info) != ldn_mitm.NETWORK_INFO_SIZE:
        print(f"Unexpected session description: {len(info)} bytes.")
        return 2
    game_id = int.from_bytes(info[:8], "little")
    if args.mitm_only and game_id != ACNH_LOCAL_COMMUNICATION_ID:
        print(
            f"The local-play session at {args.host} has a different game ID "
            f"({game_id:#018x})."
        )
        return 3
    print(f"Local-play host responded at {args.host} via {protocol}.")
    print(f"Local communication ID: {game_id:#018x}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
