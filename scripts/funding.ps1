# Boils down the OKX funding-rate files in user_data\data\okx_raw and says what they cover. No network needed.
$root = Split-Path $PSScriptRoot
Push-Location $root
try {
    & "$root\.venv\Scripts\python.exe" -m okx_agent.funding
    exit $LASTEXITCODE
} finally { Pop-Location }
