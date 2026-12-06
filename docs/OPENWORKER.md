# Finanzanalyse in OpenWorker

[OpenWorker](https://github.com/andrewyng/openworker) (MIT) ist eine Desktop-App für
KI-Mitarbeiter: Modellwahl, Freigaben, Audit-Protokoll, Sandbox, Anbindungen. AgentKit
liefert dafür den Spezialisten: den Coworker **Finanzanalyse**.

Die Arbeitsteilung bleibt wie bei `agentkit finanzanalyse`:

- Das Programm rechnet alle Kennzahlen und die URG-Prüfung (Werkzeug `kennzahlen_berechnen`).
- Das Modell schreibt nur das Memo, und zwar ausschließlich über `memo_schreiben`. Datei-,
  Shell- und Git-Werkzeuge bekommt der Coworker nicht.
- `memo_schreiben` prüft jede Zahl gegen die Daten und meldet unbelegte Zahlen oder interne
  Begriffe zurück; der Coworker korrigiert, bis die Prüfung besteht (höchstens drei Versuche).

## Einrichten

1. AgentKit installieren (einmalig, im Repository):

   ```powershell
   cd C:\Users\botrunner\projects\werkzeuge\agenten-vorlage
   python -m pip install -e .
   ```

2. Persona-Paket erzeugen und den Werkzeug-Server in OpenWorkers `mcp.json` eintragen
   (`%APPDATA%\coworker\mcp.json`; andere Einträge bleiben erhalten). `--wurzel` erlaubt nur
   Mandantenordner unterhalb dieses Ordners:

   ```powershell
   python -m agentkit openworker --ziel C:\Users\botrunner\openworker-persona --mcp-eintragen --wurzel C:\Mandanten
   ```

3. In OpenWorker das Paket aus dem Ordner `C:\Users\botrunner\openworker-persona\finanzanalyse`
   installieren und freigeben. Eine Sitzung mit dem Mandantenordner starten, der `zahlen.csv`
   (Format: [FINANZANALYSE.md](FINANZANALYSE.md)) und optional `hinweise.md` enthält.

Der Server fragt vor jedem Aufruf nach Freigabe (`requires_approval: true`), solange
OpenWorker nicht im Auto-Modus läuft.

## Aus dem Quellstand starten (Entwicklerrechner)

Liegt OpenWorker als Checkout neben diesem Repository (`..\openworker`, mit `.venv` und
`surfaces\gui\node_modules`), startet ein Befehl Server, Oberfläche und Browser; Persona-Paket
und MCP-Eintrag werden dabei jedes Mal aktualisiert:

```powershell
powershell -ExecutionPolicy Bypass -File C:\Users\botrunner\projects\werkzeuge\agenten-vorlage\Start-OpenWorker.ps1
```

Der MCP-Eintrag setzt `PYTHONPATH` auf diese AgentKit-Kopie. Sonst würde eine ältere, im
selben Python installierte AgentKit-Version geladen, der der Server fehlt.

## Ohne Oberfläche (Abnahme, Stapelbetrieb)

```powershell
openworker run --workspace "C:\Mandanten\Musterbau GmbH" --coworker finanzanalyse --model anthropic:claude-sonnet-5-5 --approval-mode bypass-approvals --auto-answer --no-web-tools --mcp --prompt "Erstelle das Memo zum Jahresabschluss 2026 für die Musterbau GmbH."
```

Abnahmelauf am 2026-12-06 (OpenWorker 83dc779, Claude Sonnet 5.5, Musterbau-Daten): 43 s,
3 Werkzeugaufrufe; der erste Memo-Entwurf fiel durch (Rückgänge ohne Minus), der zweite
bestand. Geschrieben wurde nur der neue Ergebnisordner unter `Analyse\`.

## Der Server allein

`python -m agentkit.finanz_mcp` spricht MCP über stdin/stdout und funktioniert auch mit
anderen MCP-fähigen Programmen (Claude Desktop, Claude Code). Die Umgebungsvariable
`AGENTKIT_FINANZ_ROOT` begrenzt die erlaubten Mandantenordner.
