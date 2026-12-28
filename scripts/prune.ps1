# Clears the decisions of older plain backtests and dashboard trials out of the journal, which grows with every run.
# The runs of experiments and of paper trading always stay, and so does the newest run of each strategy.
# Without options it only says what would go.   prune.ps1 --yes   deletes.   prune.ps1 --keep 3 --yes   keeps three of each.
$root = Split-Path $PSScriptRoot
Push-Location $root
try {
    & "$root\.venv\Scripts\python.exe" -m okx_agent.journal prune @args
    exit $LASTEXITCODE
} finally { Pop-Location }
