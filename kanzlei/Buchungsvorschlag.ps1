# BMD-Buchungsvorschlag – Start per Desktop-Verknüpfung.
# Mandantenordner wählen, Mandant und Periode bestätigen, Ergebnis im Explorer öffnen.
[CmdletBinding()]
# -Still: no dialogs, result on the console (scheduled tasks, IT tests).
# A key already set in ANTHROPIC_API_KEY takes precedence over the stored one.
param([string]$Ordner = "", [string]$Mandant = "", [string]$Periode = "", [switch]$Still)

$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Windows.Forms, Microsoft.VisualBasic
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Titel = "BMD-Buchungsvorschlag"
$Schluessel = Join-Path $env:APPDATA "BMD-Buchungsvorschlag\anthropic.key"
$Agentkit = Join-Path $Root ".venv\Scripts\agentkit.exe"

function Show-Message([string]$text, [string]$icon = "Information") {
    if ($Still) { Write-Host $text; return }
    [void][System.Windows.Forms.MessageBox]::Show($text, $Titel, "OK", $icon)
}
$Vorgegeben = [bool]$env:ANTHROPIC_API_KEY

try {
    if (-not (Test-Path -LiteralPath $Agentkit)) { throw "Noch nicht eingerichtet. Bitte zuerst Installieren.cmd ausführen." }
    if (-not $Vorgegeben -and -not (Test-Path -LiteralPath $Schluessel)) { throw "Kein Claude-Schlüssel gespeichert. Bitte Installieren.cmd erneut ausführen." }
    if (-not $Ordner -and $Still) { throw "-Still braucht -Ordner." }
    if (-not $Ordner) {
        $dialog = New-Object System.Windows.Forms.FolderBrowserDialog
        $dialog.Description = "Mandantenordner wählen (darin der Ordner 'Belege')"
        $dialog.SelectedPath = (Get-Location).Path
        if ($dialog.ShowDialog() -ne "OK") { exit 0 }
        $Ordner = $dialog.SelectedPath
    }
    if (-not (Test-Path -LiteralPath (Join-Path $Ordner "Belege") -PathType Container)) {
        throw "Im Ordner $Ordner fehlt der Unterordner 'Belege'. Belege dort ablegen und erneut starten."
    }
    if (-not $Mandant -and $Still) { $Mandant = Split-Path -Leaf $Ordner }
    if (-not $Mandant) {
        $Mandant = [Microsoft.VisualBasic.Interaction]::InputBox("Name des Mandanten:", $Titel, (Split-Path -Leaf $Ordner))
        if (-not $Mandant) { exit 0 }
    }
    if (-not $Periode -and $Still) { $Periode = (Get-Date).AddMonths(-1).ToString("yyyy-MM") }
    if (-not $Periode) {
        $vormonat = (Get-Date).AddMonths(-1).ToString("yyyy-MM")
        $Periode = [Microsoft.VisualBasic.Interaction]::InputBox("Periode (JJJJ-MM):", $Titel, $vormonat)
        if (-not $Periode) { exit 0 }
    }
    # The key lives only in this process and its child; it is never written in plain text.
    if (-not $Vorgegeben) {
        try { $sicher = Get-Content -LiteralPath $Schluessel -Raw | ConvertTo-SecureString }
        catch { throw "Der gespeicherte Claude-Schlüssel gehört zu einem anderen Windows-Benutzer oder PC. Bitte Installieren.cmd erneut ausführen." }
        $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($sicher)
        try { $env:ANTHROPIC_API_KEY = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) }
        finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
    }
    Write-Host "Belege werden bearbeitet. Das dauert einige Minuten, bitte Fenster offen lassen ..."
    # Native stderr must not turn into a terminating error in Windows PowerShell 5.1.
    $ErrorActionPreference = "Continue"
    # The CLI writes UTF-8; Windows PowerShell 5.1 would otherwise decode it as OEM code page.
    [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
    # "key=value" keeps names starting with "-" away from argparse; PS 5.1 mangles quotes and
    # a trailing backslash in native arguments, so both are removed first.
    $Mandant = $Mandant.Replace('"', "'").Trim()
    $Ordner = $Ordner.TrimEnd("\")
    if ($Ordner -match ":$") { $Ordner += "\." }
    $ausgabe = & $Agentkit kanzlei $Ordner "--mandant=$Mandant" "--periode=$Periode" 2>&1 | ForEach-Object { "$_" }
    $code = $LASTEXITCODE
    $ErrorActionPreference = "Stop"
    $env:ANTHROPIC_API_KEY = $null
    $text = ($ausgabe -join "`n").Trim()
    if ($text -notmatch "(?m)^Ergebnis: (.+)$") {
        try { $text = ($text | ConvertFrom-Json).summary } catch { }
        throw "Lauf fehlgeschlagen: $text"
    }
    if (-not $Still) { Start-Process explorer.exe -ArgumentList ('"{0}"' -f $Matches[1].Trim()) }
    Show-Message $text $(if ($code -eq 0) { "Information" } else { "Warning" })
} catch {
    $env:ANTHROPIC_API_KEY = $null
    Show-Message $_.Exception.Message "Error"
    exit 1
}
