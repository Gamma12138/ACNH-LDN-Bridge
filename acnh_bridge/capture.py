"""Recover the ACNH local-play passphrase from Project Dodo.

Project Dodo logs the complete ``nn::ldn::SecurityConfig`` when the game opens
local play, so the preferred source is ``nx_play.log``. When that file is
missing, Windows builds can fall back to scanning the running ``acnh.exe`` heap
for the written bytes. The tool validates the 0x44-byte SecurityConfig and writes
the passphrase to a private local file without printing it.
"""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import os
import re
import struct
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .paths import REPO_ROOT

if TYPE_CHECKING:
    from collections.abc import Iterator

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
PROCESS_VM_READ = 0x0010
MEM_COMMIT = 0x1000
PAGE_NOACCESS = 0x01
PAGE_GUARD = 0x100

MARKER = b"security config "
HEX_PAIR = re.compile(rb"(?i)(?<![0-9a-f])([0-9a-f]{2})(?![0-9a-f])")
SECURITY_CONFIG_SIZE = 0x44
MAX_PASSPHRASE_SIZE = 0x40
DEFAULT_OUTPUT = REPO_ROOT / ".acnh_ldn_passphrase.hex"


class MEMORY_BASIC_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BaseAddress", ctypes.c_void_p),
        ("AllocationBase", ctypes.c_void_p),
        ("AllocationProtect", wintypes.DWORD),
        ("PartitionId", wintypes.WORD),
        ("RegionSize", ctypes.c_size_t),
        ("State", wintypes.DWORD),
        ("Protect", wintypes.DWORD),
        ("Type", wintypes.DWORD),
    ]


def _load_kernel32() -> Any | None:
    if os.name != "nt":
        return None
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.VirtualQueryEx.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        ctypes.POINTER(MEMORY_BASIC_INFORMATION),
        ctypes.c_size_t,
    ]
    kernel32.VirtualQueryEx.restype = ctypes.c_size_t
    kernel32.ReadProcessMemory.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_size_t,
        ctypes.POINTER(ctypes.c_size_t),
    ]
    kernel32.ReadProcessMemory.restype = wintypes.BOOL
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    return kernel32


kernel32: Any | None = _load_kernel32()


def find_game_pid() -> int:
    if os.name != "nt":
        raise RuntimeError("acnh.exe process discovery is available on Windows only")
    result = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq acnh.exe", "/FO", "CSV", "/NH"],
        check=True,
        capture_output=True,
        text=True,
    )
    rows = [row.strip('"').split('","') for row in result.stdout.splitlines() if row]
    rows = [row for row in rows if len(row) >= 2 and row[0].lower() == "acnh.exe"]
    if len(rows) != 1:
        raise RuntimeError(f"Expected one acnh.exe process, found {len(rows)}")
    return int(rows[0][1])


def process_executable_path(pid: int) -> Path | None:
    if kernel32 is None:
        return None
    process = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not process:
        return None
    try:
        size = wintypes.DWORD(32768)
        buffer = ctypes.create_unicode_buffer(size.value)
        if not kernel32.QueryFullProcessImageNameW(process, 0, buffer, ctypes.byref(size)):
            return None
        return Path(buffer.value)
    finally:
        kernel32.CloseHandle(process)


def readable_regions(process: Any) -> Iterator[tuple[int, int]]:
    if kernel32 is None:
        raise RuntimeError("process memory scanning is available on Windows only")
    address = 0
    maximum = 0x7FFFFFFFFFFF
    info = MEMORY_BASIC_INFORMATION()
    while address < maximum:
        size = kernel32.VirtualQueryEx(
            process, ctypes.c_void_p(address), ctypes.byref(info), ctypes.sizeof(info)
        )
        if not size:
            break
        base = int(info.BaseAddress or 0)
        region_size = int(info.RegionSize)
        if info.State == MEM_COMMIT and not info.Protect & (PAGE_NOACCESS | PAGE_GUARD):
            yield base, region_size
        next_address = base + region_size
        address = next_address if next_address > address else address + 0x1000


def scan(process: Any) -> dict[bytes, str]:
    """Scan the process heap for a written SecurityConfig."""
    if kernel32 is None:
        raise RuntimeError("process memory scanning is available on Windows only")
    candidates: dict[bytes, str] = {}
    marker_utf16 = MARKER.decode().encode("utf-16-le")
    for base, size in readable_regions(process):
        remaining = size
        address = base
        carry = b""
        while remaining:
            take = min(4 * 1024 * 1024, remaining)
            buffer = ctypes.create_string_buffer(take)
            read = ctypes.c_size_t()
            ok = kernel32.ReadProcessMemory(
                process,
                ctypes.c_void_p(address),
                buffer,
                take,
                ctypes.byref(read),
            )
            if ok and read.value:
                data = carry + buffer.raw[: read.value]
                for marker in (MARKER, marker_utf16):
                    start = 0
                    while True:
                        index = data.find(marker, start)
                        if index < 0:
                            break
                        tail = data[index + len(marker) : index + len(marker) + 420]
                        pairs = [bytes.fromhex(value.decode()) for value in HEX_PAIR.findall(tail)]
                        if len(pairs) >= SECURITY_CONFIG_SIZE:
                            config = b"".join(pairs[:SECURITY_CONFIG_SIZE])
                            mode, phrase_size = struct.unpack_from("<HH", config)
                            if phrase_size <= MAX_PASSPHRASE_SIZE:
                                phrase = config[4 : 4 + phrase_size]
                                if phrase:
                                    candidates[phrase] = (
                                        f"mode={mode} len={phrase_size} at "
                                        f"0x{address - len(carry) + index:x}"
                                    )
                        start = index + 1
                carry = data[-400:]
            else:
                carry = b""
            address += read.value if ok else take
            remaining -= take
    return candidates


def scan_log(path: Path) -> dict[bytes, str]:
    """Read the latest SecurityConfig value from a Project Dodo runtime log."""
    candidates: dict[bytes, str] = {}
    if not path.exists():
        return candidates
    for line_number, line in enumerate(path.read_bytes().splitlines(), start=1):
        index = line.find(MARKER)
        if index < 0:
            continue
        packed_hex = re.sub(rb"[^0-9a-f]", b"", line[index + len(MARKER) :], flags=re.IGNORECASE)
        try:
            pairs = [
                bytes.fromhex(packed_hex[offset : offset + 2].decode())
                for offset in range(0, min(len(packed_hex), SECURITY_CONFIG_SIZE * 2), 2)
            ]
        except ValueError:
            # A line still being written can end on a half byte; ignore it and keep the
            # last complete record.
            continue
        if len(pairs) < SECURITY_CONFIG_SIZE:
            continue
        config = b"".join(pairs[:SECURITY_CONFIG_SIZE])
        mode, phrase_size = struct.unpack_from("<HH", config)
        if phrase_size > MAX_PASSPHRASE_SIZE:
            continue
        phrase = config[4 : 4 + phrase_size]
        if phrase:
            candidates = {phrase: f"mode={mode} len={phrase_size} log line {line_number}"}
    return candidates


def discover_log_paths(game_pid: int | None = None) -> list[Path]:
    paths: list[Path] = []
    if configured := os.environ.get("NX_LOG"):
        paths.append(Path(configured))

    paths.extend(
        (
            REPO_ROOT / ".acnh_stdout.log",
            Path.cwd() / "nx_play.log",
            Path.cwd() / "private" / "acnh" / "nx_play.log",
            Path.cwd() / "recompdata" / "game" / "nx_play.log",
        )
    )

    if game_pid is not None and (executable := process_executable_path(game_pid)):
        for directory in (executable.parent, executable.parent.parent):
            paths.extend(
                (
                    directory / "nx_play.log",
                    directory / "game" / "nx_play.log",
                    directory / "logs" / "nx_play.log",
                    directory / "recompdata" / "game" / "nx_play.log",
                )
            )

    seen: set[Path] = set()
    found: list[Path] = []
    for path in paths:
        if path not in seen and path.is_file():
            seen.add(path)
            found.append(path)
    return found


def run_capture(output: Path = DEFAULT_OUTPUT, log_path: Path | None = None) -> int:
    """Recover one SecurityConfig and write its passphrase; returns an exit code."""
    log_paths = [log_path] if log_path else []
    game_pid: int | None = None
    if not log_paths and os.name == "nt":
        with contextlib.suppress(RuntimeError, OSError, ValueError):
            game_pid = find_game_pid()
    if not log_paths:
        log_paths = discover_log_paths(game_pid)

    candidates: dict[bytes, str] = {}
    source = ""
    log_candidates: list[tuple[float, Path, dict[bytes, str]]] = []
    for path in log_paths:
        if not path.is_file():
            print(f"Project Dodo log not found: {path}", file=sys.stderr)
            return 1
        found = scan_log(path)
        if found:
            log_candidates.append((path.stat().st_mtime, path, found))
    if log_candidates:
        _, selected_path, candidates = max(log_candidates, key=lambda item: item[0])
        source = f"Project Dodo log {selected_path.name}"

    if not candidates and os.name == "nt":
        try:
            if game_pid is None:
                game_pid = find_game_pid()
            if kernel32 is None:
                raise RuntimeError("process memory scanning is unavailable")
            process = kernel32.OpenProcess(
                PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ,
                False,
                game_pid,
            )
            if not process:
                raise OSError(ctypes.get_last_error(), "OpenProcess failed")
            try:
                candidates = scan(process)
            finally:
                kernel32.CloseHandle(process)
            source = "acnh.exe memory"
        except (OSError, RuntimeError, ValueError) as error:
            print(f"Could not recover SecurityConfig: {error}", file=sys.stderr)
            return 1

    if not candidates:
        print(
            "No complete SecurityConfig was found. Open local play again and pass Project "
            "Dodo's nx_play.log with --log; closing and reopening local play creates a "
            "fresh entry.",
            file=sys.stderr,
        )
        return 2
    if len(candidates) > 1:
        print(
            f"Found {len(candidates)} passphrase candidates. Run this while only one "
            "local-play session is open so the result is unambiguous.",
            file=sys.stderr,
        )
        return 3

    phrase, detail = next(iter(candidates.items()))
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(phrase.hex(), encoding="ascii")
    with contextlib.suppress(OSError):
        output.chmod(0o600)
    print(
        f"Recovered one SecurityConfig from {source} ({detail}). Wrote it to "
        f"{output.name}; value not shown."
    )
    return 0


def capture_main(argv: list[str] | None = None) -> int:
    """Command line for ``python -m acnh_bridge.capture``."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--log",
        type=Path,
        help="Project Dodo nx_play.log; otherwise discover common locations",
    )
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)
    return run_capture(args.output, args.log)


if __name__ == "__main__":
    raise SystemExit(capture_main())
