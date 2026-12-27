# Force-stops this project's paper trading, FreqUI and dashboard if their window is gone. Prefer Ctrl+C in that window.
$python = "$(Split-Path $PSScriptRoot)\.venv\Scripts\python.exe"
function Get-Running {
    @(Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
        Where-Object { $_.ExecutablePath -eq $python -and $_.CommandLine -match '-m (freqtrade (trade|webserver)|okx_agent\.dashboard)( |$)' })
}
$found = Get-Running
if (-not $found) { Write-Host 'Nothing to stop: no program of this project is running.'; exit 0 }
# taskkill reports an error when a parent exits with its child, so check what is left instead.
foreach ($process in $found) { taskkill.exe /PID $process.ProcessId /T /F *> $null }
Start-Sleep -Seconds 1
if (Get-Running) { Write-Host 'FAILED: a process is still running.'; exit 1 }
Write-Host 'Stopped.'
exit 0
