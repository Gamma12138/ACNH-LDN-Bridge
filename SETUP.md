# Windows setup

Double-click `setup.cmd` or run `setup.ps1` from PowerShell. The setup checks out the
pinned upstream repositories, applies the pokeldn patch, and creates the
bridge's Python environment in `.venv`. The script uses `uv` to create the
environment and install dependencies when `uv` is on PATH. Otherwise it uses
Python's built-in `venv` and `pip`. Both modes reuse an existing `.venv`.

```powershell
.\setup.ps1
```

After installation, setup checks for a reply from pokeldn's LDN radio firmware
on an ESP32-C3. It also checks that Project Dodo (`acnh.exe`) is running and
that its Animal Crossing island responds to a local-play search. Setup shows
any missing prerequisites so you can address them before starting the bridge.

By default setup checks USB serial ports and searches for the island at
`127.0.0.1`. You can also specify the serial port and Project Dodo address.

```powershell
.\setup.ps1 -Port COM7 -GameIp 169.254.49.1
```

If you need to build Project Dodo, use its Windows build instructions and supply
your own prepared Animal Crossing: New Horizons 3.0.3 game folder. Keep game
data, build output, saves, and console keys local.

For testing, open the airport to visitors using local play in Project Dodo. With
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
