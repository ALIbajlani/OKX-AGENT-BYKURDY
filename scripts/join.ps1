# Asks whether a new pair may join without moving the line between the studied and the kept-aside period.
# Example:  join.ps1 SHIB/USDT      Changes nothing. Run it before a pair is added to the limits and the configuration.
$root = Split-Path $PSScriptRoot
Push-Location $root
try {
    & "$root\.venv\Scripts\python.exe" -m okx_agent.import_okx
    if ($LASTEXITCODE) { exit 1 }
    & "$root\.venv\Scripts\python.exe" -m okx_agent.join @args
    exit $LASTEXITCODE
} finally { Pop-Location }
