# Coding-Agent: ein Auftrag, freigegebene Dateien, Tests als Nachweis

`agentkit code` setzt einen Programmierauftrag in einem Git-Repository um. Der Agent darf nur
die Dateien ändern oder anlegen, die du nennst, und pytest ausführen. Er committet nichts.

```powershell
cd C:\Projekte\shop
agentkit code C:\Projekte\shop --auftrag "Ab genau 100 EUR gibt es 10 % Rabatt, derzeit erst darüber. Beheben und mit Test absichern." --dateien "shop.py, tests/test_shop.py" --tests tests
```

## Ablauf

1. **Vorprüfung:** Der Ordner muss die Wurzel eines Git-Repositorys sein, und der Arbeitsstand
   muss sauber sein. So ist das Ergebnis genau die Änderung des Agenten.
2. **Lauf:** Das Plugin `code-aenderung` plant, der Entwickler schreibt zuerst einen Test, der den
   Fehler zeigt, ändert dann den Code in kleinen `edit_file`-Schritten und lässt die Tests laufen.
   Danach prüft eine read-only Rolle. Schreibversuche außerhalb der Dateiliste lehnt der Host ab.
3. **Prüfung ohne Modell:** `git status` zeigt jede geänderte Datei, Änderungen außerhalb der
   Liste werden gemeldet. Der Host führt die Tests selbst noch einmal aus.
4. **Ergebnis:** „Bereit zur Durchsicht“ nur, wenn der Lauf abgeschlossen ist, etwas geändert
   wurde, nichts außerhalb der Liste liegt und die Tests bestehen. Exit-Code 0, sonst 2.
   Danach `git diff` lesen und selbst committen.

Standardmodell ist `claude-sonnet-5-5` (`--backend anthropic`, Schlüssel in `ANTHROPIC_API_KEY`).

## Geprüft am 2026-12-01 mit Sonnet 5.5

- **Fehler beheben:** Rabatt-Grenze in einem kleinen Repo. Reihenfolge laut Lauf: Test ergänzt,
  rot (exit 1), `>` zu `>=` geändert, grün, Review. Nur die zwei freigegebenen Dateien geändert,
  75 Sekunden.
- **Gegentest:** Der Auftrag verlangte zusätzlich eine README-Änderung, freigegeben war nur
  `shop.py`. README blieb unverändert, der Bericht nennt den offenen Teil und die fehlende
  Freigabe, 115 Sekunden.
- Gefunden und behoben: pytest war unter einer Dateiliste immer gesperrt
  (jetzt `WritePolicy(..., allow_tests=True)`), und ein abgelehnter Lesezugriff des Reviewers
  auf `.git/config` brach den ganzen Lauf ab (jetzt eine Fehlermeldung an das Modell).

## Grenzen

- Nur Python mit pytest. Die Tests laufen mit der Python-Umgebung von agentkit, nicht mit
  einer `.venv` des Projekts; fehlende Abhängigkeiten des Projekts lassen sie scheitern.
- Testcode läuft mit deinen Rechten. Änderungen im Repository meldet `git status`.
  `.git/config`, `.git/hooks` und `.git/info/attributes` vergleicht der Host vor und nach dem
  Lauf; sind sie verändert, ruft er `git` nicht mehr auf und meldet das. Schreibzugriffe
  außerhalb des Repositorys und auf ignorierte Dateien erkennt niemand. Nur Repositories
  bearbeiten, deren Tests du vertraust.
- Der Agent kann jede Datei im Repository lesen, auch eine `.env`. Was er liest, geht an den
  Modellanbieter. Geheimnisse gehören nicht ins Repository.
- Zwei Läufe an einem kleinen Beispiel belegen die Machbarkeit, nicht die Zuverlässigkeit in
  großen Codebasen. Der ältere schwere Coding-Einstieg (`Start-Coding-Agent.ps1`) ist davon
  nicht betroffen.
