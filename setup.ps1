param(
    [string] $Python = 'python',
    [ValidatePattern('^COM[0-9]+$')]
    [string] $Port,
    [string] $GameIp = '127.0.0.1'
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$ProjectRoot = $PSScriptRoot
$RadioRepo = Join-Path $ProjectRoot 'pokeldn'
$RadioPatch = Join-Path $ProjectRoot 'patches/pokeldn-acnh.patch'
$VenvPath = Join-Path $ProjectRoot '.venv'
$BridgePython = Join-Path $VenvPath 'Scripts/python.exe'
$Uv = Get-Command uv -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1

git -C $ProjectRoot submodule update --init --recursive
if ($LASTEXITCODE) { throw 'Could not initialize the Git submodules.' }

git -C $RadioRepo apply --reverse --check --quiet $RadioPatch 2>$null
if ($LASTEXITCODE) {
    git -C $RadioRepo apply $RadioPatch
    if ($LASTEXITCODE) { throw 'Could not apply the pokeldn bridge patch.' }
}

if ($Uv) {
    Write-Output 'Setting up the bridge with uv.'
} else {
    Write-Output 'uv is unavailable. Setting up the bridge with Python venv and pip.'
}

if (-not (Test-Path -LiteralPath $BridgePython)) {
    if ($Uv) {
        & $Uv.Source venv --python $Python $VenvPath
    } else {
        & $Python -m venv $VenvPath
    }
    if ($LASTEXITCODE) { throw 'Could not create the Python virtual environment.' }
}

Push-Location -LiteralPath $RadioRepo
try {
    if ($Uv) {
        & $Uv.Source pip install --python $BridgePython -r requirements.txt
    } else {
        & $BridgePython -m pip --version 2>$null | Out-Null
        if ($LASTEXITCODE) {
            & $BridgePython -m ensurepip --upgrade
            if ($LASTEXITCODE) { throw 'Could not bootstrap pip in the virtual environment.' }
        }
        & $BridgePython -m pip install -r requirements.txt
    }
    if ($LASTEXITCODE) { throw 'Could not install the Python dependencies.' }
} finally {
    Pop-Location
}

Write-Output "Bridge environment ready at $BridgePython"

Write-Output ''
Write-Output 'ESP32-C3 and pokeldn firmware'
$RadioCheckArgs = @((Join-Path $ProjectRoot 'check_esp32.py'))
if ($Port) { $RadioCheckArgs += @('--port', $Port) }
& $BridgePython @RadioCheckArgs
$RadioReady = $LASTEXITCODE -eq 0

Write-Output ''
Write-Output 'Project Dodo and airport local play'
$DodoProcess = Get-Process -Name acnh -ErrorAction SilentlyContinue
$AirportReady = $false
if ($DodoProcess) {
    Write-Output 'Project Dodo process detected (acnh.exe).'
    & $BridgePython (Join-Path $ProjectRoot 'check_pc_island.py') --host $GameIp --mitm-only
    $AirportReady = $LASTEXITCODE -eq 0
    if ($AirportReady) {
        Write-Output 'The airport is open for local play.'
    } else {
        Write-Warning 'An open airport could not be confirmed. In Project Dodo, invite visitors via Local Play and open the airport gate.'
    }
} else {
    Write-Warning 'Start Project Dodo (acnh.exe), then open the airport gate for Local Play.'
}

Write-Output ''
if ($RadioReady -and $AirportReady) {
    Write-Output 'Radio and airport checks passed.'
} else {
    Write-Output 'Dependencies are installed. Check the messages above before starting the bridge.'
}
exit 0
