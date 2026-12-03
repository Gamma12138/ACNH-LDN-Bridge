"""Check a USB serial port for an ESP32-C3 running the pokeldn LDN radio firmware."""

from __future__ import annotations

import argparse

from serial import SerialException
from serial.tools import list_ports

from .paths import add_vendor_paths

add_vendor_paths()


def check_port(port: str) -> bool:
    from pokeldn.ldn import esp32

    print(f"{port}: USB serial port detected. Checking the radio firmware...", flush=True)
    try:
        radio = esp32.Radio.open_serial(port, fast_baud=0, check_protocol=False)
    except SerialException:
        print(
            f"WARNING: {port} could not be opened. Close any serial monitor or "
            "bridge using it and try again."
        )
        return False
    except (esp32.RadioError, IndexError):
        print(
            f"WARNING: {port} returned no usable pokeldn firmware reply. "
            "Check the cable and the flashed firmware."
        )
        return False

    info = radio.info
    radio.close()
    if info.text.split(maxsplit=1)[:1] != ["pokeldn-radio"]:
        print(f"WARNING: {port} returned an unrecognized firmware identity.")
        return False

    version = ".".join(map(str, esp32.firmware_version(info))) or "unknown"
    print(f"{port}: pokeldn LDN radio firmware detected (version {version}).")
    if info.target != "esp32c3":
        print(
            f"WARNING: {port} did not identify as an ESP32-C3. "
            "Check the board and the firmware target."
        )
        return False

    print(f"{port}: ESP32-C3 confirmed.")
    if info.version != esp32.PROTOCOL_VERSION:
        print(
            f"WARNING: {port} radio protocol {info.version} is incompatible "
            "with this setup."
        )
        return False

    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=str.upper, help="Limit the check to this serial port")
    args = parser.parse_args(argv)

    ports = sorted(
        port
        for port in list_ports.comports()
        if (port.device.upper() == args.port if args.port else port.vid is not None)
    )
    if not ports:
        requested = args.port or "a USB serial port"
        print(
            f"WARNING: Could not find {requested}. "
            "Connect the ESP32-C3 using a USB data cable."
        )
        return 1
    for port in ports:
        if check_port(port.device):
            print(f"Radio ready on {port.device.upper()}.")
            return 0

    print("WARNING: No usable ESP32-C3 with pokeldn LDN radio firmware was confirmed.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
