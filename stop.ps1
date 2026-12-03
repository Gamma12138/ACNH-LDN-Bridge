$ErrorActionPreference = 'Stop'
$ProjectRoot = $PSScriptRoot
$BridgePath = Join-Path $ProjectRoot 'c3_bridge.py'
$BridgePython = Join-Path $ProjectRoot '.venv/Scripts/python.exe'
$Logs = Join-Path $ProjectRoot 'logs'
$PythonCommand = '^(?:"[^"]+"|\S+)\s+(?:-u\s+)?'
$QuotedBridgePath = [regex]::Escape($BridgePath)
$AbsoluteCommand = $PythonCommand + '(?:"' + $QuotedBridgePath + '"|' + $QuotedBridgePath + ')(?:\s|$)'
$RelativeCommand = $PythonCommand + '(?:"(?:\.[\\/])?c3_bridge\.py"|(?:\.[\\/])?c3_bridge\.py)(?:\s|$)'
$PythonFilter = "Name = 'python.exe' OR Name = 'pythonw.exe'"

function Get-BridgeProcesses {
    $PythonProcesses = @(Get-CimInstance Win32_Process -Filter $PythonFilter)
    $Direct = @($PythonProcesses | Where-Object {
        $_.CommandLine -match $AbsoluteCommand -or
        ($_.ExecutablePath -eq $BridgePython -and $_.CommandLine -match $RelativeCommand)
    })
    $DirectIds = @($Direct.ProcessId)
    $Direct
    # The Windows virtual environment launcher may run the script in a child Python.
    $PythonProcesses | Where-Object {
        $_.ProcessId -notin $DirectIds -and $_.ParentProcessId -in $DirectIds -and
        $_.CommandLine -match $RelativeCommand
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
