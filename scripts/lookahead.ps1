# Checks whether a strategy reads candles it could not have had yet. Example:
#   powershell -ExecutionPolicy Bypass -File scripts\lookahead.ps1 --strategy EmaCrossDemo
$root = Split-Path $PSScriptRoot
$python = "$root\.venv\Scripts\python.exe"
Push-Location $root
try {
    & $python -m okx_agent.import_okx
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    & $python -m okx_agent.lookahead @args
    exit $LASTEXITCODE
} finally { Pop-Location }
