@echo off
rem Double-click to install or update AgentKit. Fetches installieren.ps1 from GitHub and runs it.
powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://raw.githubusercontent.com/svensteiner/agenten-vorlage/main/installieren.ps1 | iex"
pause
