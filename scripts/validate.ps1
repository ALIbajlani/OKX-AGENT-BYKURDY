# Checks the safety rules, Freqtrade's own config validation and the tests. No network needed.
$root = Split-Path $PSScriptRoot
$python = "$root\.venv\Scripts\python.exe"
Push-Location $root
try {
    & $python -m okx_agent.safety
    if ($LASTEXITCODE) { exit 1 }
    & $python -m freqtrade show-config --config user_data\config.json --userdir user_data | Out-Null
    if ($LASTEXITCODE) { Write-Host 'FAILED: Freqtrade rejected the configuration'; exit 1 }
    Write-Host 'OK: Freqtrade accepted the configuration'
    & $python -m pytest -q
    exit $LASTEXITCODE
} finally { Pop-Location }
