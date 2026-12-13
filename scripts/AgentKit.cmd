@echo off
setlocal
set "NoDefaultCurrentDirectoryInExePath=1"
py.exe -3 -I -c "import sys; sys.exit(not ((3,11) <= sys.version_info < (3,15) and sys.maxsize > 2**32))" >nul 2>nul
if errorlevel 1 goto python
py.exe -3 -I -X utf8 "%~dp0windows_start.py" %*
exit /b %errorlevel%
:python
python.exe -I -X utf8 "%~dp0windows_start.py" %*
exit /b %errorlevel%
