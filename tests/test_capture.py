"""SecurityConfig parsing for the passphrase capture."""

from __future__ import annotations

import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import support  # noqa: E402,F401  (sets up sys.path for the vendored modules)

from acnh_bridge.capture import SECURITY_CONFIG_SIZE, scan_log  # noqa: E402


class ScanLogTests(unittest.TestCase):
    def test_scan_log_reads_the_security_config_hex(self) -> None:
        old_passphrase = bytes(range(16))
        passphrase = bytes(range(16, 32))
        old_config = struct.pack("<HH", 1, len(old_passphrase)) + old_passphrase
        config = struct.pack("<HH", 1, len(passphrase)) + passphrase
        old_config = old_config.ljust(SECURITY_CONFIG_SIZE, b"\0")
        config = config.ljust(SECURITY_CONFIG_SIZE, b"\0")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "nx_play.log"
            path.write_bytes(
                b"unrelated\nldn: security config "
                + " ".join(f"{byte:02x}" for byte in old_config).encode()
                + b"\nldn: security config "
                + " ".join(f"{byte:02x}" for byte in config).encode()
                + b"\n"
            )

            candidates = scan_log(path)

        self.assertEqual(candidates, {passphrase: "mode=1 len=16 log line 3"})


if __name__ == "__main__":
    unittest.main()
