# The kill switch. Without options it switches every new purchase off. -Off switches buying back on.
# Open trades can still be closed. To end the program itself, use stop.ps1.
param([switch]$Off, [string]$Reason = 'switched off by hand')
$root = Split-Path $PSScriptRoot
$python = "$root\.venv\Scripts\python.exe"
Push-Location $root
try {
    if ($Off) { & $python -m okx_agent.risk resume } else { & $python -m okx_agent.risk stop $Reason }
    exit $LASTEXITCODE
} finally { Pop-Location }
