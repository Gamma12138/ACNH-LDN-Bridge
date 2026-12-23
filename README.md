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

This is a nearby Local Play bridge. The Switch must remain within Wi-Fi range
of the ESP32-C3. Internet sessions, Nintendo Switch Online, and remote play are
outside this project's scope.

The direction is one-way: the Switch is the visitor, and Project Dodo hosts the
island. Project Dodo cannot currently join an island hosted on a retail Switch.

The tested topology is one PC host and one Switch visitor. Multiple visitors are
untested and unsupported: every Switch is presented to Project Dodo through the
same PC-side address and UDP socket, so the bridge cannot tell a second visitor
apart from the first.

```text
[retail Switch]
      |
      | LDN Wi-Fi
      v
[ESP32-C3 running pokeldn firmware]
      |
      | USB serial
      v
[ACNH LDN Bridge on PC] <-- localhost --> [Project Dodo]
```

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

The bridge follows that session: when local play ends it takes the access point
down instead of advertising a stale island, and it rebuilds the access point when
the island comes back. Closing the airport gate while someone is visiting keeps
that visitor connected and refuses new arrivals.

This project is specifically for the Nintendo Switch release of
*Animal Crossing: New Horizons*. It is not a general-purpose emulator network
adapter and does not provide the game, the recompiled executable, console keys,
or local-play credentials.

### Local play screenshots

| Island hosted in Project Dodo | Switch finds Blank Isle at the airport |
| --- | --- |
| ![The host character on the island in Project Dodo](docs/screenshots/project-dodo-island.webp) | ![Switch airport dialog listing Blank Isle as a destination](docs/screenshots/switch-island-discovery.webp) |

| Project Dodo shows the visitor's incoming flight | Both players together on the PC-hosted island |
| --- | --- |
| ![Incoming visitor flight shown in Project Dodo](docs/screenshots/project-dodo-arrival.webp) | ![The Switch visitor and PC host together after landing](docs/screenshots/project-dodo-together.webp) |

## Upstream dependencies

The tested tree uses the following upstream revisions. The bridge imports
private parts of the LDN stack, so these revisions and patches are part of the
supported configuration. At startup, the bridge reads both submodule HEADs and
stops on a mismatch instead of running against an untested internal API.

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

These changes currently live in the local patch. Moving the three changes
upstream remains the cleanest way to follow future pokeldn and Project Dodo
Local Play work.

The active Python environment also uses `trio`, `pycryptodome`, `pyserial`, and
`zstandard` from pokeldn's pinned runtime requirements.

Project Dodo is an external application and is not vendored here. Runtime
validation checks its LDN game ID and session shape. The verified source
revision is `d614b8d9f9c6a7d6b1ad5a6b074f4a84f285d679` in
[Nycolazs/ProjectDodo](https://github.com/Nycolazs/ProjectDodo).

The verified `3.0.3` session uses local communication version `34` and Pia
packet header version `9`. The bridge's fixed ACNH Pia game key was observed in
that session. It is neither a `prod.keys` file nor a value produced by
`pia5.ldn_game_key()` for version 34. Startup rejects a different local
communication version so a future game update cannot fail silently.

## Preparing to run the bridge

The tested setup requires:

- **ESP32-C3 development board** connected to the PC with a USB data cable.
- An unmodified retail Switch running *Animal Crossing: New Horizons*.
  Use game version `3.0.3` on both the Switch and Project Dodo. This is the only
  version verified with the bridge.
- A PC running Project Dodo with local play enabled and the airport open.
- pokeldn's ESP32 **LDN wireless base firmware** installed on the ESP32-C3.
- A working serial connection between the PC and the ESP32-C3. Only one program can
  open that port, so close the pokeldn board client or any serial monitor before
  starting the bridge; while the bridge runs, those tools report a busy port.
- An IPv4 address assigned to the PC for the Switch node. `--profile loopback`
  uses `169.254.49.2`, which `scripts\setup.ps1` can add automatically.
- A locally supplied `prod.keys` file for wireless LDN authentication and encryption.
- The current ACNH LDN passphrase, captured from Project Dodo's `nx_play.log`
  and kept in `.acnh_ldn_passphrase.hex`.

**Optional OLED display.** With a compatible display such as an SSD1306
connected to the ESP32-C3, the bridge uses the existing `DISPLAY` protocol
while hosting to show an Animal Crossing leaf icon, the channel or ASCII host
name, visitor count (`0/1 joined` / `1/1 joined`), and gate state (`GATE OPEN`
/ `CLOSED`). When idle or stopped, the board returns to pokeldn's default
screen. Pass `--no-screen` (or `-NoScreen` to `setup.ps1`) to keep the default
pokeldn UI throughout.
[Display and wiring guide](https://github.com/Decryptu/pokeldn/blob/52e0de4d62795b8608d72de2c8dd91ffe5792e26/docs/hardware_esp32.md#the-screen)

[Windows setup and launch arguments](SETUP.md)

### Console keys and session secrets

“Unmodified” describes the visitor Switch. This project does not provide, ship,
or explain how to extract `prod.keys`. Users must supply a key file they are
entitled to use and are responsible for how it was obtained. In common setups
the file comes from a separately managed local key dump, which generally
involves a modified console or an already extracted game environment. The
visitor console itself does not need to be modified.

`python -m acnh_bridge.capture` reads the passphrase from Project Dodo's
`nx_play.log` first; the older Windows memory scan remains available as a
fallback. The bridge itself only reads the saved `.acnh_ldn_passphrase.hex`, and
setup reuses that file unless you pass `-RefreshPassphrase`. Neither the key file
nor the passphrase is a Project Dodo save file, and neither is included in this
repository.

While the gate is open the LDN network accepts any joiner (`ACCEPT_ALL`), and the
C3 driver is configured to accept frames already decrypted by its hardware. A
nearby Switch that knows the same session passphrase can therefore appear as a
station; once the gate closes, new joiners are refused. Run the bridge in a
trusted home network environment and stop it when the visit ends.

The `prod.keys` file, captured passphrase, Project Dodo game data, raw radio
traces, and logs containing player names or MAC addresses are local material.
They must not be included in a release, issue report, or public log attachment.

## Tested environment

- Computer: ASUS TUF Gaming A15 `FA506IV`
- CPU: AMD Ryzen 7 4800H
- GPU: NVIDIA GeForce RTX 2060
- OS: Windows
- Python: 3.12
- Recompiled game: *Animal Crossing: New Horizons* `3.0.3` in Project Dodo
- Radio board: ESP32-C3
- Console: one unmodified first-generation Nintendo Switch (NS1)

With the PC connected to a phone hotspot, a single Switch visited the island via
Local Play and continued exchanging game data in both directions. A second visitor
was never tested.

Dependency installation with `uv` and with `venv` + `pip` was verified in clean
test copies. The island visit was tested in an already configured environment.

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
