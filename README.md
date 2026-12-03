# ACNH LDN Bridge

[简体中文](README.zh-CN.md)

> [!IMPORTANT]
> **We strongly recommend using an AI agent.** Have it read the project
> instructions from the repository root, explain how the bridge works, and
> handle environment checks, setup, and startup whenever possible.
> [AGENTS.md](AGENTS.md)

## Project purpose

ACNH LDN Bridge lets an unmodified Nintendo Switch visit an
*Animal Crossing: New Horizons* island hosted in Project Dodo via Local Play.

I built this bridge to collect all six fruits on my island. I didn't have
anyone to trade with or the budget for a Nintendo Switch Online membership,
so I wanted a way to bring the missing fruit home through Local Play.

Project Dodo can import compatible community island saves. Run the
recompiled game on your PC, open the airport gate to visitors via Local Play,
and then start the bridge. Search for the island via Local Play at the
airport on your unmodified Switch. Some community islands have materials
and Bells to share, so visitors can bring supplies home and pay off Tom
Nook's loans sooner.

The example save is Anrei's post-game flat island on GBAtemp, listed as version
`3.0.1`. For local play with this bridge, run the game at version `3.0.3` on
both the Switch and Project Dodo.
[Anrei's island save on GBAtemp](https://gbatemp.net/download/animal-crossing-new-horizons-post-game-dlc-empty-flat-island-empty-critterpedia-all-unlocked.39784/)

The bridge reads the island session from Project Dodo's `ldn_mitm` interface
and advertises it on a wireless LDN network created by an ESP32-C3 running
pokeldn's LDN wireless base firmware. The bridge relays game UDP traffic in
both directions and rewrites addresses as needed in Pia packets sent from
Project Dodo to the Switch.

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
| [pokeldn](https://github.com/Decryptu/pokeldn) | `52e0de4d62795b8608d72de2c8dd91ffe5792e26` plus the local changes below | AGPL-3.0 | Provides the ESP32 radio stack, userspace IPv4 handling, LDN transport, and Pia packet handling. |
| [ldn-bridge](https://github.com/pythagoras88/ldn-bridge) | `5b2fc8123126906e03ea517e897b6e1a1048b75f` | GPL-3.0 | Provides the `ldn_mitm` control-plane structures, emulator scanner, and host tracker. |
| [kinnay/LDN](https://github.com/kinnay/LDN), vendored by pokeldn | Included in the tested pokeldn tree | GPL-3.0 | Implements Nintendo's over-the-air LDN protocol. |

The [bridge patch](patches/pokeldn-acnh.patch) makes three changes in the
pokeldn submodule.

- `pokeldn/ldn/esp32_wlan.py` allows Project Dodo's advertised host MAC address
  to be assigned to the ESP32 access point.
- `pokeldn/ldn/userspace_ip.py` adds proxy ARP and accepts UDP addressed to the
  synthetic Pia endpoint instead of only the radio's own IPv4 address.
- `vendor/LDN/ldn/__init__.py` lets you fix the third octet of the wireless
  `169.254.x.0/24` subnet with the optional `POKELDN_LDN_NETWORK_ID` setting.

The active Python environment also uses `trio`, `pycryptodome`, `pyserial`, and
`zstandard` from pokeldn's pinned runtime requirements.

## Preparing to run the bridge

The tested setup requires:

- **ESP32-C3 development board** connected to the PC with a USB data cable.
- An unmodified retail Switch running *Animal Crossing: New Horizons*.
  Use game version `3.0.3` on both the Switch and Project Dodo. This is the only
  version verified with the bridge.
- A PC running Project Dodo with local play enabled and the airport open.
- pokeldn's ESP32 **LDN wireless base firmware** installed on the ESP32-C3.
- A working serial connection between the PC and the ESP32-C3.
- An IPv4 address assigned to the PC for `--switch-ip`. The tested setup
  uses a loopback alias.
- A locally supplied `prod.keys` file for wireless LDN authentication and encryption.
- The current ACNH LDN passphrase extracted from the local Project Dodo process
  or its redirected stdout.

[Windows setup and launch arguments](SETUP.md)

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
- Console: one unmodified first-generation Nintendo Switch (NS1)
- Network transport: LDN over an ESP32 access point, with Pia traffic using packet header version `9`

The tested session progressed through LDN authentication, Pia connection and
mesh setup, and continued game traffic. The bridge rewrote Project Dodo's PC LAN
addresses to the link-local addresses assigned by the ESP32-C3 local network.

Dependency installation with `uv` and with `venv` + `pip` was verified in
separate clean test copies. The full flow from a clean checkout to visiting
an island on real hardware still needs verification, as do other computers,
ESP32-C3 boards or USB adapters, other game versions, multiple consoles, and
long-running sessions.

Nintendo Switch 2 (NS2) is untested. Test results and compatibility reports
are welcome, especially from NS2 users. [GitHub Issues](https://github.com/Gamma12138/ACNH-LDN-Bridge/issues)

## References and acknowledgments

Thanks to the maintainers of Project Dodo, pokeldn, ldn-bridge, and
kinnay/LDN, and to Anrei for sharing the example island save.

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
