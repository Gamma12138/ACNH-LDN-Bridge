"""Integration tests for the ESP32 OLED display driver against pokeldn's firmware mirror."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import support  # noqa: F401  (sets up sys.path for the vendored modules)
from acnh_bridge.display import (
    GATE_CLOSED_LABEL,
    GATE_OPEN_LABEL,
    IDLE_POLL_INTERVAL,
    SPRITE_SIZE,
    VISITED_FRAME_INTERVAL,
    WAITING_FRAME_INTERVAL,
    WAITING_GATE_LABELS,
    BridgeDisplay,
    acnh_leaf_sprite,
    format_lobby_text,
    visited_leaf_frames,
    waiting_leaf_frames,
)
from acnh_bridge.paths import add_vendor_paths

add_vendor_paths()

from pokeldn.app import screen_render


def _make_harness(panel: int = 0) -> tuple[screen_render.Scene, list[bytes], BridgeDisplay]:
    scene = screen_render.Scene(version="1.12.0")
    scene.panel(panel)
    sent: list[bytes] = []

    def send(payload: bytes) -> bool:
        sent.append(payload)
        accepted = scene.command(payload, 1000)
        if not accepted:
            raise AssertionError(f"Firmware scene rejected DISPLAY payload: {payload.hex()}")
        return accepted

    return scene, sent, BridgeDisplay(enabled=True, send=send)


class LobbyTextTests(unittest.TestCase):
    def test_ascii_host_name_keeps_channel_in_title(self) -> None:
        self.assertEqual(format_lobby_text(b"TomNook\0ignored", 6), ("ACNH CH6", "TomNook"))

    def test_long_ascii_host_name_is_clipped_to_left_half_width(self) -> None:
        title, name = format_lobby_text(b"ResidentRepresentative", 11)
        self.assertEqual(title, "ACNH CH11")
        self.assertEqual(name, "ResidentRe")
        self.assertLessEqual(len(title), 10)
        self.assertLessEqual(len(name), 10)

    def test_non_ascii_host_name_falls_back_to_channel_label(self) -> None:
        self.assertEqual(format_lobby_text("小岛主".encode(), 6), ("ACNH", "Dodo CH6"))

    def test_blank_or_invalid_bytes_fall_back_to_channel_label(self) -> None:
        self.assertEqual(format_lobby_text(b"   ", 1), ("ACNH", "Dodo CH1"))
        self.assertEqual(format_lobby_text(b"\xff\xfe", 11), ("ACNH", "Dodo CH11"))


class LeafSpriteTests(unittest.TestCase):
    def _assert_clean_frame(self, sprite: tuple[tuple[bool, ...], ...]) -> None:
        self.assertEqual(len(sprite), SPRITE_SIZE)
        self.assertTrue(all(len(row) == SPRITE_SIZE for row in sprite))

        lit = sum(pixel for row in sprite for pixel in row)
        total = SPRITE_SIZE * SPRITE_SIZE
        # Ensure the silhouette is recognizable: neither nearly blank nor a solid block.
        self.assertGreater(lit, total * 0.20)
        self.assertLess(lit, total * 0.65)
        # Keep a 1-pixel margin on every edge so the 1-pixel lobby bob never clips.
        self.assertFalse(any(sprite[0]))
        self.assertFalse(any(sprite[-1]))
        self.assertFalse(any(row[0] or row[-1] for row in sprite))

    def test_static_and_animated_leaf_frames_stay_within_bounds(self) -> None:
        self._assert_clean_frame(acnh_leaf_sprite())

        waiting = waiting_leaf_frames()
        visited = visited_leaf_frames()
        self.assertGreater(len(set(waiting)), 4)
        self.assertGreater(len(set(visited)), 2)
        for frame in (*waiting, *visited):
            self._assert_clean_frame(frame)


class BridgeDisplayIntegrationTests(unittest.TestCase):
    def test_waiting_and_visited_animation_cadence(self) -> None:
        scene, sent, display = _make_harness(panel=0)

        display.start_session(b"TomNook", 6, gate_open=True)
        self.assertEqual(scene.code, WAITING_GATE_LABELS[0].encode("ascii"))

        seen_codes = [scene.code.decode("ascii")]
        seen_sprites = {scene.sprite[0]}
        for _ in range(6):
            delay = display.step_animation()
            self.assertEqual(delay, WAITING_FRAME_INTERVAL)
            seen_codes.append(scene.code.decode("ascii"))
            seen_sprites.add(scene.sprite[0])
        for expected in WAITING_GATE_LABELS:
            self.assertIn(expected, seen_codes)
        self.assertGreater(len(seen_sprites), 4)

        # Visitor joins: bottom switches to steady GATE OPEN and cadence slows to 1 Hz.
        display.update_joined(1)
        self.assertEqual(scene.joined, 1)
        self.assertEqual(scene.code, GATE_OPEN_LABEL.encode("ascii"))
        self.assertEqual(display.step_animation(), VISITED_FRAME_INTERVAL)

        # Gate closes while visitor stays connected: CLOSED with slow 1 Hz cadence.
        display.update_gate(gate_open=False)
        self.assertEqual(scene.code, GATE_CLOSED_LABEL.encode("ascii"))
        self.assertEqual(display.step_animation(), VISITED_FRAME_INTERVAL)

        # Visitor leaves while gate is closed: animation stops and sends nothing on ticks.
        display.update_joined(0)
        self.assertEqual(scene.joined, 0)
        count_before = len(sent)
        self.assertEqual(display.step_animation(), IDLE_POLL_INTERVAL)
        self.assertEqual(len(sent), count_before)

    def test_full_session_lifecycle_on_128x64_panel(self) -> None:
        scene, sent, display = _make_harness(panel=0)

        display.start_session(b"TomNook", 6, gate_open=True)
        self.assertEqual(len(sent), 2)
        self.assertEqual(sent[0][0], screen_render.OP_SPRITE)
        self.assertEqual(sent[1][0], screen_render.OP_LOBBY)
        self.assertEqual(scene.now.show, screen_render.LOBBY)
        self.assertEqual(scene.now.title, b"ACNH CH6")
        self.assertEqual(scene.now.line, b"TomNook")
        self.assertEqual((scene.joined, scene.seats, scene.stars), (0, 1, 0))

        frame, power = scene.draw(screen_render.HOSTING, 0, 0, 0, 0, 1000)
        self.assertEqual(power, screen_render.ON)
        grid = screen_render.pixels(frame)
        self.assertGreater(sum(grid[y][x] for y in range(64) for x in range(64)), 50)
        self.assertGreater(sum(grid[y][x] for y in range(64) for x in range(64, 128)), 400)

        # Duplicate and out-of-range counts are deduplicated and clamped.
        display.update_joined(1)
        count_before = len(sent)
        display.update_joined(1)
        display.update_joined(4)
        self.assertEqual(len(sent), count_before)
        self.assertEqual(scene.joined, 1)

        # Unchanged gate and unchanged host do not resend commands.
        display.update_gate(gate_open=False)
        count_before = len(sent)
        display.update_gate(gate_open=False)
        display.update_host(b"TomNook")
        self.assertEqual(len(sent), count_before)

        # Non-ASCII host name update switches cleanly to fallback text.
        display.update_host("狸克".encode())
        self.assertEqual(scene.now.title, b"ACNH")
        self.assertEqual(scene.now.line, b"Dodo CH6")

        # Radio returning to IDLE causes the firmware to drop back to AUTO.
        scene.draw(screen_render.IDLE, 0, 0, 0, 0, 1500)
        self.assertEqual(scene.now.show, screen_render.AUTO)

        # Ending and starting a new session re-uploads both sprite and lobby.
        display.end_session()
        count_before = len(sent)
        display.start_session(b"Isabelle", 11, gate_open=True)
        self.assertEqual(len(sent) - count_before, 2)
        self.assertEqual(sent[-2][0], screen_render.OP_SPRITE)
        self.assertEqual(sent[-1][0], screen_render.OP_LOBBY)
        self.assertEqual(scene.now.title, b"ACNH CH11")
        self.assertEqual(scene.now.line, b"Isabelle")

    def test_compact_72x40_panel_renders_inside_window(self) -> None:
        scene, _, display = _make_harness(panel=1)
        display.start_session("岛主".encode(), 6, gate_open=True)

        frame, _ = scene.draw(screen_render.HOSTING, 0, 0, 0, 0, 1000)
        grid = screen_render.pixels(frame)
        inside = sum(
            grid[y][x]
            for y in range(screen_render.SMALL_Y, screen_render.SMALL_Y + screen_render.SMALL_H)
            for x in range(screen_render.SMALL_X, screen_render.SMALL_X + screen_render.SMALL_W)
        )
        outside = sum(grid[y][x] for y in range(64) for x in range(128)) - inside
        self.assertGreater(inside, 50)
        self.assertEqual(outside, 0)

    def test_disabled_display_sends_nothing(self) -> None:
        sent: list[bytes] = []
        display = BridgeDisplay(enabled=False, send=lambda p: sent.append(p) or True)

        display.start_session(b"TomNook", 6, gate_open=True)
        display.step_animation()
        display.update_joined(1)
        display.update_gate(gate_open=False)
        display.update_host(b"Isabelle")
        display.end_session()

        self.assertEqual(sent, [])

    def test_invalid_seat_count_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            BridgeDisplay(enabled=True, seats=0)
        with self.assertRaises(ValueError):
            BridgeDisplay(enabled=True, seats=4)


if __name__ == "__main__":
    unittest.main()
