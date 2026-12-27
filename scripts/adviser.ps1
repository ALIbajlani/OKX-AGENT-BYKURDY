# Says how many answers of the adviser are kept and whether the model can be asked. Changes nothing.
# With -Try it asks the model one invented question, which costs a little money, to check the connection.
param([switch]$Try)
$root = Split-Path $PSScriptRoot
Push-Location $root
try {
    if ($Try) { & "$root\.venv\Scripts\python.exe" -m okx_agent.adviser --try }
    else { & "$root\.venv\Scripts\python.exe" -m okx_agent.adviser }
    exit $LASTEXITCODE
} finally { Pop-Location }
