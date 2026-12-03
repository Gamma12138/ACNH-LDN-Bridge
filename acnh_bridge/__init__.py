"""Expose a Project Dodo island to an unmodified Switch over a pokeldn LDN radio.

The package is split by concern: :mod:`acnh_bridge.pia` parses and rewrites Pia
frames, :mod:`acnh_bridge.capture` recovers the local-play passphrase,
:mod:`acnh_bridge.bridge` owns the radio session and the relay, and
:mod:`acnh_bridge.cli` wires the command line to all of it.
"""

from __future__ import annotations

__all__: list[str] = []
