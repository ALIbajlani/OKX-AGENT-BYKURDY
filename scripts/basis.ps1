# Imports the OKX candle files in user_data\data\okx_raw, then says which hours of each coin have its swap's price too.
# Changes no setting and needs no network.
$root = Split-Path $PSScriptRoot
Push-Location $root
try {
    & "$root\.venv\Scripts\python.exe" -m okx_agent.import_okx
    if ($LASTEXITCODE) { exit 1 }
    & "$root\.venv\Scripts\python.exe" -m okx_agent.basis
    exit $LASTEXITCODE
} finally { Pop-Location }
