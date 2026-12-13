[CmdletBinding()]
param(
    # Checkout of github.com/andrewyng/openworker with .venv and surfaces\gui\node_modules;
    # default: the folder "openworker" beside this repository.
    [string]$OpenWorker = "",
    [string]$Workspace = (Join-Path $env:LOCALAPPDATA "AgentKit\Beispiel")
)

# Starts OpenWorker from source with all AgentKit specialists: agent server (port 8765),
# browser UI (port 1420), then opens the browser. Closing this window stops both.
$ErrorActionPreference = "Stop"
if (-not $OpenWorker) {
    $OpenWorker = Join-Path (Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)) "openworker"
}

if (-not (Test-Path -LiteralPath $Workspace -PathType Container)) {
    Write-Error "Bitte einen vorhandenen Testordner mit -Workspace angeben."
    exit 1
}
$Workspace = (Resolve-Path -LiteralPath $Workspace).ProviderPath
if ($Workspace -eq $HOME -or $Workspace -eq [IO.Path]::GetPathRoot($Workspace)) {
    Write-Error "Bitte einen eigenen Arbeitsordner waehlen."
    exit 1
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
        Write-Error "Port $port ist belegt (laeuft OpenWorker schon?). Erst beenden."
        exit 1
    }
}

$token = Join-Path $env:APPDATA "coworker\sidecar-8765.token"
Remove-Item -LiteralPath $token -ErrorAction SilentlyContinue  # wait for this launch's token
$server = Start-Process -FilePath $python -ArgumentList @("-m", "coworker.server.run", "--host", "127.0.0.1", "--mode", "interactive", "--cwd", "`"$Workspace`"", "--port", "8765") `
    -WorkingDirectory $OpenWorker -PassThru -WindowStyle Hidden
for ($i = 0; $i -lt 60 -and -not (Test-Path -LiteralPath $token); $i++) { Start-Sleep -Milliseconds 500 }

# Specialists and MCP servers are refreshed on every start, so updates of AgentKit arrive.
# PYTHONPATH: this repository's AgentKit, even if another copy is installed in the same Python.
$previousPythonPath = $env:PYTHONPATH
$env:PYTHONPATH = Split-Path -Parent $MyInvocation.MyCommand.Path
try {
    python -m agentkit einrichten --ordner $Workspace
    $setup = $LASTEXITCODE
} finally {
    $env:PYTHONPATH = $previousPythonPath
}
if ($setup -ne 0) {
    & taskkill /PID $server.Id /T /F | Out-Null
    Write-Error "Spezialisten konnten nicht eingerichtet werden (python -m agentkit einrichten)."
    exit 1
}
$ui = Start-Process -FilePath "npm.cmd" -ArgumentList @("run", "dev") -WorkingDirectory $gui -PassThru -WindowStyle Hidden
try {
    Start-Sleep -Seconds 4
    Start-Process "http://localhost:1420"
    Write-Host "OpenWorker laeuft: http://localhost:1420  (Spezialisten unter 'Coworker'). Beenden mit Strg+C."
    Wait-Process -Id $server.Id
} finally {
    foreach ($process in $ui, $server) {
        if ($process -and -not $process.HasExited) { & taskkill /PID $process.Id /T /F | Out-Null }
    }
}
