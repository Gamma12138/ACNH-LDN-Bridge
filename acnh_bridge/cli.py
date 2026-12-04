"""Command-line entry point for the bridge."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence


def main(argv: Sequence[str] | None = None) -> int:
    from .bridge import run_bridge
    from .config import parse_options

    return run_bridge(parse_options(argv))


if __name__ == "__main__":
    raise SystemExit(main())
