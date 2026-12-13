# Windows PowerShell 5.1. Without -Einrichten or -Jetzt this only validates the supplied export.
[CmdletBinding(SupportsShouldProcess=$true, DefaultParameterSetName="Pruefen")]
param(
    [Parameter(Mandatory=$true)][string]$Ordner,
    [ValidatePattern('^([01][0-9]|2[0-3]):[0-5][0-9]$')][string]$Zeit = "08:15",
    [string]$PythonPfad,
    [Parameter(ParameterSetName="Plan")][switch]$Einrichten,
    [Parameter(ParameterSetName="Lauf")][switch]$Jetzt
)
$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

function Stop-Forderungslauf([int]$Code, [string]$Hinweis) {
    [Console]::Error.WriteLine($Hinweis)
    exit $Code
}

try {
    if ($Ordner -notmatch '^[A-Za-z]:[\\/]' -or $Ordner -match '["%\x00-\x1f]') {
        Stop-Forderungslauf 2 "Absoluten lokalen Ordner angeben."
    }
    $folder = Get-Item -LiteralPath $Ordner -Force
    if (-not $folder.PSIsContainer -or -not $folder.Parent -or
        $folder.PSDrive.DisplayRoot -or $folder.PSDrive.Root.StartsWith("\\")) {
        Stop-Forderungslauf 2 "Eigener lokaler Ordner erforderlich."
    }
    for ($part = $folder; $null -ne $part; $part = $part.Parent) {
        if ($part.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            Stop-Forderungslauf 2 "Ordner ohne Verknuepfungen verwenden."
        }
    }
    $root = $folder.FullName.TrimEnd('\')
    if ($env:AGENTKIT_ROOT -and ([IO.Path]::GetFullPath($env:AGENTKIT_ROOT)).TrimEnd('\') -ne $root) {
        Stop-Forderungslauf 2 "Ordner weicht von der vorhandenen Freigabe ab."
    }
    if (Test-Path -LiteralPath (Join-Path $root "STOP")) {
        Stop-Forderungslauf 3 "STOP aktiv. Kein Tageslauf."
    }
    $source = Join-Path $root "posten.csv"
    if (-not (Test-Path -LiteralPath $source -PathType Leaf) -or
        (Get-Item -LiteralPath $source).LastWriteTime.Date -ne [DateTime]::Today) {
        Stop-Forderungslauf 4 "Der heutige Export fehlt."
    }

    $package = Split-Path -Parent $PSScriptRoot
    if (-not $PythonPfad) {
        $launcher = Get-Command -Name py.exe -CommandType Application -ErrorAction SilentlyContinue |
                    Select-Object -First 1
        if ($launcher) {
            $PythonPfad = & $launcher.Source -3 -I -c "import sys; print(sys.executable)" 2>$null
        }
        if (-not $PythonPfad) {
            $PythonPfad = (Get-Command -Name python.exe -CommandType Application | Select-Object -First 1).Source
        }
    }
    if ($PythonPfad -notmatch '^[A-Za-z]:\\.*\\python\.exe$' -or
        -not (Test-Path -LiteralPath $PythonPfad -PathType Leaf) -or
        ($PythonPfad + $PSCommandPath) -match '["%\x00-\x1f]') {
        Stop-Forderungslauf 2 "Lokalen Python-Pfad pruefen."
    }
    if (Test-Path -LiteralPath (Join-Path $package "windows_start.py") -PathType Leaf) {
        $command = "-I -X utf8 windows_start.py"
    } elseif (Test-Path -LiteralPath (Join-Path $package "agentkit\__main__.py") -PathType Leaf) {
        $command = "-E -X utf8 -m agentkit"
    } else {
        Stop-Forderungslauf 2 "Vollstaendiges AgentKit-Paket erforderlich."
    }
    $mode = if ($Jetzt) { "--taeglich" } else { "" }
    if ($Jetzt -and -not $PSCmdlet.ShouldProcess("Tagesliste", "Erstellen")) { exit 0 }
    $request = [Diagnostics.ProcessStartInfo]::new()
    $request.FileName = $PythonPfad
    $request.WorkingDirectory = $package
    $request.Arguments = ('{0} forderungen --ordner "{1}" --datei "{2}" {3}' -f $command, $root, $source, $mode)
    $request.UseShellExecute = $false
    $request.CreateNoWindow = $true
    $request.RedirectStandardOutput = $true
    $request.RedirectStandardError = $true
    $request.EnvironmentVariables.Clear()
    foreach ($key in "PATH","SYSTEMROOT","WINDIR","TEMP","TMP","USERPROFILE","LOCALAPPDATA","APPDATA","AGENTKIT_RUNTIME_DIR") {
        $value = [Environment]::GetEnvironmentVariable($key)
        if ($value) { $request.EnvironmentVariables[$key] = $value }
    }
    $request.EnvironmentVariables["AGENTKIT_ROOT"] = $root
    # Keep previews, diagnostics and customer paths out of the console and task history.
    $process = [Diagnostics.Process]::Start($request)
    try {
        $outputDrain = $process.StandardOutput.BaseStream.CopyToAsync([IO.Stream]::Null)
        $errorDrain = $process.StandardError.BaseStream.CopyToAsync([IO.Stream]::Null)
        $process.WaitForExit()
        $outputDrain.Wait()
        $errorDrain.Wait()
        if ($process.ExitCode -ne 0) {
            Stop-Forderungslauf 2 "Pruefung fehlgeschlagen. Export, STOP, bestehende Tagesliste und Installation pruefen."
        }
    } finally {
        $process.Dispose()
    }
    if ($Jetzt) {
        $verlauf = Join-Path $PSScriptRoot "Forderungen-verlauf.ps1"
        & $verlauf -Ordner $root
        if ($LASTEXITCODE -ne 0) {
            Stop-Forderungslauf 5 "Verlauf nicht bestaetigt. Tageslisten, Export und STOP pruefen."
        }
        Write-Output "Tagesliste und Verlauf bereit. Vor Verwendung pruefen. Kein Versand."
        exit 0
    }

    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        $digest = $sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($root.ToUpperInvariant()))
        $name = "AgentKit-OP-" + [BitConverter]::ToString($digest, 0, 8).Replace("-", "")
    } finally {
        $sha.Dispose()
    }
    if (-not $Einrichten) {
        Write-Output "Pruefung erfolgreich. Keine Aufgabe eingerichtet. $name um $Zeit"
        exit 0
    }
    if ($PSCmdlet.ShouldProcess($name, "Taeglich um $Zeit einrichten")) {
        $shell = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
        $arguments = '-NoLogo -NoProfile -NonInteractive -WindowStyle Hidden -File "{0}" -Ordner "{1}" -PythonPfad "{2}" -Jetzt' -f $PSCommandPath, $root, $PythonPfad
        $action = New-ScheduledTaskAction -Execute $shell -Argument $arguments -WorkingDirectory $package
        $time = [DateTime]::ParseExact($Zeit, "HH:mm", [Globalization.CultureInfo]::InvariantCulture)
        $trigger = New-ScheduledTaskTrigger -Daily -At $time
        $user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
        $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
        $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
        Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $principal | Out-Null
        Write-Output "Eingerichtet. $name um $Zeit. Benutzer muss angemeldet sein."
    }
} catch {
    Stop-Forderungslauf 1 "Planung fehlgeschlagen. Zugriffsrechte, Programmordner und Aufgabenplanung pruefen."
}
