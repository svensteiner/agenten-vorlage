@echo off
chcp 65001 >nul 2>&1
title Agenten-Vorlage — Einrichtung

echo.
echo  ╔══════════════════════════════════════════════╗
echo  ║   Agenten-Vorlage — Einrichtungs-Assistent  ║
echo  ║   Dieser Assistent richtet alles ein.        ║
echo  ╚══════════════════════════════════════════════╝
echo.

:: ── Python prüfen ──────────────────────────────────────────────────────────
python --version >nul 2>&1
if errorlevel 1 (
    echo  [FEHLER] Python ist nicht installiert.
    echo.
    echo  Bitte installiere Python von: https://www.python.org/downloads/
    echo  Wichtig: Haken setzen bei "Add Python to PATH"
    echo.
    echo  Danach diese Datei nochmal doppelklicken.
    echo.
    pause
    exit /b 1
)

for /f "tokens=*" %%v in ('python --version 2^>^&1') do set PY_VER=%%v
echo  [OK] %PY_VER% gefunden
echo.

:: ── Abhängigkeiten installieren ────────────────────────────────────────────
echo  Installiere Abhängigkeiten (dauert ca. 30 Sekunden)...
python -m pip install -r requirements.txt -q --disable-pip-version-check
if errorlevel 1 (
    echo  [FEHLER] Installation fehlgeschlagen.
    echo  Bitte Internet-Verbindung prüfen und nochmal versuchen.
    pause
    exit /b 1
)
echo  [OK] Alle Pakete installiert
echo.

:: ── Setup-Wizard starten ───────────────────────────────────────────────────
echo  Starte Einrichtungs-Assistent...
echo.
python setup_wizard.py
if errorlevel 1 (
    echo.
    echo  [FEHLER] Einrichtung nicht abgeschlossen.
    echo  Bitte Fehlermeldung oben lesen und EINRICHTEN.bat nochmal starten.
    echo.
    pause
    exit /b 1
)

echo.
echo  ╔══════════════════════════════════════════════╗
echo  ║   Einrichtung abgeschlossen!                 ║
echo  ║                                              ║
echo  ║   Zum Starten: STARTEN.bat doppelklicken    ║
echo  ╚══════════════════════════════════════════════╝
echo.
pause
