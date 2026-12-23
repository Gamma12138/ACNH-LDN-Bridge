param(
    [string] $Python = 'python',
    [ValidatePattern('^COM[0-9]+$')]
    [string] $Port,
    [string] $GameIp,
    [string] $Keys,
    [string] $SwitchIp,
    [string] $GamePrivateIp,
    [string] $ControlIp,
    [switch] $CheckOnly,
    [switch] $RefreshPassphrase,
    [switch] $NoScreen
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$RadioRepo = Join-Path $ProjectRoot 'pokeldn'
$RadioPatch = Join-Path $ProjectRoot 'patches/pokeldn-acnh.patch'
$VenvPath = Join-Path $ProjectRoot '.venv'
$BridgePython = Join-Path $VenvPath 'Scripts/python.exe'
$Uv = Get-Command uv -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1

# `python -m acnh_bridge` resolves from this directory, and the fallback needs the
# requirements file relative to it. Remember where the user was for relative paths.
$InvokeLocation = (Get-Location).Path
Set-Location -LiteralPath $ProjectRoot

function Invoke-LoggedCommand {
    param(
        [string] $Executable,
        [string[]] $Arguments,
        [System.Collections.Generic.List[string]] $OutputLines
    )
    Get-Command $Executable -ErrorAction Stop | Out-Null
    # Windows PowerShell wraps redirected native stderr in ErrorRecord objects.
    $ErrorActionPreference = 'Continue'
    & $Executable @Arguments 2>&1 | ForEach-Object {
        $line = [string] $_
        Write-Host $line
        if ($null -ne $OutputLines) { $OutputLines.Add($line) }
    }
    return $LASTEXITCODE
}

function Resolve-SwitchAlias {
    param([string] $RequestedAddress)

    if ($RequestedAddress) {
        if (-not (Get-NetIPAddress -AddressFamily IPv4 -IPAddress $RequestedAddress -AddressState Preferred -ErrorAction SilentlyContinue)) {
            throw 'The -SwitchIp address must be assigned to this PC.'
        }
        return $RequestedAddress
    }

    $Loopback = Get-NetIPAddress -AddressFamily IPv4 -IPAddress '127.0.0.1'
    $Address = '169.254.49.2'
    $Assigned = Get-NetIPAddress -AddressFamily IPv4 -IPAddress $Address -ErrorAction SilentlyContinue
    if ($Assigned) {
        if ($Assigned.InterfaceIndex -ne $Loopback.InterfaceIndex) {
            throw "$Address is assigned to another interface. Use -SwitchIp to select a different local alias."
        }
    } else {
        $Identity = [Security.Principal.WindowsIdentity]::GetCurrent()
        $Principal = [Security.Principal.WindowsPrincipal]::new($Identity)
        if (-not $Principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
            throw "The bridge needs a loopback alias. Run setup once as administrator to create $Address automatically."
        }

        Write-Host "Creating the IPv4 alias $Address on the Windows loopback interface."
        New-NetIPAddress -AddressFamily IPv4 -InterfaceIndex $Loopback.InterfaceIndex -IPAddress $Address -PrefixLength 24 -SkipAsSource $true | Out-Null
    }

    $Deadline = (Get-Date).AddSeconds(3)
    do {
        $Ready = Get-NetIPAddress -AddressFamily IPv4 -InterfaceIndex $Loopback.InterfaceIndex -IPAddress $Address -AddressState Preferred -ErrorAction SilentlyContinue
        if ($Ready) { return $Address }
        Start-Sleep -Milliseconds 200
    } while ((Get-Date) -lt $Deadline)
    throw "The loopback alias $Address is not ready."
}

function Get-DefaultPiaAddress {
    param([string] $Fallback)

    # Query Windows routing and source address selection without sending a packet.
    $Source = Find-NetRoute -RemoteIPAddress '1.1.1.1' -ErrorAction SilentlyContinue |
        Where-Object IPAddress | Select-Object -First 1 -ExpandProperty IPAddress
    if ($Source -match '^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.|100\.(6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7])\.)') {
        return $Source
    }
    return $Fallback
}

$LogDirectory = Join-Path $ProjectRoot 'logs'
New-Item -ItemType Directory -Force -Path $LogDirectory | Out-Null
$LogPath = Join-Path $LogDirectory ('setup-{0}-{1}.log' -f (Get-Date -Format 'yyyyMMdd-HHmmss'), $PID)
Start-Transcript -Path $LogPath | Out-Null
$SetupExitCode = 0

try {
    Write-Host "Log file: $LogPath"
    Write-Host 'Initializing Git submodules and checking the pokeldn patch.'
    if ((Invoke-LoggedCommand git @('-C', $ProjectRoot, 'submodule', 'update', '--init', '--recursive')) -ne 0) {
        throw 'Could not initialize the Git submodules.'
    }
    $PinnedSubmodules = @{
        'pokeldn' = '52e0de4d62795b8608d72de2c8dd91ffe5792e26'
        'ldn-bridge' = '5b2fc8123126906e03ea517e897b6e1a1048b75f'
    }
    foreach ($name in $PinnedSubmodules.Keys) {
        $submodulePath = Join-Path $ProjectRoot $name
        $head = (& git -C $submodulePath rev-parse HEAD).Trim()
        if ($LASTEXITCODE -ne 0) { throw "Could not read the $name submodule revision." }
        if ($head -ne $PinnedSubmodules[$name]) {
            throw "$name is at $head; this project expects $($PinnedSubmodules[$name])."
        }
        Write-Host "Pinned submodule check passed: $name at $head."
    }

    $PreviousErrorPreference = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    git -C $RadioRepo apply --reverse --check --quiet $RadioPatch 2>$null
    $PatchAlreadyApplied = $LASTEXITCODE -eq 0
    $ErrorActionPreference = $PreviousErrorPreference
    if (-not $PatchAlreadyApplied) {
        if ((Invoke-LoggedCommand git @('-C', $RadioRepo, 'apply', $RadioPatch)) -ne 0) {
            throw 'Could not apply the pokeldn bridge patch.'
        }
    }

    if ($Uv) {
        Write-Host 'Setting up the bridge with uv.'
    } else {
        Write-Host 'uv is unavailable. Setting up the bridge with Python venv and pip.'
    }

    Push-Location -LiteralPath $ProjectRoot
    try {
        if ($Uv) {
            # uv owns the environment: pyproject.toml declares the dependencies and
            # uv.lock pins the resolved set.
            $SyncArgs = @('sync')
            if ($Python -ne 'python') { $SyncArgs += @('--python', $Python) }
            $InstallResult = Invoke-LoggedCommand $Uv.Source $SyncArgs
            if ($InstallResult -ne 0) { throw 'Could not sync the uv environment.' }
            if (-not (Test-Path -LiteralPath $BridgePython)) {
                throw 'uv reported success but the environment is missing. Run uv sync again.'
            }
        } else {
            if (-not (Test-Path -LiteralPath $BridgePython)) {
                if ((Invoke-LoggedCommand $Python @('-m', 'venv', $VenvPath)) -ne 0) {
                    throw 'Could not create the Python virtual environment.'
                }
            }
            if ((Invoke-LoggedCommand $BridgePython @('-m', 'pip', '--version')) -ne 0) {
                if ((Invoke-LoggedCommand $BridgePython @('-m', 'ensurepip', '--upgrade')) -ne 0) {
                    throw 'Could not bootstrap pip in the virtual environment.'
                }
            }
            $InstallResult = Invoke-LoggedCommand $BridgePython @('-m', 'pip', 'install', '-r', 'requirements.txt')
            if ($InstallResult -ne 0) { throw 'Could not install the Python dependencies.' }
            # ruff and ty are the linter and type checker the project documents.
            $InstallResult = Invoke-LoggedCommand $BridgePython @('-m', 'pip', 'install', '-r', 'requirements-dev.txt')
            if ($InstallResult -ne 0) { throw 'Could not install the development tools (ruff, ty).' }
            # Install this checkout so `python -m acnh_bridge` and the console scripts work
            # from any directory, exactly as they do under uv.
            $InstallResult = Invoke-LoggedCommand $BridgePython @('-m', 'pip', 'install', '--no-deps', '-e', '.')
            if ($InstallResult -ne 0) { throw 'Could not install the bridge package.' }
        }
    } finally {
        Pop-Location
    }
    Write-Host "Bridge environment ready at $BridgePython"

    Write-Host "`nESP32-C3 and pokeldn firmware"
    $RadioCheckArgs = @('-u', '-m', 'acnh_bridge.check_esp32')
    if ($Port) { $RadioCheckArgs += @('--port', $Port) }
    $RadioOutput = [System.Collections.Generic.List[string]]::new()
    $RadioReady = (Invoke-LoggedCommand $BridgePython $RadioCheckArgs $RadioOutput) -eq 0

    Write-Host "`nProject Dodo and airport local play"
    $DodoProcess = Get-Process -Name acnh -ErrorAction SilentlyContinue
    $AirportReady = $false
    if ($DodoProcess) {
        Write-Host 'Project Dodo process detected (acnh.exe).'
        $GameTargets = if ($GameIp) {
            @($GameIp)
        } else {
            $Loopback = Get-NetIPAddress -AddressFamily IPv4 -IPAddress '127.0.0.1'
            if (Get-NetIPAddress -AddressFamily IPv4 -InterfaceIndex $Loopback.InterfaceIndex -IPAddress '169.254.49.1' -AddressState Preferred -ErrorAction SilentlyContinue) {
                '169.254.49.1'
            }
            '127.0.0.1'
        }
        foreach ($TargetIp in $GameTargets) {
            $AirportArgs = @('-u', '-m', 'acnh_bridge.check_pc_island', '--host', $TargetIp, '--mitm-only')
            if ((Invoke-LoggedCommand $BridgePython $AirportArgs) -eq 0) {
                $GameIp = $TargetIp
                $AirportReady = $true
                break
            }
        }
        if ($AirportReady) {
            Write-Host 'The airport is open for local play.'
        } else {
            Write-Warning 'An open airport could not be confirmed. Invite visitors via Local Play and open the airport gate in Project Dodo.'
        }
    } else {
        Write-Warning 'Start Project Dodo (acnh.exe), then open the airport gate for Local Play.'
    }

    if ($RadioReady -and $AirportReady) {
        Write-Host "Radio and airport checks passed."
    } else {
        Write-Warning 'Check the radio and airport messages above before starting the bridge.'
    }
    if ($CheckOnly) {
        # `exit` still runs the finally block; a bare `return` would skip the exit at the end
        # and always report success.
        if ($RadioReady -and $AirportReady) { exit 0 }
        exit 1
    }
    if (-not ($RadioReady -and $AirportReady)) { throw 'The bridge could not start because a readiness check failed.' }

    if (-not $Port) {
        foreach ($line in $RadioOutput) {
            if ($line -match '^Radio ready on (COM[0-9]+)\.$') {
                $Port = $Matches[1]
                break
            }
        }
    }
    if (-not $Port) { throw 'Could not identify the radio port. Run setup again with -Port.' }
    if (-not $Keys) {
        $LocalKeys = Join-Path $ProjectRoot 'prod.keys'
        $Keys = if (Test-Path -LiteralPath $LocalKeys -PathType Leaf) {
            $LocalKeys
        } else {
            Read-Host 'Path to your local prod.keys file'
        }
    }
    # The script changes into the project root, so resolve a relative -Keys against
    # the directory the user ran it from.
    $KeysPath = $Keys.Trim().Trim('"')
    if ($KeysPath -and -not [System.IO.Path]::IsPathRooted($KeysPath)) {
        $KeysPath = Join-Path $InvokeLocation $KeysPath
    }
    if (-not $KeysPath -or -not (Test-Path -LiteralPath $KeysPath -PathType Leaf)) {
        throw 'Provide an existing prod.keys file with -Keys or at the prompt.'
    }
    $Keys = (Resolve-Path -LiteralPath $KeysPath).Path

    $SwitchIp = Resolve-SwitchAlias $SwitchIp
    if (-not $GamePrivateIp) {
        $GamePrivateIp = if ($ControlIp) { $ControlIp } else { Get-DefaultPiaAddress $GameIp }
    }
    $ParsedGameIp = $null
    if (-not [System.Net.IPAddress]::TryParse($GamePrivateIp, [ref]$ParsedGameIp) -or
        $ParsedGameIp.AddressFamily -ne [System.Net.Sockets.AddressFamily]::InterNetwork) {
        throw 'Provide the IPv4 address Project Dodo advertises in Pia with -GamePrivateIp.'
    }
    if (-not $ControlIp) { $ControlIp = $GamePrivateIp }
    if (-not (Get-NetIPAddress -AddressFamily IPv4 -IPAddress $ControlIp -AddressState Preferred -ErrorAction SilentlyContinue)) {
        throw 'The -ControlIp address must be assigned to this PC.'
    }
    if ($SwitchIp -in $GameIp, $ControlIp) { throw 'The Switch alias must be distinct from the game and control addresses.' }
    Write-Host "Network: Project Dodo=$GameIp, Switch alias=$SwitchIp, control=$ControlIp, Pia=$GamePrivateIp"

    $PassphrasePath = Join-Path $ProjectRoot '.acnh_ldn_passphrase.hex'
    $HasPassphrase = Test-Path -LiteralPath $PassphrasePath -PathType Leaf
    if (-not $HasPassphrase -or $RefreshPassphrase) {
        Write-Host 'Capturing the local Project Dodo session passphrase.'
        $CaptureArgs = @('-u', '-m', 'acnh_bridge.capture')
        # Capture into a side file first so a failed refresh cannot destroy a working passphrase.
        $CaptureTarget = if ($RefreshPassphrase) { "$PassphrasePath.new" } else { $PassphrasePath }
        if ($RefreshPassphrase) { $CaptureArgs += @('--output', $CaptureTarget) }
        if ((Invoke-LoggedCommand $BridgePython $CaptureArgs) -ne 0) {
            if (-not $HasPassphrase) {
                throw 'Could not capture the session passphrase. See the capture output above.'
            }
            Write-Warning 'Could not refresh the passphrase; the existing file is unchanged.'
        } elseif ($RefreshPassphrase) {
            Move-Item -LiteralPath $CaptureTarget -Destination $PassphrasePath -Force
            Write-Host 'Refreshed the local-play passphrase.'
        }
    }

    Write-Host "`nStarting the bridge on $Port. Press Ctrl+C to stop."
    $BridgeArgs = @(
        '-u', '-m', 'acnh_bridge', '--port', $Port, '--keys', $Keys,
        '--game-ip', $GameIp, '--control-ip', $ControlIp, '--game-private-ip', $GamePrivateIp,
        '--switch-ip', $SwitchIp
    )
    if ($NoScreen) { $BridgeArgs += '--no-screen' }
    $SetupExitCode = Invoke-LoggedCommand $BridgePython $BridgeArgs
    if ($SetupExitCode -ne 0) { Write-Host "Bridge exited with code $SetupExitCode." }
} catch {
    Write-Host "ERROR: $($_.Exception.Message)"
    $SetupExitCode = 1
} finally {
    Write-Host "Log saved to: $LogPath"
    Stop-Transcript | Out-Null
}
exit $SetupExitCode
