# Says how many answers of the adviser are kept and whether the model can be asked. Changes nothing.
# With -Estimate <Strategy> it counts the questions a measurement of that strategy would ask and what they
# would cost. That asks no model and costs nothing; the estimate waits 15 minutes for a yes.
# With -Try it asks the model one invented question, which costs a little money, to check the connection.
param([switch]$Try, [string]$Estimate)
$root = Split-Path $PSScriptRoot
Push-Location $root
try {
    if ($Estimate) { & "$root\.venv\Scripts\python.exe" -m okx_agent.adviser --estimate $Estimate }
    elseif ($Try) { & "$root\.venv\Scripts\python.exe" -m okx_agent.adviser --try }
    else { & "$root\.venv\Scripts\python.exe" -m okx_agent.adviser }
    exit $LASTEXITCODE
} finally { Pop-Location }
