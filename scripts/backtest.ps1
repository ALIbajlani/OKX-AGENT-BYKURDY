# Imports the OKX files in user_data\data\okx_raw, then backtests on them. No network needed.
# Extra options go to Freqtrade, for example: --strategy EmaCrossDemo --timerange 20260101-20260601
$root = Split-Path $PSScriptRoot
$python = "$root\.venv\Scripts\python.exe"
Push-Location $root
try {
    & $python -m okx_agent.import_okx
    if ($LASTEXITCODE) { exit 1 }
    & $python -m okx_agent.backtest @args
    exit $LASTEXITCODE
} finally { Pop-Location }
