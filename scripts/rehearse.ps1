# Rehearses the first live run of a strategy hour by hour, with the troubles of live trading when --drill is given.
# It uses the stored candles only: no network, and nothing is written into the real journal, kill switch or trades. Example:
#   powershell -ExecutionPolicy Bypass -File scripts\rehearse.ps1 --strategy AgentSlowTrend --hours 240 --drill
$root = Split-Path $PSScriptRoot
$python = "$root\.venv\Scripts\python.exe"
Push-Location $root
try {
    & $python -m okx_agent.rehearse @args
    exit $LASTEXITCODE
} finally { Pop-Location }
