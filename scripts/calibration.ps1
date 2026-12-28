# Asks whether the confidence an analyst states says anything about how its trades ended. Example:
#   powershell -ExecutionPolicy Bypass -File scripts\calibration.ps1 --strategy AgentSlowTrend
$root = Split-Path $PSScriptRoot
$python = "$root\.venv\Scripts\python.exe"
Push-Location $root
try {
    & $python -m okx_agent.calibration @args
    exit $LASTEXITCODE
} finally { Pop-Location }
