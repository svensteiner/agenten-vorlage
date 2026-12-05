# AgentKit: ereignisgesteuerte Offline-Erprobung

Ausgangspunkt: [Building always-on agents](https://claude.com/de/resources/articles/building-always-on-agents).
Ein Agent muss nicht dauernd rechnen. Der Host weckt ihn bei Arbeit, haelt
Ergebnisse fest und wird danach wieder still. Die bestehende Engine bleibt
fuer Planung, Rollen, Nachweise und Freigabe verantwortlich.

| Baustein | Vorhanden | Diese Erweiterung / Grenze |
| --- | --- | --- |
| Eingang | CLI und lokales Cockpit; dauerhafte Run-Checkpoints | SQLite-Queue pro Pack, eindeutige Event-ID plus exakter Task-Inhalt, maximal ein Wake-Worker |
| Zeitgeber | Kein Zeitgeber im Runner | Separater Timer-Stand, einmalig oder festes Intervall; faellige Events und Fortschreibung in einer Transaktion. Kein installierter Dienst. |
| Erinnerung | Core-Snapshot, Run-Status, ausgewaehlte Skill-Inhalte, Folgeauftraege im Cockpit | Queue speichert nur Task und Run-ID; keine Transkripte oder frueheren Laeufe im neuen Modellkontext. Langzeitgedaechtnis bleibt ein separates Thema. |
| Rechte | Rollen, Workspace- und Review-Grenzen, explizite Aktionsfreigaben im Host | Wake-CLI ist auf Offline-Demo festgelegt. Kein Credential, Connector oder allgemeines Tool-Approval per Event. |
| Ausgang | Lokale Artefakte und Berichte | Nur lokale Status-Outbox mit Run-ID; kein Versand. Leere Ticks sind still, ohne Engine oder Modellaufruf. |

## Lokal ausprobieren

Im Repository in PowerShell, mit einem **neuen** Demo-Pack:

```powershell
$pack = Join-Path $env:TEMP "agentkit-wake-demo"
python -m agentkit init $pack --profile developer --name wake-demo
python -m agentkit validate --agent $pack
python -m agentkit awake --agent $pack enqueue demo-001 --task "Offline-Workflow demonstrieren"
python -m agentkit awake --agent $pack tick
python -m agentkit awake --agent $pack status
python -m agentkit awake --agent $pack tick
```

Der zweite Tick ohne offene Arbeit liefert `idle`. Der erste Tick startet
hoechstens einen Auftrag und schreibt ueber die bestehende Demo-Engine ein
geprueftes Demo-Artefakt. Das ist kein inhaltlicher Assistententest.

Ein Termin wird erst durch einen Tick in die Queue gelegt. Der folgende Aufruf
registriert einen Testtermin fuer den naechsten Tick, noch ohne Ausfuehrung:

```powershell
$at = (Get-Date).AddSeconds(-1).ToString("yyyy-MM-dd'T'HH:mm:sszzz")
python -m agentkit awake --agent $pack schedule nachfassen-001 --at $at --task "Nachfassen demonstrieren"
python -m agentkit awake --agent $pack tick
```

`--every-seconds 3600` wiederholt im festen Abstand; das ist keine
ortszeitbasierte Kalenderregel. Verpasste Wiederholungen und Timer-Rueckstau
werden zusammengefasst, nicht nachgeholt. `cancel SCHLUESSEL` stoppt
zukuenftige Timer-Ereignisse; bereits eingelieferte Auftraege bleiben erhalten.
Gleiche IDs mit gleichem Inhalt sind idempotent, mit anderem Inhalt wird
der Aufruf abgelehnt. Neue Ticks brauchen keinen laufenden Modellprozess.

## Wiederanlauf und Daten

Die Queue liegt in `.agentkit-awake/` im Pack und gehoert zum privaten
lokalen Zustand. Ein frisches Pack ignoriert dieses Verzeichnis in Git.
Bei aelteren Packs ausserhalb dieses Repos muss es lokal ausgeschlossen
werden. Nur vom Betreiber formulierte Testinhalte, keine Zugangsdaten,
Kundenmails oder Inhalte von Webhooks in die Queue schreiben. SQLite und
OS-Sperren auf lokaler Platte verwenden, nicht im Netzlaufwerk oder Sync-Ordner.

Der Worker reserviert die Run-ID vor dem Start. Nach einem Prozessabbruch
wird ein terminaler Engine-Checkpoint ausgewertet, falls vorhanden.
Andernfalls meldet die Outbox `needs_attention`, statt den Auftrag
automatisch noch einmal auszufuehren. Ein manueller `resume` ist weiterhin
ein eigener Engine-Vorgang, nicht Teil der Wake-CLI. Eine Outbox-Zeile ist
kein externer Versandbeleg und kein Ersatz fuer den vorhandenen Run-Nachweis.
Delivery-Adapter, Aufbewahrung/Rotation, Live-Trigger, Kalenderregeln
und automatisches Fortsetzen nach Freigabe bleiben vor einem Produktiveinsatz
separat abzusichern. Es wurden keine vorhandenen Packs oder Jobs umgestellt.
