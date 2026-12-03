param(
    [string] $Python = 'python',
    [ValidatePattern('^COM[0-9]+$')]
    [string] $Port,
    [string] $GameIp = '127.0.0.1',
    [string] $Keys,
    [string] $SwitchIp,
    [string] $GamePrivateIp,
    [string] $ControlIp,
    [switch] $CheckOnly
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$ProjectRoot = $PSScriptRoot
$RadioRepo = Join-Path $ProjectRoot 'pokeldn'
$RadioPatch = Join-Path $ProjectRoot 'patches/pokeldn-acnh.patch'
$VenvPath = Join-Path $ProjectRoot '.venv'
$BridgePython = Join-Path $VenvPath 'Scripts/python.exe'
$Uv = Get-Command uv -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1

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

    if (-not (Test-Path -LiteralPath $BridgePython)) {
        if ($Uv) {
            $VenvResult = Invoke-LoggedCommand $Uv.Source @('venv', '--python', $Python, $VenvPath)
        } else {
            $VenvResult = Invoke-LoggedCommand $Python @('-m', 'venv', $VenvPath)
        }
        if ($VenvResult -ne 0) { throw 'Could not create the Python virtual environment.' }
    }

    Push-Location -LiteralPath $RadioRepo
    try {
        if ($Uv) {
            $InstallResult = Invoke-LoggedCommand $Uv.Source @('pip', 'install', '--python', $BridgePython, '-r', 'requirements.txt')
        } else {
            if ((Invoke-LoggedCommand $BridgePython @('-m', 'pip', '--version')) -ne 0) {
                if ((Invoke-LoggedCommand $BridgePython @('-m', 'ensurepip', '--upgrade')) -ne 0) {
                    throw 'Could not bootstrap pip in the virtual environment.'
                }
            }
            $InstallResult = Invoke-LoggedCommand $BridgePython @('-m', 'pip', 'install', '-r', 'requirements.txt')
        }
        if ($InstallResult -ne 0) { throw 'Could not install the Python dependencies.' }
    } finally {
        Pop-Location
    }
    Write-Host "Bridge environment ready at $BridgePython"

    Write-Host "`nESP32-C3 and pokeldn firmware"
    $RadioCheckArgs = @('-u', (Join-Path $ProjectRoot 'check_esp32.py'))
    if ($Port) { $RadioCheckArgs += @('--port', $Port) }
    $RadioOutput = [System.Collections.Generic.List[string]]::new()
    $RadioReady = (Invoke-LoggedCommand $BridgePython $RadioCheckArgs $RadioOutput) -eq 0

    Write-Host "`nProject Dodo and airport local play"
    $DodoProcess = Get-Process -Name acnh -ErrorAction SilentlyContinue
    $AirportReady = $false
    if ($DodoProcess) {
        Write-Host 'Project Dodo process detected (acnh.exe).'
        $AirportArgs = @('-u', (Join-Path $ProjectRoot 'check_pc_island.py'), '--host', $GameIp, '--mitm-only')
        $AirportReady = (Invoke-LoggedCommand $BridgePython $AirportArgs) -eq 0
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
    if ($CheckOnly) { return }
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
    if (-not $Keys -or -not (Test-Path -LiteralPath $Keys.Trim().Trim('"') -PathType Leaf)) {
        throw 'Provide an existing prod.keys file with -Keys or at the prompt.'
    }
    $Keys = (Resolve-Path -LiteralPath $Keys.Trim().Trim('"')).Path

    if (-not $SwitchIp) { $SwitchIp = Read-Host 'IPv4 alias assigned to the PC for the Switch node (--switch-ip)' }
    if (-not $SwitchIp -or -not (Get-NetIPAddress -AddressFamily IPv4 -IPAddress $SwitchIp -ErrorAction SilentlyContinue)) {
        throw 'The Switch alias must be an IPv4 address assigned to this PC. See SETUP.md.'
    }
    if (-not $GamePrivateIp) { $GamePrivateIp = Read-Host 'PC IPv4 address Project Dodo advertises in Pia (--game-private-ip)' }
    $ParsedGameIp = $null
    if (-not [System.Net.IPAddress]::TryParse($GamePrivateIp, [ref]$ParsedGameIp) -or
        $ParsedGameIp.AddressFamily -ne [System.Net.Sockets.AddressFamily]::InterNetwork) {
        throw 'Provide the IPv4 address Project Dodo advertises in Pia with -GamePrivateIp.'
    }
    if (-not $ControlIp) { $ControlIp = $GamePrivateIp }

    if (-not (Test-Path -LiteralPath (Join-Path $ProjectRoot '.acnh_ldn_passphrase.hex') -PathType Leaf)) {
        Write-Host 'Capturing the local Project Dodo session passphrase.'
        $CaptureArgs = @('-u', (Join-Path $ProjectRoot 'capture_projectdodo_secret.py'))
        if ((Invoke-LoggedCommand $BridgePython $CaptureArgs) -ne 0) {
            throw 'Could not capture the session passphrase. See the capture output above.'
        }
    }

    Write-Host "`nStarting the bridge on $Port. Press Ctrl+C to stop."
    $BridgeArgs = @(
        '-u', (Join-Path $ProjectRoot 'c3_bridge.py'), '--port', $Port, '--keys', $Keys,
        '--game-ip', $GameIp, '--control-ip', $ControlIp, '--game-private-ip', $GamePrivateIp,
        '--switch-ip', $SwitchIp
    )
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
