"""Profile defaults derived from the command line."""

from __future__ import annotations

import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import support  # noqa: F401  (sets up sys.path for the vendored modules)
from acnh_bridge.config import parse_options

DETECT = "acnh_bridge.config.detect_lan_ipv4"


class NetworkProfileTests(unittest.TestCase):
    @mock.patch(DETECT, return_value="192.168.1.20")
    def test_loopback_profile_needs_no_ip_arguments(self, _detect: mock.Mock) -> None:
        options = parse_options(["--port", "COM7", "--keys", "prod.keys"])

        self.assertEqual(options.game_ip, "127.0.0.1")
        self.assertEqual(options.switch_ip, "169.254.49.2")
        self.assertEqual(options.control_ip, "192.168.1.20")
        self.assertEqual(options.game_private_ip, "192.168.1.20")
        self.assertTrue(options.screen)

    @mock.patch(DETECT, return_value="192.168.1.20")
    def test_no_screen_disables_custom_oled_ui(self, _detect: mock.Mock) -> None:
        options = parse_options(["--port", "COM7", "--keys", "prod.keys", "--no-screen"])

        self.assertFalse(options.screen)

    @mock.patch(DETECT, return_value="192.168.1.20")
    def test_lan_profile_rejects_the_colliding_defaults(self, _detect: mock.Mock) -> None:
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            parse_options(["--port", "COM7", "--keys", "prod.keys", "--profile", "lan"])

    @mock.patch(DETECT, return_value="192.168.1.20")
    def test_lan_profile_accepts_a_separate_switch_address(self, _detect: mock.Mock) -> None:
        options = parse_options(
            [
                "--port",
                "COM7",
                "--keys",
                "prod.keys",
                "--profile",
                "lan",
                "--switch-ip",
                "169.254.49.2",
            ]
        )

        self.assertEqual(options.switch_ip, "169.254.49.2")
        self.assertEqual(options.control_ip, "192.168.1.20")
        self.assertEqual(options.game_private_ip, "192.168.1.20")

    @mock.patch(DETECT, return_value="")
    def test_lan_profile_without_an_address_errors(self, _detect: mock.Mock) -> None:
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            parse_options(["--port", "COM7", "--keys", "prod.keys", "--profile", "lan"])

    @mock.patch(DETECT, return_value="192.168.1.20")
    def test_invalid_address_is_rejected(self, _detect: mock.Mock) -> None:
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            parse_options(
                [
                    "--port",
                    "COM7",
                    "--keys",
                    "prod.keys",
                    "--switch-ip",
                    "not-an-address",
                ]
            )


if __name__ == "__main__":
    unittest.main()
