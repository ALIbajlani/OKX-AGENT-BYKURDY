# Backs the journal up, writes the small digest that Git carries in its place, and takes the journal out of Git's index.
# It deletes nothing: the journal stays on this disk, and nothing is committed or pushed.
$root = Split-Path $PSScriptRoot
Push-Location $root
try {
    & "$root\.venv\Scripts\python.exe" -m okx_agent.digest out
    exit $LASTEXITCODE
} finally { Pop-Location }
