# Prints the market picture OKX Intelligence computes from the OKX files on this computer. Examples:
#   powershell -ExecutionPolicy Bypass -File scripts\market.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\market.ps1 --at 2026-11-30T16:00
#   powershell -ExecutionPolicy Bypass -File scripts\market.ps1 --json
$root = Split-Path $PSScriptRoot
$python = "$root\.venv\Scripts\python.exe"
Push-Location $root
try {
    & $python -m okx_agent.import_okx | Out-Null
    if ($LASTEXITCODE -ne 0) { & $python -m okx_agent.import_okx; exit 1 }
    & $python -m okx_agent.flow | Out-Null
    & $python -m okx_agent.intelligence @args
    exit $LASTEXITCODE
} finally { Pop-Location }
