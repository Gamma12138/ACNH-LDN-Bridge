"""Recover the ACNH local-play passphrase for the bridge.

The implementation lives in :mod:`acnh_bridge.capture`; this module keeps the
documented command line working.
"""

from __future__ import annotations

from acnh_bridge.cli import capture_main

if __name__ == "__main__":
    raise SystemExit(capture_main())
