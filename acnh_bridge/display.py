"""Drive the pokeldn ESP32 OLED screen with an animated Animal Crossing layout.

Uses only the existing firmware DISPLAY (0x0E) protocol: OP_SPRITE uploads a
1-bit ACNH leaf icon to slot 0, OP_LOBBY shows the host and gate state, and
OP_JOINED updates the connected visitor count without re-uploading the sprite.
While waiting for a Switch to join, a lightweight background task cycles a
precomputed rocking leaf animation and an ``OPEN...`` indicator; once a visitor
lands, the cadence slows to 1 Hz so game traffic keeps the serial link.
Boards without a screen ignore DISPLAY commands with ESP_ERR_NOT_FOUND.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

SPRITE_SIZE = 56
MAX_LOBBY_CHARS = 10
DEFAULT_SEATS = 1
SCREEN_TITLE = "ACNH"
GATE_OPEN_LABEL = "GATE OPEN"
GATE_CLOSED_LABEL = "CLOSED"
WAITING_GATE_LABELS = ("OPEN.", "OPEN..", "OPEN...")

WAITING_FRAME_COUNT = 8
VISITED_FRAME_COUNT = 4
WAITING_FRAME_INTERVAL = 0.33
VISITED_FRAME_INTERVAL = 1.0
IDLE_POLL_INTERVAL = 0.5
WAITING_LABEL_STRIDE = 2

# Sparkle coordinates kept in the clear corners around the leaf silhouette.
_SPARKLE_SPOTS: tuple[tuple[int, int], ...] = (
    (9, 10),
    (46, 10),
    (47, 45),
)


def _is_printable_ascii(text: str) -> bool:
    return bool(text) and all(0x20 <= ord(ch) <= 0x7E for ch in text)


def format_lobby_text(raw_name: bytes, channel: int) -> tuple[str, str]:
    """Return ``(title, name)`` safe for both 128x64 and 72x40 panels.

    The firmware font is 5x7 ASCII only and the 128x64 lobby view clips each
    left-half line to 10 characters. Non-ASCII host names fall back to an
    English channel label instead of rendering question marks.
    """
    try:
        decoded = raw_name.split(b"\0", 1)[0].decode("utf-8").strip()
    except UnicodeDecodeError:
        decoded = ""
    if _is_printable_ascii(decoded):
        return f"{SCREEN_TITLE} CH{channel}"[:MAX_LOBBY_CHARS], decoded[:MAX_LOBBY_CHARS]
    return SCREEN_TITLE, f"Dodo CH{channel}"[:MAX_LOBBY_CHARS]


def _in_vein(s: float, t: float) -> bool:
    """Cut clean dark veins into the solid leaf body."""
    if -12.5 <= s <= 12.0:
        curve = -0.008 * (s * s) + 0.2
        if abs(t - curve) <= 1.0:
            return True
    if -0.5 <= s <= 6.5:
        branch_t = -0.85 * (s + 0.5) - 0.6
        if -6.8 <= t <= -1.2 and abs(t - branch_t) <= 0.85:
            return True
    if -8.5 <= s <= -2.0:
        branch_t = 0.85 * (s + 8.5) + 0.6
        if 1.2 <= t <= 6.2 and abs(t - branch_t) <= 0.85:
            return True
    return False


def _leaf_pixel(x: int, y: int, *, tilt_deg: float = 0.0, offset_y: float = 0.0) -> bool:
    """Evaluate one pixel of the 56x56 1-bit ACNH leaf sprite."""
    # Base orientation tilts ~22 deg clockwise from upright so the tip points
    # toward 12:45 and the signature circular bite notch sits on the right edge.
    angle = math.radians(68.0 - tilt_deg)
    cos_a, sin_a = math.cos(angle), math.sin(angle)
    dx = x - 27.5
    dy = y - (24.5 + offset_y)
    s = dx * cos_a - dy * sin_a
    t = dx * sin_a + dy * cos_a

    # Plump rounded ACNH leaf blade with a soft curved silhouette and clear tip.
    s_min, s_max = -15.5, 22.0
    in_blade = False
    if s_min < s < s_max:
        p = (s - s_min) / (s_max - s_min)
        a_exp, b_exp = 0.48, 0.92
        p_peak = a_exp / (a_exp + b_exp)
        peak = (p_peak**a_exp) * ((1.0 - p_peak) ** b_exp)
        half_w = 18.2 * (p**a_exp) * ((1.0 - p) ** b_exp) / peak
        if abs(t) <= half_w:
            in_blade = True

    # Short gently curved stem extending downward from the base.
    in_stem = False
    if -22.0 <= s <= -13.0:
        stem_center = -0.045 * ((s + 13.0) ** 2)
        stem_half_w = 1.9 + 0.04 * (-13.0 - s)
        if abs(t - stem_center) <= stem_half_w:
            in_stem = True
    elif math.hypot(s + 22.0, t + 0.045 * (9.0**2)) <= 2.2:
        in_stem = True

    if not (in_blade or in_stem):
        return False

    # Signature circular notch bitten out of the lower-right edge.
    notch_s, notch_t, notch_r = -1.5, 17.5, 6.2
    if math.hypot(s - notch_s, t - notch_t) < notch_r:
        return False

    return not (in_blade and _in_vein(s, t))


def _in_sparkle(x: int, y: int, cx: int, cy: int, radius: int) -> bool:
    if radius <= 0:
        return False
    return (x == cx and abs(y - cy) <= radius) or (y == cy and abs(x - cx) <= radius)


@lru_cache(maxsize=32)
def acnh_leaf_sprite(
    *,
    tilt_deg: float = 0.0,
    offset_y: float = 0.0,
    sparkles: tuple[tuple[int, int, int], ...] = (),
) -> tuple[tuple[bool, ...], ...]:
    """Return a cached 56x56 1-bit Animal Crossing leaf bitmap."""
    rows: list[tuple[bool, ...]] = []
    for y in range(SPRITE_SIZE):
        row: list[bool] = []
        for x in range(SPRITE_SIZE):
            lit = _leaf_pixel(x, y, tilt_deg=tilt_deg, offset_y=offset_y)
            if not lit and sparkles:
                lit = any(_in_sparkle(x, y, cx, cy, radius) for cx, cy, radius in sparkles)
            row.append(lit)
        rows.append(tuple(row))
    return tuple(rows)


def _waiting_sparkles(frame: int) -> tuple[tuple[int, int, int], ...]:
    # Stagger two twinkling corner stars across the 8-frame cycle.
    radii = (0, 1, 2, 1, 0, 0, 0, 0)
    spots = (
        (_SPARKLE_SPOTS[0][0], _SPARKLE_SPOTS[0][1], radii[frame % 8]),
        (_SPARKLE_SPOTS[2][0], _SPARKLE_SPOTS[2][1], radii[(frame + 4) % 8]),
    )
    return tuple(spot for spot in spots if spot[2] > 0)


def _visited_sparkles(frame: int) -> tuple[tuple[int, int, int], ...]:
    # Gentle alternating starlight while a Switch visitor is on the island.
    s0, s1, s2 = _SPARKLE_SPOTS
    pattern = (
        ((*s0, 2), (*s2, 1)),
        ((*s1, 2), (*s0, 1)),
        ((*s2, 2), (*s1, 1)),
        ((*s0, 1), (*s2, 2)),
    )
    return pattern[frame % len(pattern)]


@lru_cache(maxsize=1)
def waiting_leaf_frames() -> tuple[tuple[tuple[bool, ...], ...], ...]:
    """Precompute the 8-frame rocking leaf animation for open-gate waiting."""
    frames: list[tuple[tuple[bool, ...], ...]] = []
    for index in range(WAITING_FRAME_COUNT):
        phase = 2.0 * math.pi * index / WAITING_FRAME_COUNT
        tilt = round(7.5 * math.sin(phase), 2)
        offset_y = round(-1.8 * math.cos(phase), 2)
        frames.append(
            acnh_leaf_sprite(
                tilt_deg=tilt,
                offset_y=offset_y,
                sparkles=_waiting_sparkles(index),
            )
        )
    return tuple(frames)


@lru_cache(maxsize=1)
def visited_leaf_frames() -> tuple[tuple[tuple[bool, ...], ...], ...]:
    """Precompute the 4-frame slow-breathing leaf animation for active visits."""
    frames: list[tuple[tuple[bool, ...], ...]] = []
    for index in range(VISITED_FRAME_COUNT):
        phase = 2.0 * math.pi * index / VISITED_FRAME_COUNT
        tilt = round(3.5 * math.sin(phase), 2)
        offset_y = round(-0.8 * math.cos(phase), 2)
        frames.append(
            acnh_leaf_sprite(
                tilt_deg=tilt,
                offset_y=offset_y,
                sparkles=_visited_sparkles(index),
            )
        )
    return tuple(frames)


@lru_cache(maxsize=1)
def _static_sprite_payload() -> bytes:
    from pokeldn.ldn import esp32

    return esp32.display_sprite_payload("ours", [list(row) for row in acnh_leaf_sprite()])


@lru_cache(maxsize=1)
def _waiting_sprite_payloads() -> tuple[bytes, ...]:
    from pokeldn.ldn import esp32

    return tuple(
        esp32.display_sprite_payload("ours", [list(row) for row in frame])
        for frame in waiting_leaf_frames()
    )


@lru_cache(maxsize=1)
def _visited_sprite_payloads() -> tuple[bytes, ...]:
    from pokeldn.ldn import esp32

    return tuple(
        esp32.display_sprite_payload("ours", [list(row) for row in frame])
        for frame in visited_leaf_frames()
    )


def _default_send(payload: bytes) -> bool:
    from pokeldn.ldn import esp32_wlan

    return bool(esp32_wlan.display(payload))


@dataclass(slots=True)
class _LobbyState:
    raw_host_name: bytes
    channel: int
    title: str
    name: str
    gate_open: bool
    joined: int
    code_label: str
    anim_step: int = 0


class BridgeDisplay:
    """Keep the ESP32 OLED synchronized with the active Project Dodo island."""

    def __init__(
        self,
        *,
        enabled: bool,
        send: Callable[[bytes], bool] | None = None,
        seats: int = DEFAULT_SEATS,
    ) -> None:
        if not 1 <= seats <= 3:
            raise ValueError(f"lobby seats must be between 1 and 3, got {seats}")
        self.enabled = enabled
        self._send = send if send is not None else _default_send
        self._seats = seats
        self._state: _LobbyState | None = None
        self._last_sprite: bytes | None = None

    def _clamp_joined(self, count: int) -> int:
        return max(0, min(self._seats, count))

    def _mode(self, state: _LobbyState) -> str:
        if state.joined > 0:
            return "visited"
        if state.gate_open:
            return "waiting"
        return "closed"

    def _code_for_state(self, state: _LobbyState) -> str:
        mode = self._mode(state)
        if mode == "waiting":
            dot_index = (state.anim_step // WAITING_LABEL_STRIDE) % len(WAITING_GATE_LABELS)
            return WAITING_GATE_LABELS[dot_index]
        return GATE_OPEN_LABEL if state.gate_open else GATE_CLOSED_LABEL

    def _sprite_for_state(self, state: _LobbyState) -> bytes:
        mode = self._mode(state)
        if mode == "waiting":
            payloads = _waiting_sprite_payloads()
            return payloads[state.anim_step % len(payloads)]
        if mode == "visited":
            payloads = _visited_sprite_payloads()
            return payloads[state.anim_step % len(payloads)]
        return _static_sprite_payload()

    def _send_sprite(self, payload: bytes, *, force: bool = False) -> None:
        if not force and payload == self._last_sprite:
            return
        self._send(payload)
        self._last_sprite = payload

    def _send_lobby(self, state: _LobbyState) -> None:
        from pokeldn.ldn import esp32

        payload = esp32.display_lobby_payload(
            state.title,
            state.name,
            state.joined,
            self._seats,
            0,
            state.code_label,
        )
        self._send(payload)

    def _send_joined(self, joined: int) -> None:
        from pokeldn.ldn import esp32

        self._send(esp32.display_joined_payload(joined))

    def start_session(
        self,
        raw_host_name: bytes,
        channel: int,
        *,
        gate_open: bool,
        joined: int = 0,
    ) -> None:
        """Upload the initial leaf frame and show the island lobby on the OLED."""
        if not self.enabled:
            return
        title, name = format_lobby_text(raw_host_name, channel)
        state = _LobbyState(
            raw_host_name=raw_host_name,
            channel=channel,
            title=title,
            name=name,
            gate_open=gate_open,
            joined=self._clamp_joined(joined),
            code_label="",
            anim_step=0,
        )
        state.code_label = self._code_for_state(state)
        self._send_sprite(self._sprite_for_state(state), force=True)
        self._send_lobby(state)
        self._state = state

    def update_gate(self, *, gate_open: bool) -> None:
        """Update the gate status line and switch the leaf cadence when needed."""
        if not self.enabled or self._state is None or self._state.gate_open == gate_open:
            return
        self._state.gate_open = gate_open
        self._state.anim_step = 0
        self._state.code_label = self._code_for_state(self._state)
        self._send_sprite(self._sprite_for_state(self._state))
        self._send_lobby(self._state)

    def update_host(self, raw_host_name: bytes) -> None:
        """Refresh the host line when the published island metadata changes."""
        if not self.enabled or self._state is None:
            return
        title, name = format_lobby_text(raw_host_name, self._state.channel)
        if title == self._state.title and name == self._state.name:
            return
        self._state.raw_host_name = raw_host_name
        self._state.title = title
        self._state.name = name
        self._send_lobby(self._state)

    def update_joined(self, count: int) -> None:
        """Update the visitor count and adjust animation cadence on join/leave."""
        if not self.enabled or self._state is None:
            return
        clamped = self._clamp_joined(count)
        if clamped == self._state.joined:
            return
        previous_mode = self._mode(self._state)
        self._state.joined = clamped
        new_mode = self._mode(self._state)
        new_code = self._code_for_state(self._state)
        if new_mode != previous_mode:
            self._state.anim_step = 0
            new_code = self._code_for_state(self._state)
            self._send_sprite(self._sprite_for_state(self._state))
        if new_code != self._state.code_label:
            self._state.code_label = new_code
            self._send_lobby(self._state)
        else:
            self._send_joined(clamped)

    def step_animation(self) -> float:
        """Advance the OLED animation by one frame and return the next delay in seconds."""
        if not self.enabled or self._state is None:
            return IDLE_POLL_INTERVAL
        mode = self._mode(self._state)
        if mode == "closed":
            return IDLE_POLL_INTERVAL
        self._state.anim_step += 1
        self._send_sprite(self._sprite_for_state(self._state))
        new_code = self._code_for_state(self._state)
        if new_code != self._state.code_label:
            self._state.code_label = new_code
            self._send_lobby(self._state)
        return WAITING_FRAME_INTERVAL if mode == "waiting" else VISITED_FRAME_INTERVAL

    async def run_animation(self) -> None:
        """Background Trio task that keeps the leaf animation running during a session."""
        if not self.enabled:
            return
        import trio

        delay = WAITING_FRAME_INTERVAL
        while True:
            await trio.sleep(delay)
            delay = self.step_animation()

    def end_session(self) -> None:
        """Clear cached screen state so the next AP session re-uploads the sprite."""
        self._state = None
        self._last_sprite = None
