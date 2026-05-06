@echo off
chcp 65001 >nul 2>&1
title Agenten-Vorlage

echo.
echo  Starte Agent...
echo  (Dieses Fenster offen lassen — Strg+C zum Stoppen)
echo.

:: Prüfen ob .env vorhanden
if not exist ".env" (
    echo  [FEHLER] Einrichtung nicht abgeschlossen.
    echo  Bitte zuerst EINRICHTEN.bat doppelklicken.
    echo.
    pause
    exit /b 1
)

python agent.py --loop

echo.
echo  Agent gestoppt.
pause
