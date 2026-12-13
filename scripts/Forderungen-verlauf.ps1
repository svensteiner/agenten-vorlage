# Called after a successful daily run. Read only the current tenant's two JSON snapshots.
[CmdletBinding()]
param([Parameter(Mandatory=$true)][string]$Ordner)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$encoding = [Text.UTF8Encoding]::new($false, $true)
$culture = [Globalization.CultureInfo]::InvariantCulture

function ConvertTo-ForderungHtml([string]$Text) {
    return [Net.WebUtility]::HtmlEncode($Text)
}

function Format-ForderungEuro([string]$Betrag) {
    if (-not $Betrag) { return '&ndash;' }
    if ($Betrag -cnotmatch '^[0-9]{1,16}\.[0-9]{2}$') { throw 'Betrag' }
    return $Betrag.Replace('.', ',') + ' EUR'
}

function Get-ForderungHash([string]$Datei, [long]$Grenze) {
    $file = Get-Item -LiteralPath $Datei -Force
    if ($file.PSIsContainer -or $file.Length -gt $Grenze -or $file.LinkType -or
        ($file.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'Datei' }
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        return [BitConverter]::ToString($sha.ComputeHash([IO.File]::ReadAllBytes($Datei))).Replace("-", "")
    } finally { $sha.Dispose() }
}

function Read-ForderungListe([string]$Datei, [string]$Datum) {
    $hash = Get-ForderungHash $Datei 20000000
    $data = ConvertFrom-Json -InputObject ([IO.File]::ReadAllText($Datei, $encoding))
    if ($data.stichtag -cne $Datum -or $data.eingabe_sha256 -notmatch '^[a-f0-9]{64}$' -or
        $data.posten -isnot [array] -or $data.anzahl -ne $data.posten.Count -or $data.anzahl -gt 5000) {
        throw 'Tagesliste'
    }
    $index = [Collections.Specialized.OrderedDictionary]::new([StringComparer]::Ordinal)
    $seen = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
    $sum = $follow = [decimal]0
    foreach ($row in $data.posten) {
        if ($row.kunde -isnot [string] -or -not $row.kunde.Trim() -or $row.kunde.Length -gt 160 -or
            $row.beleg -isnot [string] -or $row.beleg -notmatch '^[\p{L}\p{N}][\p{L}\p{N} ./_-]{0,63}$' -or
            -not $seen.Add($row.beleg) -or $row.offen -cnotmatch '^[0-9]{1,12}\.[0-9]{2}$' -or
            $row.aktion -cnotin @('nachfassen', 'warten', 'klaeren', 'zusage')) { throw 'Posten' }
        [void][DateTime]::ParseExact($row.faellig, 'yyyy-MM-dd', $culture)
        if ($null -ne $row.zusage) { [void][DateTime]::ParseExact($row.zusage, 'yyyy-MM-dd', $culture) }
        $amount = [decimal]::Parse($row.offen, $culture)
        if ($amount -le 0) { throw 'Saldo' }
        $sum += $amount
        if ($row.aktion -ceq 'nachfassen') {
            if ($row.entwurf -isnot [string] -or -not $row.entwurf.Trim()) { throw 'Entwurf' }
            $follow += $amount
        }
        $key = $row.kunde.Normalize().ToUpperInvariant() + '|' + $row.beleg.Normalize().ToUpperInvariant()
        $index.Add($key, $row)
    }
    if ($sum.ToString('F2', $culture) -cne $data.offen -or $follow.ToString('F2', $culture) -cne $data.nachfassen) {
        throw 'Summen'
    }
    return @{ Data = $data; Rows = $index; Hash = $hash; File = $Datei }
}

function Assert-ForderungStand {
    if ([DateTime]::Today -ne $today -or (Test-Path -LiteralPath (Join-Path $root 'STOP'))) { throw 'STOP' }
    $export = Join-Path $root 'posten.csv'
    if ((Get-Item -LiteralPath $export).LastWriteTime.Date -ne $today -or
        (Get-ForderungHash $export 2000000) -ne $current.Data.eingabe_sha256) { throw 'Export' }
    foreach ($snapshot in @($current, $previous)) {
        if ($snapshot -and (Get-ForderungHash $snapshot.File 20000000) -ne $snapshot.Hash) { throw 'Stand' }
    }
}

try {
    if ($Ordner -notmatch '^[A-Za-z]:[\\/]' -or $Ordner -match '["%\x00-\x1f]') { throw 'Ordner' }
    $folder = Get-Item -LiteralPath $Ordner -Force
    if (-not $folder.PSIsContainer -or -not $folder.Parent -or $folder.PSDrive.DisplayRoot) { throw 'Ordner' }
    for ($part = $folder; $null -ne $part; $part = $part.Parent) {
        if ($part.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Ordner' }
    }
    $root = $folder.FullName.TrimEnd('\')
    if ($env:AGENTKIT_ROOT -and ([IO.Path]::GetFullPath($env:AGENTKIT_ROOT)).TrimEnd('\') -ne $root) { throw 'Mandant' }
    if (Test-Path -LiteralPath (Join-Path $root 'STOP')) { throw 'STOP' }
    $today = [DateTime]::Today
    $day = $today.ToString('yyyy-MM-dd', $culture)
    $name = "Forderungen-$day.json"
    $current = Read-ForderungListe (Join-Path $root $name) $day
    $last = Get-ChildItem -LiteralPath $root -File -Force -Filter 'Forderungen-*.json' |
            Where-Object { $_.Name -match '^Forderungen-[0-9]{4}-[0-9]{2}-[0-9]{2}\.json$' -and $_.Name -lt $name } |
            Sort-Object Name -Descending | Select-Object -First 1
    $previous = $null
    $period = 'Erste Liste im Ordner. Neu bezeichnet den Erstbestand.'
    $all = [Collections.Generic.List[string]]::new()
    foreach ($key in $current.Rows.Keys) { $all.Add($key) }
    if ($last) {
        $then = $last.BaseName.Substring('Forderungen-'.Length)
        $earlier = [DateTime]::ParseExact($then, 'yyyy-MM-dd', $culture)
        $previous = Read-ForderungListe $last.FullName $then
        $period = "Vergleich mit $then."
        if (($today - $earlier).Days -gt 1) { $period += ' L&uuml;cke im Verlauf. Dazwischen fehlen Tageslisten.' }
        foreach ($key in $previous.Rows.Keys) {
            if (-not $current.Rows.Contains($key)) { $all.Add($key) }
        }
    }
    Assert-ForderungStand
    $counts = @{ neu = 0; geaendert = 0; entfallen = 0; gleich = 0 }
    $labels = @{ neu = 'Neu'; geaendert = 'Ge&auml;ndert'; entfallen = 'Entfallen'; gleich = 'Unver&auml;ndert' }
    $rows = [Text.StringBuilder]::new()
    foreach ($key in $all) {
        $now = $current.Rows[$key]
        $old = if ($previous) { $previous.Rows[$key] }
        $before = $after = $promise = $action = $draft = ''
        $state = 'neu'
        if ($old) {
            $state = 'entfallen'
            $before = $old.offen
            $promise = ConvertTo-ForderungHtml $old.zusage
            $entry = $old
        }
        if ($now) {
            $after = $now.offen
            $entry = $now
            $action = ConvertTo-ForderungHtml $now.grund
            $promise = ConvertTo-ForderungHtml $now.zusage
            if ($old) {
                $state = 'gleich'
                foreach ($field in 'offen','zusage','faellig','aktion','grund') {
                    if ($old.$field -cne $now.$field) { $state = 'geaendert' }
                }
                if ($old.zusage -cne $now.zusage) {
                    $from = if ($old.zusage) { ConvertTo-ForderungHtml $old.zusage } else { 'keine' }
                    if (-not $promise) { $promise = 'keine' }
                    $promise = "<strong>Zusage ge&auml;ndert</strong><br>$from &rarr; $promise"
                }
            }
            if ($now.aktion -ceq 'nachfassen') {
                $draft = '<details><summary>Entwurf pr&uuml;fen</summary><p>' + (ConvertTo-ForderungHtml $now.entwurf) + '</p></details>'
            }
        } else {
            $action = 'In der aktuellen Liste fehlt dieser Posten. Zahlungseingang gesondert kl&auml;ren.'
        }
        $counts[$state]++
        $customer = ConvertTo-ForderungHtml $entry.kunde
        $receipt = ConvertTo-ForderungHtml $entry.beleg
        $due = ConvertTo-ForderungHtml $entry.faellig
        [void]$rows.Append("<tr><td class='$state'>$($labels[$state])</td><th scope='row'>$customer<br>$receipt</th><td>$(Format-ForderungEuro $before)</td><td>$(Format-ForderungEuro $after)</td><td>$due<br>$promise</td><td>$action$draft</td></tr>")
    }
    $total = Format-ForderungEuro $current.Data.offen
    $follow = Format-ForderungEuro $current.Data.nachfassen
    $html = @"
<!doctype html><html lang="de"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Forderungen am $day</title>
<style>
*{box-sizing:border-box}body{margin:0 auto;padding:3vw;max-width:1450px;background:#f3f6fa;color:#17263d;font:16px/1.5 system-ui,sans-serif}
header{background:#102e48;color:white;padding:2rem;border-radius:12px}h1{font-size:clamp(24px,4vw,38px);margin:0}
header p{margin:.5rem 0}main{overflow:auto}table{border-collapse:collapse;background:white;width:100%;font-size:15px}
th,td{text-align:left;vertical-align:top;padding:1rem;border-bottom:1px solid #d5dfe6;overflow-wrap:anywhere;min-width:9rem}
thead th{background:#e2ebf3}td:nth-child(3),td:nth-child(4){font-variant-numeric:tabular-nums;white-space:nowrap}
td:last-child{min-width:17rem}details{margin-top:.7rem}summary{cursor:pointer;color:#004e72;font-weight:bold}details p{white-space:pre-wrap}
.neu{color:#00634c}.geaendert{color:#174a91}.entfallen{color:#914009}.gleich{color:#505e6d}
</style></head><body>
<header><h1>Forderungen am $day</h1><p>$period</p><p>Offen <b>$total</b> &nbsp; Nachfassen <b>$follow</b></p></header>
<p><b>$($counts.neu)</b> neu &middot; <b>$($counts.geaendert)</b> ge&auml;ndert &middot; <b>$($counts.entfallen)</b> entfallen &middot; <b>$($counts.gleich)</b> unver&auml;ndert</p>
<p>Ein entfallener Posten belegt keine Zahlung. Vor jeder Kontaktaufnahme den aktuellen Eingang abgleichen. Kein Versand.</p>
<main><table><thead><tr><th>Stand</th><th>Kunde und Beleg</th><th>Bisher offen</th><th>Jetzt offen</th><th>F&auml;lligkeit und Zusage</th><th>Hinweis und Entwurf</th></tr></thead>
<tbody>$rows</tbody></table></main></body></html>
"@
    $target = Join-Path $root "Verlauf-$day.html"
    if (Test-Path -LiteralPath $target) {
        [void](Get-ForderungHash $target 40000000)
        if ([IO.File]::ReadAllText($target, $encoding) -cne $html) { throw 'Konflikt' }
        Assert-ForderungStand
    } else {
        $temp = Join-Path $root ([IO.Path]::GetRandomFileName())
        $stream = [IO.File]::Open($temp, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
        try {
            try {
                $bytes = $encoding.GetBytes($html)
                $stream.Write($bytes, 0, $bytes.Length)
                $stream.Flush($true)
            } finally { $stream.Dispose() }
            Assert-ForderungStand
            [IO.File]::Move($temp, $target)
        } finally {
            if ([IO.File]::Exists($temp)) { [IO.File]::Delete($temp) }
        }
    }
    exit 0
} catch {
    [Console]::Error.WriteLine("Verlauf abgebrochen. Export und Tageslisten im geschuetzten Ordner pruefen.")
    exit 5
}
