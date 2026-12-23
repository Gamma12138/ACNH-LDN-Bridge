# Windows setup

Double-click `scripts\setup.cmd` or run `scripts\setup.ps1` from PowerShell. The setup checks out the
pinned upstream repositories, applies the pokeldn patch, and creates the
bridge's Python environment in `.venv`. The script uses `uv` when it is on
PATH: `pyproject.toml` declares the dependencies and `uv.lock` pins the resolved
set, so setup runs `uv sync`. Without `uv` it falls back to Python's built-in
`venv` and `pip` with `requirements.txt`. Both modes reuse an existing `.venv`
and install the astral-sh toolchain (`ruff`, `ty`) alongside the bridge.
`-Python` selects the interpreter for the `venv` fallback.

Install `uv` first when you want that path:

```powershell
winget install --id=astral-sh.uv -e
```

```powershell
.\scripts\setup.ps1
```

Sync the environment by hand when you only need the dependencies.

```powershell
uv sync
```

Without uv:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pip install --no-deps -e .
```

`--no-deps` keeps pip from resolving `ldn` from PyPI; the vendored copy comes from
`requirements.txt`. The last command installs this checkout so `python -m acnh_bridge`
and the `acnh-ldn-*` console scripts work from any directory, as they do under uv.

Both requirement files are generated from `uv.lock`, not edited by hand. After a
dependency change:

```powershell
uv export --no-dev --no-hashes --no-emit-project -o requirements.txt
uv export --only-dev --no-hashes --no-emit-project -o requirements-dev.txt
```

## Checking changes

The project uses the astral-sh toolchain: `uv` for the environment, `ruff` for
linting and formatting, `ty` for type checking.

```powershell
uv run ruff check .
uv run ruff format --check .
uv run ty check
uv run python -m unittest discover -s tests -v
```

Setup checks the ESP32-C3 radio and its pokeldn firmware, then searches for
the open Project Dodo island. When both checks pass, setup starts the bridge
in the same window. It detects the working serial port and prompts for any
missing launch values. Stop the bridge with Ctrl+C in its window, by running
`.\scripts\stop.ps1`, or by double-clicking `scripts\stop.cmd`. Setup and bridge output is
saved to `logs/setup-*.log`. The stop scripts write to `logs/stop-*.log`.
Setup also refuses to continue if either Git submodule no longer matches the
tested revision.

Use `-CheckOnly` to install dependencies and check the radio and airport.
Setup checks the local Project Dodo endpoint automatically. It tries the
existing `169.254.49.1` loopback alias when available, then `127.0.0.1`.
Use `-GameIp` to specify the endpoint.

```powershell
.\scripts\setup.ps1 -CheckOnly -Port COM7 -GameIp 169.254.49.1
```

Setup selects the PC's current LAN IPv4 address for Project Dodo control
and Pia. It reuses `169.254.49.2` as the Switch loopback alias. If that alias
is missing, run setup once as administrator to create it automatically.
The setup log lists the selected addresses. Use `-SwitchIp`, `-GamePrivateIp`,
and `-ControlIp` to override the defaults.

The loopback alias can also be checked or managed separately.

```powershell
.\scripts\network.cmd Status
.\scripts\network.cmd Add
.\scripts\network.cmd Remove
```

`Add` and `Remove` require an administrator terminal. Remove the bridge first
so no bridge socket is still bound to the alias.

Setup uses a `prod.keys` file in the project root when available, otherwise it
asks for the path. It also uses the existing local passphrase file or tries
to capture the current session passphrase. Add `-RefreshPassphrase` to read the
passphrase again from the current local-play session; a failed refresh keeps the
existing file. To run without prompts, pass the path with `-Keys`.

```powershell
.\scripts\setup.ps1 -Keys "C:\path\to\prod.keys"
```

The following example supplies the network values explicitly, using the PC's
current LAN address for control and Pia.

```powershell
$lan = Find-NetRoute -RemoteIPAddress 1.1.1.1 |
    Where-Object IPAddress | Select-Object -First 1 -ExpandProperty IPAddress
.\scripts\setup.ps1 -Port COM7 -Keys "C:\path\to\prod.keys" `
    -GameIp 169.254.49.1 -SwitchIp 169.254.49.2 `
    -GamePrivateIp $lan -ControlIp $lan
```

`-ControlIp` must be an address assigned to this PC. Most users should let setup
select the current address automatically.

Use a separate Project Dodo installation running Animal Crossing: New Horizons
`3.0.3`. Keep game data, build output, saves, and console keys local.
See [README.md](README.md#console-keys-and-session-secrets) for the
`prod.keys` boundary and the network trust model.

For a direct bridge launch, open the airport to visitors using local play in Project Dodo. With
the ESP32-C3 connected over USB and running pokeldn's LDN wireless base firmware,
capture the LDN passphrase from the local game session.

```powershell
uv run python -m acnh_bridge.capture --log "C:\path\to\nx_play.log"
```

Without `--log`, the capture tool checks `NX_LOG`, the current directory,
common launcher paths, and paths near `acnh.exe`. On Windows it falls back to
scanning the running process only when no log contains a complete
`SecurityConfig`.

Run the bridge with the serial port, path to `prod.keys`, and the verified
loopback profile. The profile uses `169.254.49.2` for the Switch node and detects
the PC's current LAN IPv4 address for Project Dodo control and Pia traffic.

The board's serial port is exclusive. Close the pokeldn board client or any serial
monitor before starting the bridge, and stop the bridge if one of them needs the
port back; otherwise the second program fails with a busy-port error (on Windows
usually `PermissionError(13)`). While the bridge runs, it holds the port and logs
the radio traffic there.

```powershell
uv run python -m acnh_bridge --port "COM7" --keys "C:\path\to\prod.keys" `
    --profile loopback
```

By default the bridge drives an optional ESP32 OLED over pokeldn's `DISPLAY`
protocol while hosting, showing an Animal Crossing leaf icon, channel or ASCII
host name, visitor count, and airport gate state (boards without a screen
ignore these commands). Pass `--no-screen` (or `-NoScreen` to
`scripts\setup.ps1`) to keep pokeldn's default screen UI.

Once the bridge reports that the C3 access point is up, use local play at the
airport on the Switch. Use version 3.0.3 of the game on both sides.

While the gate is open the C3 and LDN stack accept every joiner (`ACCEPT_ALL`),
and hardware-decrypted CCMP frames are accepted. Any nearby Switch that knows the
same session passphrase can appear as a station; a closed gate refuses new ones.
Use a trusted network and stop the bridge after the visit.
