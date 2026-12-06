[CmdletBinding()]
param(
    # Checkout of github.com/andrewyng/openworker with .venv and surfaces\gui\node_modules;
    # default: the folder "openworker" beside this repository.
    [string]$OpenWorker = "",
    [string]$Workspace = $HOME
)

# Starts OpenWorker from source with the Finanzanalyse coworker: agent server (port 8765),
# browser UI (port 1420), then opens the browser. Closing this window stops both.
$ErrorActionPreference = "Stop"
if (-not $OpenWorker) {
    $OpenWorker = Join-Path (Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)) "openworker"
}

$python = Join-Path $OpenWorker ".venv\Scripts\python.exe"
$gui = Join-Path $OpenWorker "surfaces\gui"
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    Write-Error "OpenWorker nicht eingerichtet: $python fehlt. Siehe docs\OPENWORKER.md."
    exit 1
}
if (-not (Test-Path -LiteralPath (Join-Path $gui "node_modules") -PathType Container)) {
    Write-Error "OpenWorker-Oberflaeche nicht eingerichtet: in $gui 'npm install' ausfuehren."
    exit 1
}
foreach ($port in 8765, 1420) {
    if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) {
        Write-Error "Port $port ist belegt (laeuft OpenWorker oder AI Studio schon?). Erst beenden."
        exit 1
    }
}

# Persona bundle and MCP entry are refreshed on every start, so updates of AgentKit arrive.
# PYTHONPATH: this repository's AgentKit, even if another copy is installed in the same Python.
$env:PYTHONPATH = Split-Path -Parent $MyInvocation.MyCommand.Path
python -m agentkit openworker --ziel (Join-Path $HOME "openworker-persona") --mcp-eintragen | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Error "Finanzanalyse-Coworker konnte nicht eingerichtet werden (python -m agentkit openworker)."
    exit 1
}
Remove-Item Env:PYTHONPATH

$token = Join-Path $env:APPDATA "coworker\sidecar-8765.token"
Remove-Item -LiteralPath $token -ErrorAction SilentlyContinue  # wait for this launch's token
$server = Start-Process -FilePath $python -ArgumentList @("-m", "coworker.server.run", "--cwd", "`"$Workspace`"", "--port", "8765") `
    -WorkingDirectory $OpenWorker -PassThru -WindowStyle Minimized
for ($i = 0; $i -lt 60 -and -not (Test-Path -LiteralPath $token); $i++) { Start-Sleep -Milliseconds 500 }
$ui = Start-Process -FilePath "npm.cmd" -ArgumentList @("run", "dev") -WorkingDirectory $gui -PassThru -WindowStyle Minimized
try {
    Start-Sleep -Seconds 4
    Start-Process "http://localhost:1420"
    Write-Host "OpenWorker laeuft: http://localhost:1420  (Finanzanalyse unter 'Coworker'). Beenden mit Strg+C."
    Wait-Process -Id $server.Id
} finally {
    foreach ($process in $ui, $server) {
        if ($process -and -not $process.HasExited) { & taskkill /PID $process.Id /T /F | Out-Null }
    }
}
