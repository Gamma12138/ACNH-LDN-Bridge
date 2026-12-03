"""Recover the ACNH local-play passphrase from a locally running Project Dodo process.

Project Dodo logs the complete nn::ldn::SecurityConfig when the game opens local play. The
written bytes may still be present in the process's readable heap after the console write. This
tool scans the process for the log marker, validates the 0x44-byte SecurityConfig, and writes the
passphrase to a private local file without printing it.
"""

from __future__ import annotations

import ctypes
import os
import re
import struct
import sys
from ctypes import wintypes
from pathlib import Path


PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
PROCESS_VM_READ = 0x0010
MEM_COMMIT = 0x1000
PAGE_NOACCESS = 0x01
PAGE_GUARD = 0x100

MARKER = b"security config "
HEX_PAIR = re.compile(rb"(?i)(?<![0-9a-f])([0-9a-f]{2})(?![0-9a-f])")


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
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL


def find_game_pid() -> int:
    import subprocess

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


def readable_regions(process):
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
        if (
            info.State == MEM_COMMIT
            and not info.Protect & (PAGE_NOACCESS | PAGE_GUARD)
        ):
            yield base, region_size
        next_address = base + region_size
        address = next_address if next_address > address else address + 0x1000


def scan(process):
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
                        if len(pairs) >= 0x44:
                            config = b"".join(pairs[:0x44])
                            mode, phrase_size = struct.unpack_from("<HH", config)
                            if phrase_size <= 0x40:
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
    """Read SecurityConfig values from a redirected Project Dodo stdout log."""
    candidates: dict[bytes, str] = {}
    if not path.exists():
        return candidates
    for line_number, line in enumerate(
        path.read_bytes().splitlines(), start=1
    ):
        index = line.find(MARKER)
        if index < 0:
            continue
        packed_hex = re.sub(
            rb"[^0-9a-f]", b"", line[index + len(MARKER) :], flags=re.I
        )
        pairs = [
            bytes.fromhex(packed_hex[offset : offset + 2].decode())
            for offset in range(0, min(len(packed_hex), 0x44 * 2), 2)
        ]
        if len(pairs) < 0x44:
            continue
        config = b"".join(pairs[:0x44])
        mode, phrase_size = struct.unpack_from("<HH", config)
        if phrase_size > 0x40:
            continue
        phrase = config[4 : 4 + phrase_size]
        if phrase:
            candidates[phrase] = f"mode={mode} len={phrase_size} log line {line_number}"
    return candidates


def main() -> int:
    candidates = scan_log(Path(__file__).resolve().parent / ".acnh_stdout.log")
    source = "redirected Project Dodo log"
    try:
        if not candidates:
            pid = find_game_pid()
            process = kernel32.OpenProcess(
                PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ, False, pid
            )
            if not process:
                raise OSError(ctypes.get_last_error(), "OpenProcess failed")
            try:
                candidates = scan(process)
            finally:
                kernel32.CloseHandle(process)
            source = "acnh.exe memory"
    except Exception as error:
        print(f"Could not recover SecurityConfig: {error}", file=sys.stderr)
        return 1

    if not candidates:
        print(
            "No complete SecurityConfig remained in acnh.exe memory. Close the game and start "
            "its executable from PowerShell with stdout redirected, then open local play again.",
            file=sys.stderr,
        )
        return 2
    if len(candidates) > 1:
        print(
            f"Found {len(candidates)} passphrase candidates. Run this while only one local-play "
            "session is open so the result is unambiguous.",
            file=sys.stderr,
        )
        return 3

    phrase, detail = next(iter(candidates.items()))
    output = Path(__file__).resolve().parent / ".acnh_ldn_passphrase.hex"
    output.write_text(phrase.hex(), encoding="ascii")
    try:
        os.chmod(output, 0o600)
    except OSError:
        pass
    print(
        f"Recovered one SecurityConfig from {source} ({detail}). Wrote it to "
        f"{output.name}; value not shown."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
