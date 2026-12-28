# Brings the market data up to date: fetches what is missing from OKX's public files, imports it, lists holes and old measurements.
# No keys. A raw file that is there is never replaced. Funding rates are not fetched. Example:  update.ps1
$root = Split-Path $PSScriptRoot
Push-Location $root
try {
    & "$root\.venv\Scripts\python.exe" -m okx_agent.refresh @args
    exit $LASTEXITCODE
} finally { Pop-Location }
