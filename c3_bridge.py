"""Run the bridge.

The implementation lives in the :mod:`acnh_bridge` package; this module keeps the
documented command line (``python c3_bridge.py``) working.
"""

from __future__ import annotations

from acnh_bridge.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
