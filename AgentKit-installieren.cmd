@echo off
rem Double-click to install or update AgentKit. Fetches installieren.ps1 from GitHub and runs it.
rem TLS 1.2 is switched on first: older Windows PowerShell versions cannot reach GitHub without it.
powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12; irm https://raw.githubusercontent.com/svensteiner/agenten-vorlage/main/installieren.ps1 | iex"
if errorlevel 1 echo Die Installation konnte nicht geladen werden. Bitte die Internetverbindung pruefen und diese Datei erneut doppelklicken.
pause
