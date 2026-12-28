# Fetches OKX's public monthly candle files into user_data\data\okx_raw. No keys. A file that is there is never replaced.
# Example:  fetch.ps1 SOL-USDT XRP-USDT --from 2024-01 --to 2026-12      Imports nothing: run join.ps1 or evaluate.ps1 after it.
$root = Split-Path $PSScriptRoot
Push-Location $root
try {
    & "$root\.venv\Scripts\python.exe" -m okx_agent.fetch_okx @args
    exit $LASTEXITCODE
} finally { Pop-Location }
