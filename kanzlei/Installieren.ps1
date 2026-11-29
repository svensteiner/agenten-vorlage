# BMD-Buchungsvorschlag – einmalige Einrichtung für diesen Windows-Benutzer.
# Legt die Python-Umgebung an, speichert den Claude-Schlüssel verschlüsselt (Windows-DPAPI,
# nur dieser Benutzer kann ihn lesen) und erstellt die Desktop-Verknüpfung.
[CmdletBinding()]
param([switch]$OhneSchluessel, [switch]$OhneVerknuepfung, [string]$Arbeitsordner = "")

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Daten = Join-Path $env:APPDATA "BMD-Buchungsvorschlag"
$Schluessel = Join-Path $Daten "anthropic.key"
if (-not $Arbeitsordner) { $Arbeitsordner = Join-Path ([Environment]::GetFolderPath("MyDocuments")) "BMD-Buchungsvorschlag" }

function Find-Python {
    foreach ($candidate in @(@("py", "-3.12"), @("py", "-3"), @("python"))) {
        $exe = Get-Command $candidate[0] -ErrorAction SilentlyContinue
        if ($null -eq $exe) { continue }
        $arguments = @($candidate | Select-Object -Skip 1) + @("-c", "import sys; print(sys.executable) if sys.version_info >= (3, 11) else sys.exit(1)")
        $path = & $exe.Source @arguments 2>$null
        if ($LASTEXITCODE -eq 0 -and $path) { return ([string]$path).Trim() }
    }
    return $null
}

Write-Host "1/4 Python suchen ..."
$Python = Find-Python
if (-not $Python) {
    $antwort = Read-Host "Python 3.12 fehlt. Jetzt über winget installieren? (j/n)"
    if ($antwort -notmatch "^[jJyY]") { throw "Ohne Python geht es nicht. Python 3.12 von python.org installieren und erneut starten." }
    winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "User") + ";" + [Environment]::GetEnvironmentVariable("Path", "Machine")
    $Python = Find-Python
    if (-not $Python) { throw "Python wurde installiert, ist aber noch nicht auffindbar. Fenster schließen und Installieren erneut starten." }
}

Write-Host "2/4 Programm einrichten (dauert etwa eine Minute) ..."
$Venv = Join-Path $Root ".venv"
if (-not (Test-Path -LiteralPath (Join-Path $Venv "Scripts\python.exe"))) { & $Python -m venv $Venv }
$VenvPython = Join-Path $Venv "Scripts\python.exe"
& $VenvPython -m pip install --quiet --disable-pip-version-check -e $Root
if ($LASTEXITCODE -ne 0) { throw "Einrichtung fehlgeschlagen. Internetverbindung prüfen und erneut starten." }

Write-Host "3/4 Claude-Schlüssel speichern ..."
if (-not $OhneSchluessel) {
    New-Item -ItemType Directory -Force -Path $Daten | Out-Null
    $eingabe = Read-Host "Claude-API-Schlüssel einfügen (beginnt mit sk-ant-)" -AsSecureString
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($eingabe)
    try { $klar = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr).Trim() }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
    if ($klar -notmatch "^sk-ant-[A-Za-z0-9_\-]{20,}$") { throw "Das sieht nicht wie ein Claude-API-Schlüssel aus. Installieren erneut starten." }
    # Store the trimmed key, so a pasted trailing space does not break every later run.
    ConvertTo-SecureString $klar -AsPlainText -Force | ConvertFrom-SecureString | Set-Content -LiteralPath $Schluessel -Encoding ASCII
    $klar = $null
}

Write-Host "4/4 Arbeitsordner und Verknüpfung anlegen ..."
$Beispiel = Join-Path $Arbeitsordner "Beispielmandant"
if (-not (Test-Path -LiteralPath $Beispiel)) {
    $Fixture = Join-Path $Root "agentkit\library\plugins\bmd-buchungsvorschlag\evals\oktober"
    New-Item -ItemType Directory -Force -Path (Join-Path $Beispiel "Belege") | Out-Null
    Copy-Item -LiteralPath (Join-Path $Fixture "kanzleivorgaben.md") -Destination $Beispiel
    Get-ChildItem -LiteralPath (Join-Path $Fixture "belege") | Copy-Item -Destination (Join-Path $Beispiel "Belege")
}
if (-not $OhneVerknuepfung) {
    $Desktop = [Environment]::GetFolderPath("Desktop")
    $Shell = New-Object -ComObject WScript.Shell
    $Link = $Shell.CreateShortcut((Join-Path $Desktop "BMD-Buchungsvorschlag.lnk"))
    $Link.TargetPath = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
    $Link.Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$(Join-Path $Root 'kanzlei\Buchungsvorschlag.ps1')`""
    $Link.WorkingDirectory = $Arbeitsordner
    $Link.Description = "Belege eines Mandanten in eine geprüfte BMD-Importdatei"
    $Link.Save()
}
Write-Host ""
Write-Host "Fertig. Auf dem Desktop 'BMD-Buchungsvorschlag' doppelklicken."
Write-Host "Zum Ausprobieren den Ordner $Beispiel wählen."
