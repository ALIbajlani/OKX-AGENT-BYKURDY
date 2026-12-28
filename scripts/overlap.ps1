# How much the analysts propose the same purchases: two opinions, or one heard twice. Example:
#   powershell -ExecutionPolicy Bypass -File scripts\overlap.ps1 --strategies AgentSlowTrend TimeframeConsensus
$root = Split-Path $PSScriptRoot
$python = "$root\.venv\Scripts\python.exe"
Push-Location $root
try {
    & $python -m okx_agent.overlap @args
    exit $LASTEXITCODE
} finally { Pop-Location }
