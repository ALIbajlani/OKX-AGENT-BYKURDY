# Says how many answers of the adviser are kept and whether the model can be asked. Changes nothing.
# With -Try it asks the model one invented question, which costs a little, to check the connection.
# With -Plan it goes through Claude Code, on your own Claude plan, with no key and no package.
param([switch]$Try, [switch]$Plan)
$root = Split-Path $PSScriptRoot
Push-Location $root
$before = $env:OKX_ADVISER
try {
    if ($Plan) { $env:OKX_ADVISER = 'plan' }
    if ($Try) { & "$root\.venv\Scripts\python.exe" -m okx_agent.adviser --try }
    else { & "$root\.venv\Scripts\python.exe" -m okx_agent.adviser }
    exit $LASTEXITCODE
} finally { $env:OKX_ADVISER = $before; Pop-Location }
