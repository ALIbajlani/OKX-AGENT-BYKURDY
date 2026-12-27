# Opens the project's dashboard at http://127.0.0.1:8090 on this computer only. Press Ctrl+C to stop it.
$root = Split-Path $PSScriptRoot
$python = "$root\.venv\Scripts\python.exe"
Push-Location $root
try {
    if (Get-NetTCPConnection -LocalPort 8090 -State Listen -ErrorAction SilentlyContinue) {
        Write-Host 'Already running, or another program uses port 8090: http://127.0.0.1:8090'
        exit 1
    }
    & $python -m okx_agent.dashboard @args
    exit $LASTEXITCODE
} finally { Pop-Location }
