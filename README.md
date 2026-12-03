# ACNH LDN Bridge

[简体中文](README.zh-CN.md)

## Project purpose

ACNH LDN Bridge lets an unmodified retail console join the local-play island
hosted by *Animal Crossing: New Horizons* in
[Project Dodo](https://github.com/Nycolazs/ProjectDodo).

I built this bridge to collect all six fruits on my own island. I can import a
community island save into Project Dodo, open the airport for local play,
and visit from my unmodified Switch to bring missing fruit or other items
back home.

The source save is Anrei's post-game flat island on GBAtemp, listed as version
`3.0.1`. For local play with this bridge, run the game at version `3.0.3` on
both the Switch and Project Dodo.
[Anrei's island save on GBAtemp](https://gbatemp.net/download/animal-crossing-new-horizons-post-game-dlc-empty-flat-island-empty-critterpedia-all-unlocked.39784/)

The bridge takes the island from Project Dodo's `ldn_mitm` interface, publishes
the same LDN session over an ESP32-C3 running pokeldn's LDN wireless base
firmware, and translates the LDN control traffic and Pia UDP traffic and
addresses between the two networks. No custom firmware or homebrew is installed
on the console.

This project is specifically for the Nintendo Switch release of
*Animal Crossing: New Horizons*. It is not a general-purpose emulator network
adapter and does not provide the game, the recompiled executable, console keys,
or local-play credentials.

## Upstream dependencies

The tested tree uses the following upstream revisions. The bridge imports
private parts of the LDN stack, so these revisions and patches are part of the
supported configuration.

| Project | Tested revision | License | Role |
| --- | --- | --- | --- |
| [Project Dodo](https://github.com/Nycolazs/ProjectDodo) | `d614b8d9f9c6a7d6b1ad5a6b074f4a84f285d679` | MIT | Runs the recompiled game and exposes local play through `ldn_mitm`. |
| [pokeldn](https://github.com/Decryptu/pokeldn) | `52e0de4d62795b8608d72de2c8dd91ffe5792e26` plus the local changes below | AGPL-3.0 | Provides the ESP32 radio stack, userspace IPv4 handling, LDN transport, and Pia v9 implementation. |
| [ldn-bridge](https://github.com/pythagoras88/ldn-bridge) | `5b2fc8123126906e03ea517e897b6e1a1048b75f` | GPL-3.0 | Provides the `ldn_mitm` control-plane structures, emulator scanner, and host tracker. |
| [kinnay/LDN](https://github.com/kinnay/LDN), vendored by pokeldn | Included in the tested pokeldn tree | GPL-3.0 | Implements Nintendo's over-the-air LDN protocol. |

The tested pokeldn tree contains three required or experiment-related local
changes:

- `pokeldn/ldn/esp32_wlan.py` allows Project Dodo's advertised host MAC address
  to be assigned to the ESP32 access point.
- `pokeldn/ldn/userspace_ip.py` adds proxy ARP and accepts UDP addressed to the
  synthetic Pia endpoint instead of only the radio's own IPv4 address.
- `pokeldn/vendor/LDN/ldn/__init__.py` allows the LDN network ID to be fixed
  through `POKELDN_LDN_NETWORK_ID`.

The active Python environment also uses `trio`, `pycryptodome`, `pyserial`, and
`zstandard` from pokeldn's pinned runtime requirements.

[Windows setup](SETUP.md)

### Protocol references

- The NintendoClients wiki documents Switch wireless discovery and the
  application data that Pia carries in LDN advertisements.
  [LDN Protocol](https://github.com/kinnay/NintendoClients/wiki/LDN-Protocol) ·
  [LDN Application Data (Pia)](https://github.com/kinnay/NintendoClients/wiki/LDN-Application-Data-%28Pia%29)
- The wiki describes Pia packet headers, station connection, mesh join, and
  node updates in Pia 5.x local play.
  [Pia Protocol](https://github.com/kinnay/NintendoClients/wiki/Pia-Protocol) ·
  [Station Protocol](https://github.com/kinnay/NintendoClients/wiki/Station-Protocol) ·
  [Mesh Protocol](https://github.com/kinnay/NintendoClients/wiki/Mesh-Protocol) ·
  [Local Protocol](https://github.com/kinnay/NintendoClients/wiki/Local-Protocol)
- The ENL key generation notes document the algorithm and the
  *Animal Crossing: New Horizons* configuration.
  [ENL Key Generation](https://github.com/kinnay/NintendoClients/wiki/ENL-Key-Generation#animal-crossing-new-horizons)
- The Pokémon Sword and Shield LAN clients provide Python and C# examples
  of Pia station connection and mesh join.
  [swsh-lan-client](https://github.com/lincoln-lm/swsh-lan-client) ·
  [PokePiaSWSH](https://github.com/kwsch/PokePiaSWSH)

## Hardware preparation

The tested setup requires:

- **ESP32-C3 development board** connected to the PC with a USB data cable.
- An unmodified retail Switch running *Animal Crossing: New Horizons*.
  Use game version `3.0.3` on both the Switch and Project Dodo. This is the only
  version verified with the bridge.
- A PC running Project Dodo with local play enabled and the airport open.
- pokeldn's ESP32 **LDN wireless base firmware** installed on the ESP32-C3.
- A working serial connection between the PC and the ESP32-C3.
- A `prod.keys` file supplied locally by the user for LDN/Pia transport crypto.
- The current ACNH LDN passphrase extracted from the local Project Dodo process
  or its redirected stdout.

The `prod.keys` file, captured passphrase, Project Dodo game data, raw radio
traces, and logs containing player names or MAC addresses are local material.
They must not be included in a release, issue report, or public log attachment.

## Tested environment

- Computer: ASUS TUF Gaming A15 `FA506IV`
- CPU: AMD Ryzen 7 4800H, 8 cores / 16 threads
- RAM: 23.4 GiB visible to Windows
- GPU: NVIDIA GeForce RTX 2060 and AMD Radeon integrated graphics
- OS: Windows 11 Pro Insider Preview, version `10.0.28020`
- Python: CPython `3.12.10` in a Windows virtual environment
- Recompiled game: Project Dodo reporting *Animal Crossing: New Horizons*
  version `3.0.3`
- Radio board: ESP32-C3 using a `USB-SERIAL CH340K` adapter on `COM7`
- Serial speed: `921600` baud
- Console: one unmodified retail Switch
- Network transport: LDN over an ESP32 access point, with Pia v9 traffic

The tested session progressed through LDN authentication, Pia connection and
mesh setup, and continued game traffic. The bridge rewrote Project Dodo's PC LAN
addresses to the link-local addresses assigned by the ESP32-C3 local network.

Not yet established by this test: other computers, other ESP32-C3 boards or USB
bridges, other ACNH versions, multiple consoles on one bridge, long-duration
stability, and installation from a clean checkout.
