"""Read the local-play passphrase from its private file."""

from __future__ import annotations

from pathlib import Path

MAX_PASSPHRASE_SIZE = 0x40


def read_passphrase(path: Path) -> bytes:
    try:
        value = bytes.fromhex(path.read_text(encoding="ascii").strip())
    except FileNotFoundError:
        raise SystemExit(
            f"Missing {path.name}; run capture_projectdodo_secret.py while Project Dodo "
            "has local play open."
        ) from None
    if not value or len(value) > MAX_PASSPHRASE_SIZE:
        raise SystemExit(f"{path.name} does not contain a valid LDN passphrase")
    return value
