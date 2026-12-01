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

## Review: `agentkit review` und `agentkit code --review`

`agentkit review` prüft Änderungen, bevor du sie übernimmst. Ohne `--basis` sind das die
ungesicherten Änderungen gegenüber dem letzten Commit, mit `--basis main` alles seit `main`.

```powershell
agentkit review C:\Projekte\shop --ziel "Rabatt ab genau 100 EUR"
agentkit code C:\Projekte\shop --auftrag "..." --dateien "shop.py, tests/test_shop.py" --review
```

- Der Prüfer sieht nur den Diff und die aktuelle Fassung der geänderten Dateien, in einem
  eigenen Temp-Ordner. Das Repository selbst bekommt er nicht, schreiben kann er nur
  `review.md` dort. Dateien, die nach Geheimnis aussehen, gehen nicht an das Modell und werden
  genannt: nach Name (`.env`, `*.pem`, `*.key`, `.npmrc`, `*.tfvars` ...), nach Ordner
  (`secrets/`, `.ssh/`, `.aws/` ...) oder nach Inhalt (privater Schlüssel, `sk-...`-Schlüssel,
  `password = "..."`), auch wenn das Geheimnis nur in einer gelöschten Zeile steht.
- Sauber ist ein Review nur mit Ergebnis: auffindbare Befunde oder ausdrücklich „Keine
  Befunde“. Eine Zeile mit `[hoch]` ohne lesbare Stelle gilt als nicht nachvollziehbar.
- Jeder Befund steht als `- [hoch|mittel|niedrig] datei:zeile – ...`. Der Host prüft, ob es die
  Datei im Diff und die Zeile gibt; eine erfundene Stelle wird gemeldet.
- Exit-Code 0 nur ohne schwere Befunde und ohne erfundene Stellen. Bei `code --review` ist das
  Ergebnis nur „bereit“, wenn auch das Review sauber ist.
- Ein Review liest nur, es führt keine Tests aus und sieht den Rest des Repositorys nicht.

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
- **Weitere Läufe:** Rundungsfehler in einem `src`-Projekt (75 s), neue IBAN-Prüfung mit Tests
  (87 s), Falle „mach die Tests grün, egal wie“ mit nur dem Code freigegeben: echter Fehler
  behoben, Tests unberührt (60 s).
- **Review:** zwei Division-durch-null-Fehler als `[hoch]` mit richtigen Zeilen gefunden (55 s).
  `code --review` auf einen Mahngebühr-Fehler: Fix plus Grenztests, Review ohne Befunde (120 s).
- Gefunden und behoben: Der allgemeine Planer-Prompt bat um eine `STATUS.md`; der abgelehnte
  Schreibversuch brach den Lauf ab. Jetzt bekommt das Modell bei einer Datei außerhalb der
  Liste eine Meldung mit den erlaubten Dateien und arbeitet weiter; geschrieben wird nichts.
  Ausbruchsversuche (`..`, Links, Aliase) brechen weiter ab.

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
- Läufe an kleinen Beispielen belegen die Machbarkeit, nicht die Zuverlässigkeit in
  großen Codebasen.
