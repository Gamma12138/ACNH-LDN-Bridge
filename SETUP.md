# Windows setup

Double-click `setup.cmd` or run `setup.ps1` from PowerShell. The setup checks out the
pinned upstream repositories, applies the pokeldn patch, and creates the
bridge's Python environment in `.venv`. The script uses `uv` to create the
environment and install dependencies when `uv` is on PATH. Otherwise it uses
Python's built-in `venv` and `pip`. Both modes reuse an existing `.venv`.

```powershell
.\setup.ps1
```

Setup checks the ESP32-C3 radio and its pokeldn firmware, then searches for
the open Project Dodo island. When both checks pass, setup starts the bridge
in the same window. It detects the working serial port and prompts for any
missing launch values. Stop the bridge with Ctrl+C in its window, by running
`.\stop.ps1`, or by double-clicking `stop.cmd`. Setup and bridge output is
saved to `logs/setup-*.log`. The stop scripts write to `logs/stop-*.log`.

Use `-CheckOnly` to install dependencies and check the radio and airport.
Setup searches at `127.0.0.1` by default. Use `-GameIp` if Project Dodo is
reachable through a different local IPv4 address.

```powershell
.\setup.ps1 -CheckOnly -Port COM7 -GameIp 169.254.49.1
```

To start without interactive prompts, pass your own serial port, keys path,
and IPv4 addresses. When available, setup uses a `prod.keys` in the project
root and the existing local passphrase file. Otherwise setup asks for the
keys path and attempts to capture the current session passphrase.

```powershell
.\setup.ps1 -Port COM7 -Keys "C:\path\to\prod.keys" `
    -GameIp 169.254.49.1 -SwitchIp 169.254.49.2 `
    -GamePrivateIp 192.0.2.10 -ControlIp 192.0.2.10
```

Use a separate Project Dodo installation running Animal Crossing: New Horizons
`3.0.3`. Keep game data, build output, saves, and console keys local.

For a direct bridge launch, open the airport to visitors using local play in Project Dodo. With
the ESP32-C3 connected over USB and running pokeldn's LDN wireless base firmware,
capture the LDN passphrase from the local game session.

```powershell
.\.venv\Scripts\python.exe .\capture_projectdodo_secret.py
```

Run the bridge with your own values for the serial port, path to `prod.keys`,
and the IPv4 addresses. The example uses two IPv4 aliases on the Windows
loopback interface. Assign the aliases to the PC before running the bridge.
Replace the example LAN address with the PC LAN IPv4 address that Project Dodo
advertises in Pia station records.

```powershell
.\.venv\Scripts\python.exe .\c3_bridge.py --port "COM7" --keys "C:\path\to\prod.keys" `
    --game-ip "169.254.49.1" --switch-ip "169.254.49.2" `
    --control-ip "192.0.2.10" --game-private-ip "192.0.2.10"
```

Once the bridge reports that the C3 access point is up, use local play at the
airport on the Switch. Use version 3.0.3 of the game on both sides.
