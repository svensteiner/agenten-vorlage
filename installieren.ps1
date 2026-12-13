# Installs or updates AgentKit and sets up all specialists in OpenWorker.
# Customers run one line in PowerShell (or double-click AgentKit-installieren.cmd):
#   irm https://raw.githubusercontent.com/svensteiner/agenten-vorlage/main/installieren.ps1 | iex
# Python 3.11+ is installed through winget if missing; Git is not needed.
& {
    $ErrorActionPreference = "Stop"
    $source = "https://github.com/svensteiner/agenten-vorlage/archive/refs/heads/main.zip"
    if ($env:AGENTKIT_QUELLE) { $source = $env:AGENTKIT_QUELLE }  # a local checkout, for tests
    # ASCII only: Windows PowerShell reads a saved .ps1 without BOM in the ANSI code page.
    $longPathHelp = "Der Ordnerpfad ist fuer Windows zu lang. Abhilfe: PowerShell als Administrator oeffnen, " +
        "diese Zeile ausfuehren und danach die Installation wiederholen:`n" +
        "  Set-ItemProperty HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem LongPathsEnabled 1"

    function Find-Python {
        # Probes write to stderr when no Python is there ("py -3"); with "Stop" Windows PowerShell
        # would end the whole installer on that, even with 2>$null. Local to this function.
        $ErrorActionPreference = "Continue"
        foreach ($candidate in @(@("python"), @("py", "-3"))) {
            if (-not (Get-Command $candidate[0] -ErrorAction SilentlyContinue)) { continue }
            $arguments = @($candidate | Select-Object -Skip 1)
            # The Microsoft Store stub named python.exe prints nothing and fails this check.
            $ok = & $candidate[0] @arguments -c "import sys; print(sys.version_info >= (3, 11))" 2>$null
            if ($ok -eq "True") { return , $candidate }
        }
        return $null
    }

    function Find-OldPython {
        $ErrorActionPreference = "Continue"  # see Find-Python
        foreach ($candidate in @("python", "py")) {
            if (-not (Get-Command $candidate -ErrorAction SilentlyContinue)) { continue }
            $version = & $candidate -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
            if ($version) { return "$version" }
        }
        return $null
    }

    function Install-Python {
        if (-not (Get-Command winget -ErrorAction SilentlyContinue)) { return }
        Write-Host "Python fehlt, wird installiert ..."
        winget install --exact --id Python.Python.3.12 --scope user --silent `
            --accept-package-agreements --accept-source-agreements | Out-Null
        $env:Path = [Environment]::GetEnvironmentVariable("Path", "User") + ";" +
                    [Environment]::GetEnvironmentVariable("Path", "Machine")
    }

    function Write-InstallError([string[]] $log) {
        $text = $log -join "`n"
        if ($text -match "Long Path|WinError 206|Dateiname oder die Erweiterung ist zu lang") {
            Write-Host $longPathHelp -ForegroundColor Red
        } else {
            Write-Host "Installation fehlgeschlagen. Bitte die Internetverbindung pruefen und erneut starten." -ForegroundColor Red
            Write-Host "Technische Details fuer den Support:"
            $log | Select-Object -Last 5 | ForEach-Object { Write-Host "  $_" }
        }
    }

    $python = Find-Python
    if (-not $python) {
        $old = Find-OldPython
        Install-Python
        $python = Find-Python
        if (-not $python) {
            if ($old) { Write-Host "Gefunden wurde Python $old. AgentKit braucht Python 3.11 oder neuer." -ForegroundColor Red }
            Write-Host ("Python konnte nicht installiert werden. Bitte Python 3.12 von https://www.python.org/downloads/ " +
                "installieren (im ersten Fenster 'Add python.exe to PATH' ankreuzen) und dann erneut starten.") -ForegroundColor Red
            return
        }
    }
    $arguments = @($python | Select-Object -Skip 1)

    Write-Host "AgentKit wird installiert ..."
    # pip writes warnings to stderr; with "Stop" Windows PowerShell would treat them as a failure.
    $ErrorActionPreference = "Continue"
    $log = & $python[0] @arguments -m pip install --quiet --upgrade --disable-pip-version-check `
        --no-warn-script-location $source 2>&1 | ForEach-Object { "$_" }
    $pipExit = $LASTEXITCODE
    $ErrorActionPreference = "Stop"
    if ($pipExit -ne 0) {
        Write-InstallError $log
        return
    }
    # Give a fresh install a dedicated synthetic example. Never replace an existing scope.
    $state = if ($env:COWORKER_STATE_DIR) { $env:COWORKER_STATE_DIR } else { Join-Path $env:APPDATA "coworker" }
    $demo = Join-Path $env:LOCALAPPDATA "AgentKit\Beispiel"
    if (-not (Test-Path -LiteralPath (Join-Path $state "mcp.json")) -and -not (Test-Path -LiteralPath $demo)) {
        & $python[0] @arguments -m agentkit beispiel finanzanalyse --ziel $demo
        if ($LASTEXITCODE -ne 0) { throw "Beispiel konnte nicht angelegt werden." }
        & $python[0] @arguments -m agentkit einrichten --ordner $demo
    } else {
        & $python[0] @arguments -m agentkit einrichten
    }
    if ($LASTEXITCODE -ne 0) { throw "Einrichtung fehlgeschlagen." }
    # Self test without a model call; it only shows the result and never fails the installation.
    Write-Host "`nSelbsttest ..."
    & $python[0] @arguments -m agentkit selbsttest
    if ($LASTEXITCODE -eq 0) {
        Write-Host "`nFertig. Weiter in OpenWorker: links unter Coworker einen Spezialisten anklicken, den Ordner mit den Unterlagen dazunehmen und den Auftrag in eigenen Worten schreiben."
    } else {
        Write-Host "`nAgentKit ist installiert, aber der Selbsttest zeigt rote Punkte. Bitte die Hinweise oben befolgen." -ForegroundColor Yellow
    }
    # The start command the self test names in its hints: agentkit, python, py -3 or the full path.
    # Python writes it straight to the console (not captured), so umlauts in a path stay readable.
    $ErrorActionPreference = "Continue"
    Write-Host -NoNewline "AgentKit im Terminal starten mit: "
    & $python[0] @arguments -m agentkit.startbefehl
    Write-Host -NoNewline "Beispielunterlagen zum Ausprobieren anlegen: "
    & $python[0] @arguments -m agentkit.startbefehl beispiel finanzanalyse
    $ErrorActionPreference = "Stop"
    $global:LASTEXITCODE = 0
}
