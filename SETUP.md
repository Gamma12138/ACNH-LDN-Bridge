# Windows setup

Run the bootstrap from a PowerShell prompt in this repository. It checks out the
pinned upstream repositories, applies the pokeldn patch, and creates the
bridge's Python environment.

```powershell
.\setup.ps1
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
