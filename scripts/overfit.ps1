# Asks how much of the best result is owed to having picked it from several strategies. Example:
#   powershell -ExecutionPolicy Bypass -File scripts\overfit.ps1
$root = Split-Path $PSScriptRoot
$python = "$root\.venv\Scripts\python.exe"
Push-Location $root
try {
    & $python -m okx_agent.overfit @args
    exit $LASTEXITCODE
} finally { Pop-Location }
