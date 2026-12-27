# Starts paper trading in this window. Press Ctrl+C to stop it cleanly.
param([Parameter(Mandatory)][string]$Strategy)
$root = Split-Path $PSScriptRoot
$python = "$root\.venv\Scripts\python.exe"
Push-Location $root
try {
    $configs = @('user_data\config.json')
    if (Test-Path user_data\ui.local.json) { $configs += 'user_data\ui.local.json' }
    $options = $configs | ForEach-Object { '--config', $_ }
    & $python -m okx_agent.safety $configs
    if ($LASTEXITCODE) { exit 1 }
    # Only a strategy whose every purchase goes through the risk gate may trade, even with pretend money.
    & $python -m okx_agent.gated $Strategy
    if ($LASTEXITCODE) { exit 1 }
    try { Invoke-RestMethod 'https://www.okx.com/api/v5/public/time' -TimeoutSec 15 | Out-Null }
    catch { Write-Host "STOPPED: OKX is not reachable from this network: $($_.Exception.Message)"; exit 2 }
    # --dry-run is a second lock: it overrides whatever the configuration says.
    & $python -m freqtrade trade --dry-run $options --userdir user_data `
        --db-url sqlite:///user_data/paper.sqlite --logfile user_data\logs\freqtrade.log --strategy $Strategy
    exit $LASTEXITCODE
} finally { Pop-Location }
