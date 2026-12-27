# Studies a strategy on the prices it may learn from. The later period kept aside is opened only with --judge.
# Examples:  evaluate.ps1 --change "why this run"    evaluate.ps1 --strategy EmaCrossDemo    evaluate.ps1 --judge 7    evaluate.ps1 --list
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
