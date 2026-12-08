# Installs or updates AgentKit and sets up all specialists in OpenWorker.
# Customers run one line in PowerShell (or double-click AgentKit-installieren.cmd):
#   irm https://raw.githubusercontent.com/svensteiner/agenten-vorlage/main/installieren.ps1 | iex
# Python 3.11+ is installed through winget if missing; Git is not needed.
& {
    $ErrorActionPreference = "Stop"
    $source = "https://github.com/svensteiner/agenten-vorlage/archive/refs/heads/main.zip"
    if ($env:AGENTKIT_QUELLE) { $source = $env:AGENTKIT_QUELLE }  # a local checkout, for tests

    function Find-Python {
        foreach ($candidate in @(@("python"), @("py", "-3"))) {
            if (-not (Get-Command $candidate[0] -ErrorAction SilentlyContinue)) { continue }
            $arguments = @($candidate | Select-Object -Skip 1)
            # The Microsoft Store stub named python.exe prints nothing and fails this check.
            $ok = & $candidate[0] @arguments -c "import sys; print(sys.version_info >= (3, 11))" 2>$null
            if ($ok -eq "True") { return , $candidate }
        }
        return $null
    }

    $python = Find-Python
    if (-not $python) {
        Write-Host "Python fehlt, wird installiert ..."
        winget install --exact --id Python.Python.3.12 --scope user --silent `
            --accept-package-agreements --accept-source-agreements | Out-Null
        $env:Path = [Environment]::GetEnvironmentVariable("Path", "User") + ";" +
                    [Environment]::GetEnvironmentVariable("Path", "Machine")
        $python = Find-Python
        if (-not $python) {
            Write-Host "Python konnte nicht installiert werden. Bitte von python.org installieren und erneut starten." -ForegroundColor Red
            return
        }
    }
    $arguments = @($python | Select-Object -Skip 1)

    Write-Host "AgentKit wird installiert ..."
    & $python[0] @arguments -m pip install --quiet --upgrade --disable-pip-version-check --no-warn-script-location $source
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Installation fehlgeschlagen (Internetverbindung?)." -ForegroundColor Red
        return
    }
    & $python[0] @arguments -m agentkit
    # Self test without a model call; it only shows the result and never fails the installation.
    Write-Host "`nSelbsttest ..."
    & $python[0] @arguments -m agentkit selbsttest
    # ASCII only: Windows PowerShell reads a saved .ps1 without BOM in the ANSI code page.
    if ($LASTEXITCODE -eq 0) {
        Write-Host "`nFertig. Weiter in OpenWorker: links unter Coworker einen Spezialisten anklicken, den Ordner mit den Unterlagen dazunehmen und den Auftrag in eigenen Worten schreiben."
    } else {
        Write-Host "`nAgentKit ist installiert, aber der Selbsttest zeigt rote Punkte. Bitte die Hinweise oben befolgen." -ForegroundColor Yellow
    }
    $global:LASTEXITCODE = 0
}
