# ACNH LDN Bridge

## Project scope

ACNH LDN Bridge lets an unmodified Nintendo Switch visit an Animal Crossing: New Horizons island hosted in Project Dodo. The original use case is importing a community island save into Project Dodo, opening the PC island for local play, and bringing missing fruit or other items back to the player's Switch island. The README files link to the source save.

The supported session has Project Dodo as host and the Switch as visitor. Both games use version `3.0.3` in the verified configuration, which advertises local communication version `34`. The source save's version is recorded separately in the README files.

## Repository map

- [README.md](README.md) and [README.zh-CN.md](README.zh-CN.md) describe the purpose, dependencies, hardware, and verified setup.
- [SETUP.md](SETUP.md) documents Windows setup and the launch arguments. [scripts](scripts) holds the Windows entry points: [scripts/setup.cmd](scripts/setup.cmd) is the interactive wrapper for [scripts/setup.ps1](scripts/setup.ps1); [scripts/stop.ps1](scripts/stop.ps1) or [scripts/stop.cmd](scripts/stop.cmd) stops the bridge started from this checkout; [scripts/network.cmd](scripts/network.cmd) checks, adds, or removes the loopback alias. Check `logs/stop-*.log` and `logs/network-*.log` for results.
- [acnh_bridge](acnh_bridge) is the whole implementation; the repository root has no Python scripts:
  - [__main__.py](acnh_bridge/__main__.py), [cli.py](acnh_bridge/cli.py), and [config.py](acnh_bridge/config.py): `python -m acnh_bridge`, the command line, and the resolved `BridgeOptions`.
  - [bridge.py](acnh_bridge/bridge.py): radio session, LDN access point, and the relay tasks.
  - [pia.py](acnh_bridge/pia.py): Pia framing, address translation, and the layout diagnostics.
  - [capture.py](acnh_bridge/capture.py): `SecurityConfig` recovery from `nx_play.log` or the process heap.
  - [check_esp32.py](acnh_bridge/check_esp32.py) and [check_pc_island.py](acnh_bridge/check_pc_island.py): the radio and airport checks.
  - [networking.py](acnh_bridge/networking.py), [credentials.py](acnh_bridge/credentials.py), [constants.py](acnh_bridge/constants.py), [console.py](acnh_bridge/console.py), [paths.py](acnh_bridge/paths.py): the remaining pieces.
- [tests](tests) covers structured Pia address rewriting, encrypted tag regeneration, footer preservation, the layout diagnostics, passphrase log parsing, and profile defaults; run them with `uv run python -m unittest discover -s tests -v`.
- [pyproject.toml](pyproject.toml) declares the runtime dependencies and the `ruff`/`ty` configuration; [uv.lock](uv.lock) pins the resolved set. [requirements.txt](requirements.txt) and [requirements-dev.txt](requirements-dev.txt) are generated from that lock with `uv export` for installs without uv; regenerate them instead of editing by hand.
- [pokeldn](pokeldn) and [ldn-bridge](ldn-bridge) are pinned Git submodules. Setup applies [the pokeldn patch](patches/pokeldn-acnh.patch) to the pinned source. Keep project-specific changes to pokeldn reproducible through that patch.

Project Dodo is a separately installed application. For tasks that require inspecting its source, choose whichever access fits the task, such as the GitHub CLI (`gh`), an existing local checkout, or a temporary clone. Use the tested upstream commit `d614b8d9f9c6a7d6b1ad5a6b074f4a84f285d679` when reproducing behavior.
[Project Dodo source](https://github.com/Nycolazs/ProjectDodo)

## Entry points

| Command | Purpose |
| --- | --- |
| `python -m acnh_bridge` (or `acnh-ldn-bridge`) | Run the bridge. |
| `python -m acnh_bridge.capture` (or `acnh-ldn-capture`) | Recover the local-play passphrase. |
| `python -m acnh_bridge.check_esp32` (or `acnh-ldn-check-esp32`) | Check the radio firmware. |
| `python -m acnh_bridge.check_pc_island` (or `acnh-ldn-check-island`) | Check the airport. |

There are no Python scripts in the repository root. Under `uv`, prefix a command with `uv run`. Without uv, call `.\.venv\Scripts\python.exe -m <module>` from the repository root or use the generated scripts in `.venv\Scripts`.

## Running the bridge on Windows

Use PowerShell from this repository root. For a fresh checkout, run `.\scripts\setup.ps1` to initialize submodules and install dependencies. It prefers `uv` (`uv sync`, driven by `pyproject.toml` and `uv.lock`) and falls back to Python's `venv` and `pip` when `uv` is unavailable: `pip install -r requirements.txt` for the pinned runtime set and `pip install --no-deps -e .` so both paths provide the same `acnh-ldn-*` scripts. Both paths also install the astral-sh toolchain, `ruff` and `ty` (`uv sync` from the `dev` group, `pip install -r requirements-dev.txt` otherwise), so `uv run ruff check .` and `uv run ty check` work straight after setup. The setup checks the radio firmware, the Project Dodo process, and the open airport. It starts the bridge in the foreground once its checks pass and records the output in `logs/setup-*.log`. Use `-CheckOnly` for installation and readiness checks; it exits non-zero when a check fails. See `SETUP.md` for the launch arguments.

Run the same commands through uv when the environment is already synced.

```powershell
uv run python -m acnh_bridge.check_esp32
uv run python -m acnh_bridge.check_pc_island --mitm-only
```

`uv` is optional, but when it is missing and the task benefits from it, an agent may install it without a separate round trip:

```powershell
winget install --id=astral-sh.uv -e
```

The winget source carries `astral-sh.uv` (published by Astral Software); without winget, `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"` is the upstream installer. Neither is required: `scripts\setup.ps1` installs and runs the bridge with `venv` and `pip` alone.

Use the user's existing Project Dodo installation. For a live test, have Project Dodo load the intended save and open the airport to visitors via **Local Play**. Connect an ESP32-C3 over USB with pokeldn's LDN radio firmware already installed. If the bridge is already running, use its process status and recent logs to check the radio before trying to open the same serial port.

The island check defaults to `127.0.0.1`. Pass `--host` if the game is reachable at another local IPv4 address. Confirm that the passphrase belongs to the current Project Dodo session. `python -m acnh_bridge.capture` reads Project Dodo's `nx_play.log` first and uses its Windows memory scan only as a fallback. Setup reuses an existing `.acnh_ldn_passphrase.hex`; pass `-RefreshPassphrase` to capture it again after the local-play session changed.

Launch `python -m acnh_bridge` with the detected serial port and the user's local `prod.keys` path. Use [SETUP.md](SETUP.md) to construct the command from the current machine's values.

- `--profile loopback` is the verified default. It uses `127.0.0.1` for Project Dodo, `169.254.49.2` for the Switch node, and the detected PC LAN address for control and Pia.
- `--profile lan` needs an explicit `--switch-ip`: the detected PC LAN address is the one Project Dodo already uses, so the defaults are rejected. It remains an advanced, unverified configuration.
- `--game-ip`, `--control-ip`, `--game-private-ip`, and `--switch-ip` are advanced overrides for the profile defaults.
- `--mitm-port` defaults to `11452` for discovery and control. `--pia-port` defaults to UDP `12345` for game traffic.

Treat rebuilding Project Dodo, flashing firmware, and replacing saves as separate tasks. Bridge setup uses the installed game and the firmware already on the board.
The bridge verifies the pinned `pokeldn` and `ldn-bridge` submodule HEADs at startup and stops on a mismatch.

## Verifying and troubleshooting

1. **Island discovery.** `python -m acnh_bridge.check_pc_island --mitm-only` should report an Animal Crossing session. If it times out, confirm the PC airport is hosting Local Play and check the target address.
2. **Radio and relay startup.** Look for `C3 AP is up` and verify the bridge stays running with its Pia UDP socket bound. A busy COM port may belong to an existing bridge, a serial monitor, or the pokeldn board client, which reports the port as busy while the bridge runs; only one program can hold it. When Project Dodo stops hosting (the game exits, or its session changes), the bridge logs `Project Dodo closed the local-play session`, takes the access point down, and waits; it rebuilds the access point on its own when local play comes back, with a new native host address. A closed gate while a visitor is on the island keeps its session alive: the bridge logs `Project Dodo closed the airport gate; new visitors are refused` and mirrors it on the radio with `ldn.ACCEPT_NONE`, so the current visitor stays connected.
3. **Switch joins.** Search from the Switch airport via Local Play. A station connection followed by both `Switch UDP` and `PC UDP` confirms traffic in both directions. Ask the user to confirm their character actually lands on the PC island.
4. **Join stalls after the island is found.** First compare the game versions and the current aliases with the addresses being advertised. A mismatch between the Pia Station or Mesh records and the LDN node addresses can stall the join after wireless association. The bridge logs `Pia address still present after rewriting` when a translated address survives in a message layout it does not know, and warns once when a zlib-compressed Pia message carries an address it cannot translate; both indicate a protocol change rather than a network problem.

For changes that can be checked without the console, run the tests, the linter, the type checker, and the argument checks before calling them verified.

```powershell
uv run python -m unittest discover -s tests -v
uv run ruff check .
uv run ruff format --check .
uv run ty check
uv run python -m acnh_bridge --help
uv run python -m acnh_bridge.check_esp32 --help
git diff --check
```

## Local data

Treat `prod.keys`, `.acnh_ldn_passphrase.hex`, game files, saves, `nx_play.log`, and raw logs or radio captures as local data. Pass secrets by file path. Keep secret values and included local data out of Git, messages, and public attachments. When reporting a diagnostic, summarize the observed connection stage and quote only the relevant sanitized log lines.

The README's “unmodified” boundary applies to the visitor console. The repository does not provide console keys or extraction instructions. While the gate is open the bridge uses `ACCEPT_ALL`, so another nearby Switch with the same passphrase can join the LDN network; document trusted-network use. A closed gate switches the radio to `ACCEPT_NONE`.
