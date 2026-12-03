param(
    [string] $Python = 'python'
)

$ErrorActionPreference = 'Stop'
$ProjectRoot = $PSScriptRoot
$RadioRepo = Join-Path $ProjectRoot 'pokeldn'
$RadioPatch = Join-Path $ProjectRoot 'patches/pokeldn-acnh.patch'
$BridgePython = Join-Path $ProjectRoot '.venv/Scripts/python.exe'

git -C $ProjectRoot submodule update --init --recursive
if ($LASTEXITCODE) { throw 'Could not initialize the Git submodules.' }

git -C $RadioRepo apply --reverse --check --quiet $RadioPatch 2>$null
if ($LASTEXITCODE) {
    git -C $RadioRepo apply $RadioPatch
    if ($LASTEXITCODE) { throw 'Could not apply the pokeldn bridge patch.' }
}

if (-not (Test-Path -LiteralPath $BridgePython)) {
    & $Python -m venv (Join-Path $ProjectRoot '.venv')
    if ($LASTEXITCODE) { throw 'Could not create the Python virtual environment.' }
}

Push-Location -LiteralPath $RadioRepo
try {
    & $BridgePython -m pip install -r requirements.txt
    if ($LASTEXITCODE) { throw 'Could not install the Python dependencies.' }
} finally {
    Pop-Location
}

Write-Output "Bridge environment ready at $BridgePython"
