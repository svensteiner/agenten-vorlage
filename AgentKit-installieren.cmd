@echo off
setlocal
set "NoDefaultCurrentDirectoryInExePath=1"
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -File "%~dp0installieren.ps1"
set "result=%errorlevel%"
if errorlevel 1 echo Installation fehlgeschlagen. Bitte den vollstaendigen Quellordner und die Hinweise oben pruefen.
pause
exit /b %result%
