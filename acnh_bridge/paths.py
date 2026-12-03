"""Locate the checkout and the vendored upstream sources it imports."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

VENDOR_PATHS: tuple[Path, ...] = (
    REPO_ROOT / "ldn-bridge" / "src",
    REPO_ROOT / "pokeldn",
)


def add_vendor_paths() -> None:
    """Make the pinned submodules importable without installing them."""
    if not (REPO_ROOT / "pokeldn").is_dir():
        raise SystemExit(
            f"{REPO_ROOT} is not a bridge checkout: the pinned pokeldn submodule "
            "is missing. Run setup.ps1, or install this project with "
            "`pip install -e .` / `uv sync` from a checkout."
        )
    for path in reversed(VENDOR_PATHS):
        entry = str(path)
        if entry not in sys.path:
            sys.path.insert(0, entry)
