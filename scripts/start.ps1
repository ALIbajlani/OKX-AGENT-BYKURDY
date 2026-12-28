# Starts paper trading in this window. Press Ctrl+C to stop it cleanly.
# Every strategy has its own database (paper-<Strategy>.sqlite), log and run in the journal, so two never mix.
param([Parameter(Mandatory)][ValidatePattern('^[A-Za-z][A-Za-z0-9_]*$')][string]$Strategy)
$root = Split-Path $PSScriptRoot
$python = "$root\.venv\Scripts\python.exe"
Push-Location $root
try {
    $configs = @('user_data\config.json')
    if (Test-Path user_data\ui.local.json) {
        # Only the current Windows user may read the login, as in ui.ps1: a copied file loses that protection.
        $me = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
        icacls.exe user_data\ui.local.json /inheritance:r /grant:r "*${me}:F" | Out-Null
        if ($LASTEXITCODE) { Write-Host 'FAILED: could not protect the login file'; exit 1 }
        $configs += 'user_data\ui.local.json'
    }
    $options = $configs | ForEach-Object { '--config', $_ }
    & $python -m okx_agent.safety $configs
    if ($LASTEXITCODE) { exit 1 }
    # Only a strategy whose every purchase goes through the risk gate may trade, even with pretend money.
    & $python -m okx_agent.gated $Strategy
    if ($LASTEXITCODE) { exit 1 }
    try { Invoke-RestMethod 'https://www.okx.com/api/v5/public/time' -TimeoutSec 15 | Out-Null }
    catch { Write-Host "STOPPED: OKX is not reachable from this network: $($_.Exception.Message)"; exit 2 }
    # A strategy that reads funding or swap prices beside the candles starts only when they can be had live.
    & $python -m okx_agent.paper feeds $Strategy
    if ($LASTEXITCODE) { exit 2 }
    # --dry-run is a second lock: it overrides whatever the configuration says.
    New-Item -ItemType Directory -Force user_data\logs | Out-Null
    # One strategy trades at a time, whoever started it: each run keeps the limits for itself alone.
    # Asked last, just before the start, so that nothing started during the checks above is missed.
    & $python -m okx_agent.paper free
    if ($LASTEXITCODE) { exit 2 }
    & $python -m freqtrade trade --dry-run $options --userdir user_data `
        --db-url "sqlite:///user_data/paper-$Strategy.sqlite" --logfile "user_data\logs\freqtrade-$Strategy.log" --strategy $Strategy
    exit $LASTEXITCODE
} finally { Pop-Location }
