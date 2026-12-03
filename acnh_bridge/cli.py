"""Command-line entry points for the bridge and the passphrase capture tool."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path


def main(argv: Sequence[str] | None = None) -> int:
    from .bridge import run_bridge
    from .config import parse_options

    return run_bridge(parse_options(argv))


def capture_main(argv: Sequence[str] | None = None) -> int:
    from .capture import DEFAULT_OUTPUT, run_capture

    parser = argparse.ArgumentParser(
        description="Recover the ACNH local-play passphrase from Project Dodo."
    )
    parser.add_argument(
        "--log",
        type=Path,
        help="Project Dodo nx_play.log; otherwise discover common locations",
    )
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)
    return run_capture(args.output, args.log)


if __name__ == "__main__":
    sys.exit(main())
