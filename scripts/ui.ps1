# Opens FreqUI at http://127.0.0.1:8080 on this computer only. Press Ctrl+C to stop it.
$root = Split-Path $PSScriptRoot
$python = "$root\.venv\Scripts\python.exe"
$configs = 'user_data\config.json', 'user_data\ui.local.json'
$options = $configs | ForEach-Object { '--config', $_ }
Push-Location $root
try {
    & $python -m okx_agent.ui_setup
    # Only the current Windows user may read the login. By SID: a name equal to the computer's name means the computer.
    $me = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    icacls.exe user_data\ui.local.json /inheritance:r /grant:r "*${me}:F" | Out-Null
    if ($LASTEXITCODE) { Write-Host 'FAILED: could not protect the login file'; exit 1 }
    & $python -m okx_agent.safety $configs
    if ($LASTEXITCODE) { exit 1 }
    Write-Host 'Open http://127.0.0.1:8080'
    & $python -m freqtrade webserver $options --userdir user_data
    exit $LASTEXITCODE
} finally { Pop-Location }
