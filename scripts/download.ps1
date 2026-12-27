# Downloads OKX's public candles through Freqtrade. Needs a network that can reach OKX, but no keys.
param([int]$Days = 180)
$root = Split-Path $PSScriptRoot
$python = "$root\.venv\Scripts\python.exe"
Push-Location $root
try {
    & $python -m okx_agent.safety
    if ($LASTEXITCODE) { exit 1 }
    try { Invoke-RestMethod 'https://www.okx.com/api/v5/public/time' -TimeoutSec 15 | Out-Null }
    catch { Write-Host "STOPPED: OKX is not reachable from this network: $($_.Exception.Message)"; exit 2 }
    & $python -m freqtrade download-data --config user_data\config.json --userdir user_data --timeframes 1h --days $Days
    exit $LASTEXITCODE
} finally { Pop-Location }
