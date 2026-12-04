"""Address selection, argument validation, and the pinned-upstream check."""

from __future__ import annotations

import ipaddress
import socket
import subprocess
from typing import TYPE_CHECKING

from .constants import PINNED_LDN_BRIDGE_COMMIT, PINNED_POKELDN_COMMIT
from .paths import REPO_ROOT

if TYPE_CHECKING:
    import argparse


def detect_lan_ipv4() -> str:
    """Ask the OS which source address it would use without sending a packet."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect(("1.1.1.1", 9))
            address: str = sock.getsockname()[0]
        except OSError:
            return ""
    if address.startswith(("127.", "169.254.")):
        return ""
    return address


def validate_ipv4(parser: argparse.ArgumentParser, name: str, value: str) -> None:
    try:
        address = ipaddress.IPv4Address(value)
    except ipaddress.AddressValueError:
        parser.error(f"{name} must be an IPv4 address")
    if str(address) != value:
        parser.error(f"{name} must use dotted decimal IPv4 notation")


def verify_local_ipv4(name: str, address: str) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((address, 0))
        except OSError as error:
            raise SystemExit(
                f"{name} {address} is not assigned to this PC. Run network.cmd Add "
                "or pass an existing local address."
            ) from error


def verify_pinned_upstreams() -> None:
    """Stop on an untested submodule revision instead of failing inside its API."""
    for relative_path, expected in (
        ("pokeldn", PINNED_POKELDN_COMMIT),
        ("ldn-bridge", PINNED_LDN_BRIDGE_COMMIT),
    ):
        try:
            actual = subprocess.run(
                ["git", "-C", str(REPO_ROOT / relative_path), "rev-parse", "HEAD"],
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()
        except (OSError, subprocess.CalledProcessError) as error:
            raise SystemExit(
                f"Could not verify the {relative_path} submodule revision: {error}"
            ) from None
        if actual != expected:
            raise SystemExit(
                f"{relative_path} is at {actual}; this bridge expects {expected}. "
                "Run setup.ps1 or check out the pinned submodule revision."
            )
