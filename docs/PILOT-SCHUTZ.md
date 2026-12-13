# BMD-Pilot: Vorschläge prüfen, nichts buchen

**Auftrag:** Genau eine bereits erstellte BMD-CSV eines Mandanten formal prüfen. Keine Buchung,
kein BMD-Zugang, keine Zahlung, keine E-Mail, kein KI-Aufruf. Die fachliche Prüfung verantwortet
die Buchhaltung. Im Modellbetrieb bleibt OpenWorker die Laufzeit; dieses Repo ist kein Ersatz dafür.

## Lokal mit Musterfällen testen

1. Einen separaten, lokalen Ordner je Mandant und Umgebung anlegen, darunter `eingang`.
   Der Betreiber beschränkt die Rechte auf den zuständigen Personenkreis. Keine Uploads durch
   fremde Prozesse, keine Netzfreigabe, kein Unterordner einer KI-Arbeitsfläche. Nur der menschliche
   Operator verwendet `agentkit pilot entscheiden`; dieser Befehl ist kein Agentenwerkzeug.
2. Die vorgeschlagene CSV nach `eingang/vorschlag.csv` kopieren. Dann:

   ```powershell
   agentkit pilot erfassen --ordner "C:\Pilot\Musterfirma" --mandant muster vorschlag.csv
   ```

3. Bei `gesperrt` korrigieren, nicht importieren. Zeilen und Anzahl der formalen Fehler werden
   gemeldet. `agentkit bmd-pruefen` zeigt dem Menschen bei Bedarf Detailfehler lokal an
   (diese können Belegangaben enthalten). Bei `wartet_auf_mensch` Originalbeleg, Kontierung,
   Steuercode, Währung und abgebildete Leistung prüfen. Die formale Prüfung ist kein Beweis,
   dass die vorgeschlagenen Konten oder Steuerregeln zum Geschäftsvorfall passen.
4. Eine Entscheidung zur **exakt vorgelegten Datei** dokumentieren:

   ```powershell
   agentkit pilot entscheiden --ordner "C:\Pilot\Musterfirma" --mandant muster vorschlag.csv --fall "<case_id>" --sha256 "<digest>" --pruefer buchhaltung-1 --entscheidung geprueft
   ```

   Alternativ `abgelehnt`. Die Entscheidung speichert keine BMD-Freigabe und startet keinen Import.
   Änderungen der CSV erfordern erneute Erfassung und Prüfung. Identische Bytes werden je
   Prüfregelversion nur einmal erfasst; das ist kein Ersatz für die Dublettenprüfung im ERP.

**Technik:** SQLite speichert Status, Fall-ID, Prüfsumme, Regelversion, Anzahl Zeilen/Fehler,
Zeitpunkte und eine interne Prüferkennung, keine Belege oder Buchungstexte. Nach einem Neustart
bleibt der Fall erhalten. Der Mandantenname wird beim ersten Erfassen fest gebunden;
das ist keine Benutzeranmeldung. Die Datenbank ist kein unveränderliches Audit-Log. Ordnerrechte
müssen die eigentliche Grenze bilden. Wer denselben OS-Zugang zur Datenbank und zur Datei hat,
kann sie verändern; die CLI beweist keine Identität und ersetzt kein Vier-Augen-Prinzip.

**Stopp und Wiederanlauf:** Datei `STOP` im Pilotordner anlegen. Neue Erfassungen und
Prüfentscheidungen verweigern den Start. Das bricht keine bereits laufenden Transaktionen ab und
entzieht keine außerhalb des Piloten vergebenen Rechte. Originaldatei und Datenbank nach
betrieblicher Freigabe und im Stillstand gesichert kopieren. Wiederanlauf erst nach Prüfung;
`STOP` entfernen, identische CSV erneut erfassen und gespeicherten Stand vergleichen.

## Was vor einem produktiven Rollout noch geprüft werden muss

| Bereich | Im Pilot vorhanden | Erst mit echter Betriebsumgebung nachweisbar |
|---|---|---|
| Auftrag und Entscheidung | Formaler Prüfauftrag, Sperre oder explizite menschliche Übergabe, keine externen Schreibwerkzeuge | Prüf-SLA, Vier-Augen-Schwellen, Verantwortliche, Kundentransparenz |
| Daten und Berechtigungen | MCP-Ordnerpflicht, Parametertypen, Link- und Pfadprüfung, maskiertes Register ohne Rohbelege | OS-/VPC-Isolation, Identitäten, Tenant-/Zeilensicherheit, Vault, Egress, Datenklassen, Löschfristen |
| Betrieb und Wiederholungen | Lokales, transaktionales Register für dieselbe CSV, begrenzte Eingabegröße, Stopp vor neuer Arbeit | Serverdienst, Queue und Dead Letters, Datenfrische und Backfill, Last-/Failovertests, Rollback und Restore |
| Modell und Wirtschaftlichkeit | Kein Modell im BMD-Prüfpilot; synthetische Modelltests mit Lauf-/Ausgabelimits | Eval-Schwellen je Sprache/Risiko, anonymisierte reale Fälle, Drift, Gateway mit hartem Euro-Limit |
| Nachvollziehbarkeit und Governance | Versionierte Regeln und automatische Tests; lokale Zustandsbelege | Manipulationssichere Auditablage, Service-Owner, Freigaben, Datenschutzverträge, Risiko- und Betriebsreview |

Die Pfadprüfung im MCP schützt diese Werkzeuge, **nicht** OpenWorker, andere Plugins oder den
Host. Keine Agenten-Shell, fremde Connectoren oder reale Daten im selben Pilotkonto. Vor
produktiver Nutzung mit Echtdaten die OS-Rechte, Aufbewahrung und Trennung der Umgebungen
tatsächlich einrichten und negativ testen. ERP-Schreibzugriff bleibt bis zu einer gesonderten
Freigabe ausgeschlossen.

## Wiederherstellung vor einem Pilotwechsel

1. Im eigenen Pilotordner STOP anlegen und alle bereits laufenden Aufträge beenden. Im Stillstand den vollständigen Ordner mit Register, Eingang und STOP an ein zugriffsgeschütztes Sicherungsziel kopieren.
2. In einem getrennten lokalen Ordner wiederherstellen und die Zugriffsrechte neu prüfen. Prüfsummen mit der gesicherten Fassung abgleichen. Mit STOP muss eine neue Erfassung scheitern.
3. Das SQLite-Register mit PRAGMA integrity_check auf Integrität prüfen. Erst nach fachlicher Zustimmung die Sperrdatei der Kopie entfernen. Eine bekannte Datei erneut erfassen und Fall-ID, Digest, Status und Mandant abgleichen. Eine abgelehnte Datei muss abgelehnt bleiben.
4. Bei einer Abweichung die Kopie sperren, Fehler dokumentieren und den Originalstand unverändert lassen. Niemals zwei freigegebene Kopien parallel betreiben.

Der Test `python -m unittest tests.test_pilot.PilotTests.test_offline_backup_restore_keeps_decision_scope_and_stop` prüft diesen Ablauf mit synthetischen Daten in temporären Ordnern. Er belegt keine Wiederanlaufzeit beim Kunden.

## Parallelbetrieb und Wiederanlauf nachstellen

`python -m scripts.pruefe_betrieb --prozesse` im AgentKit-Checkout startet acht Prozesse. Sie reichen 100 synthetische Dateien je dreimal ein. Die Prüfung erwartet genau 100 Fälle und 200 erkannte Wiederholungen. Zusammen mit zwei Kontrollfällen muss das wiederhergestellte Register 102 Einträge enthalten. Nach der Kopie vergleicht der Test die Prüfsummen, prüft die Integrität von SQLite, die Mandantenbindung, die STOP-Datei und die Ablehnung nach einem echten Prozesswechsel. Alle Dateien liegen in einem neuen temporären Ordner. Der Aufruf ohne `--prozesse` prüft denselben Ablauf mit acht Threads.

Mit `--oktober <Pfad-zur-buchungen.csv>` lässt sich die Datei aus dem synthetischen Modellfall `bmd-buchungsvorschlag/oktober` statt der Musterrechnung M-288 verwenden. Dafür ausschließlich diese Testausgabe einsetzen. Die Prüfung arbeitet mit einer Kopie und führt keinen Import aus. Die Messwerte gelten nur auf dem geprüften Rechner. Sie begründen keine garantierte Kapazität für einen Kundenbetrieb.

## Parallele Erfassung

Für mehrere lokale Prüfer steht im aktualisierten Windows-Paket `.\AgentKit.cmd stapel-erfassen --ordner "C:\Pilot\Musterfirma" --mandant muster vorschlag.csv` zur Verfügung. Pro Aufruf wird genau eine Datei unter `eingang` geprüft. Der Befehl für Einzelprüfungen `pilot erfassen` bleibt unverändert.

Nur bei einer vorübergehenden Schreibsperre des Registers versucht die Stapelerfassung den idempotenten Eintrag höchstens zweimal erneut. Sie kontrolliert vor jedem neuen Versuch die STOP-Datei und die Eingabedatei. Ein Wechsel des Inhalts zwischen Versuchen, ein voller Datenträger oder eine anhaltende Sperre beendet den Lauf. Eine menschliche Entscheidung wird nie wiederholt. Bei Abbruch Register und Eingabedatei vor dem Wiederanlauf prüfen.
