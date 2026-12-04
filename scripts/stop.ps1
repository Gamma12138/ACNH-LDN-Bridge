$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$Logs = Join-Path $ProjectRoot 'logs'
# The supported launches are `python -m acnh_bridge` and `acnh-ldn-bridge.exe`.
$BridgePattern = '(?:-m\s+acnh_bridge(?:\s|$)|acnh-ldn-bridge\.exe)'
# Only processes that name this checkout count, so a second clone is left alone.
$RootPattern = [regex]::Escape($ProjectRoot + [IO.Path]::DirectorySeparatorChar)
$ProcessFilter = "Name = 'python.exe' OR Name = 'pythonw.exe' OR Name = 'acnh-ldn-bridge.exe'"

function Get-BridgeProcesses {
    $Candidates = @(Get-CimInstance Win32_Process -Filter $ProcessFilter)
    $Direct = @($Candidates | Where-Object {
        $_.CommandLine -match $BridgePattern -and $_.CommandLine -match $RootPattern
    })
    $DirectIds = @($Direct.ProcessId)
    $Direct
    # Both launchers hand the same arguments to a child interpreter: the venv shim
    # re-runs the base interpreter, and the console script re-runs python.
    $Candidates | Where-Object {
        $_.ProcessId -notin $DirectIds -and $_.ParentProcessId -in $DirectIds -and
        $_.CommandLine -match $BridgePattern
    }
}

function Get-LiveTargets {
    param([array] $Targets)

    foreach ($process in Get-BridgeProcesses) {
        if ($Targets | Where-Object {
            $_.ProcessId -eq $process.ProcessId -and $_.CreationDate -eq $process.CreationDate
        }) {
            $process
        }
    }
}

New-Item -ItemType Directory -Force -Path $Logs | Out-Null
$LogPath = Join-Path $Logs ('stop-{0}-{1}.log' -f (Get-Date -Format 'yyyyMMdd-HHmmss'), $PID)
Start-Transcript -Path $LogPath | Out-Null
$Requests = @()
$ExitCode = 0

try {
    $Targets = @(Get-BridgeProcesses)
    if ($Targets.Count -eq 0) {
        Write-Host 'No bridge is running from this project directory.'
        return
    }

    $ParentIds = @($Targets.ParentProcessId)
    foreach ($target in $Targets | Where-Object ProcessId -notin $ParentIds) {
        $request = Join-Path $Logs ('.bridge-stop-{0}.request' -f $target.ProcessId)
        New-Item -ItemType File -Path $request -Force | Out-Null
        $Requests += $request
        Write-Host "Stop requested for bridge PID $($target.ProcessId)."
    }

    $Deadline = (Get-Date).AddSeconds(4)
    do {
        $Remaining = @(Get-LiveTargets $Targets)
        if ($Remaining.Count -eq 0) { break }
        Start-Sleep -Milliseconds 250
    } while ((Get-Date) -lt $Deadline)

    if ($Remaining.Count -gt 0) {
        # Support instances launched before the cooperative stop request was added.
        $TargetIds = @($Targets.ProcessId)
        $ChildFirst = @{ Expression = { $_.ParentProcessId -in $TargetIds }; Descending = $true }
        foreach ($target in $Remaining | Sort-Object -Property $ChildFirst) {
            if (Get-LiveTargets @($target)) {
                Write-Warning "Bridge PID $($target.ProcessId) did not exit after the stop request. Terminating it."
                Stop-Process -Id $target.ProcessId -ErrorAction Stop
            }
        }
        if (@(Get-LiveTargets $Targets).Count -gt 0) { throw 'A bridge process is still running.' }
    }

    Write-Host 'Bridge stopped.'
} catch {
    Write-Host "ERROR: $($_.Exception.Message)"
    $ExitCode = 1
} finally {
    foreach ($request in $Requests) {
        Remove-Item -LiteralPath $request -ErrorAction SilentlyContinue
    }
    Write-Host "Log saved to: $LogPath"
    Stop-Transcript | Out-Null
}
exit $ExitCode
