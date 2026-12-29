# What the adviser's objections were worth, beside the same rules without an adviser. It asks no model. Example:
#   powershell -ExecutionPolicy Bypass -File scripts\advised.ps1
$root = Split-Path $PSScriptRoot
$python = "$root\.venv\Scripts\python.exe"
Push-Location $root
try {
    & $python -m okx_agent.advised @args
    exit $LASTEXITCODE
} finally { Pop-Location }
