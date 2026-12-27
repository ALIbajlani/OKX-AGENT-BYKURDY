# Tries a strategy on a period it may study and on a later one kept aside, and remembers the result.
# Examples:  evaluate.ps1 --change "why this run"      evaluate.ps1 --strategy EmaCrossDemo      evaluate.ps1 --list
$root = Split-Path $PSScriptRoot
$python = "$root\.venv\Scripts\python.exe"
Push-Location $root
try {
    if ($args -notcontains '--list') {
        & $python -m okx_agent.import_okx
        if ($LASTEXITCODE) { exit 1 }
    }
    & $python -m okx_agent.evaluate @args
    exit $LASTEXITCODE
} finally { Pop-Location }
