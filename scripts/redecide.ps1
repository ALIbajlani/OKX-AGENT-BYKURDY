# Decides the recorded decisions of a run again from the facts written beside them. Examples:
#   powershell -ExecutionPolicy Bypass -File scripts\redecide.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\redecide.ps1 --decision d-0123456789abcdef0123
$root = Split-Path $PSScriptRoot
$python = "$root\.venv\Scripts\python.exe"
Push-Location $root
try {
    & $python -m okx_agent.redecide @args
    exit $LASTEXITCODE
} finally { Pop-Location }
