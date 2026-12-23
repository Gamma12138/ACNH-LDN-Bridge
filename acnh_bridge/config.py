"""Command-line options and the profile defaults derived from them."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from .constants import (
    DEFAULT_GAME_IP,
    DEFAULT_MITM_PORT,
    DEFAULT_PIA_PORT,
    DEFAULT_SWITCH_IP,
)
from .networking import detect_lan_ipv4, validate_ipv4
from .paths import REPO_ROOT

if TYPE_CHECKING:
    from collections.abc import Sequence

DEFAULT_PASSPHRASE_FILE = REPO_ROOT / ".acnh_ldn_passphrase.hex"
PROFILES = ("loopback", "lan")


@dataclass(slots=True)
class BridgeOptions:
    """Everything the bridge needs once the profile defaults are resolved."""

    port: str
    keys: Path
    passphrase_file: Path
    profile: str
    game_ip: str
    control_ip: str
    switch_ip: str
    game_private_ip: str
    mitm_port: int
    pia_port: int
    screen: bool = True


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="acnh-ldn-bridge")
    parser.add_argument("--port", required=True, help="ESP32 serial port")
    parser.add_argument("--keys", required=True, help="prod.keys path")
    parser.add_argument(
        "--passphrase-file",
        default=str(DEFAULT_PASSPHRASE_FILE),
    )
    parser.add_argument(
        "--profile",
        choices=PROFILES,
        default="loopback",
        help="Network profile; loopback is the verified default",
    )
    parser.add_argument("--game-ip", help="Project Dodo local-play endpoint")
    parser.add_argument(
        "--control-ip",
        help="PC LAN address used for ldn_mitm Connect (keeps Project Dodo's host IP stable)",
    )
    parser.add_argument(
        "--switch-ip",
        help="IPv4 address assigned to the PC for the bridged Switch node; defaults per profile",
    )
    parser.add_argument(
        "--game-private-ip",
        help="PC LAN IPv4 address Project Dodo publishes in Pia station records",
    )
    parser.add_argument("--mitm-port", type=int, default=DEFAULT_MITM_PORT)
    parser.add_argument("--pia-port", type=int, default=DEFAULT_PIA_PORT)
    parser.add_argument(
        "--no-screen",
        action="store_true",
        help="Keep the default pokeldn ESP32 screen UI",
    )
    return parser


def parse_options(argv: Sequence[str] | None = None) -> BridgeOptions:
    parser = build_parser()
    args = parser.parse_args(argv)

    lan_ip = detect_lan_ipv4()
    if args.profile == "loopback":
        game_ip = args.game_ip or DEFAULT_GAME_IP
        switch_ip = args.switch_ip or DEFAULT_SWITCH_IP
    else:
        if not lan_ip:
            parser.error("--profile lan needs a non-loopback LAN IPv4 address")
        game_ip = args.game_ip or DEFAULT_GAME_IP
        switch_ip = args.switch_ip or lan_ip

    control_ip = args.control_ip or lan_ip or game_ip
    game_private_ip = args.game_private_ip or control_ip
    if switch_ip in (game_ip, control_ip, game_private_ip):
        parser.error(
            f"--switch-ip {switch_ip} is the same address Project Dodo uses. "
            "Give the Switch node its own local address, for example "
            f"--switch-ip {DEFAULT_SWITCH_IP}, or use --profile loopback."
        )
    for name, value in (
        ("game-ip", game_ip),
        ("switch-ip", switch_ip),
        ("control-ip", control_ip),
        ("game-private-ip", game_private_ip),
    ):
        validate_ipv4(parser, f"--{name}", value)

    return BridgeOptions(
        port=args.port,
        keys=Path(args.keys),
        passphrase_file=Path(args.passphrase_file),
        profile=args.profile,
        game_ip=game_ip,
        control_ip=control_ip,
        switch_ip=switch_ip,
        game_private_ip=game_private_ip,
        mitm_port=args.mitm_port,
        pia_port=args.pia_port,
        screen=not args.no_screen,
    )
