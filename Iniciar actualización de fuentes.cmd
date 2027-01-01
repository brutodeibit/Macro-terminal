@echo off
setlocal
set "monitorRoot=%~dp0"
if exist "%~dp0.worktrees\finish-20261201\v7_tradytics_private.py" set "monitorRoot=%~dp0.worktrees\finish-20261201\"
cd /d "%monitorRoot%"
python -c "import requests, bs4, lxml, openpyxl, zoneinfo" >nul 2>&1
if not errorlevel 1 (
  set "monitorPython=python"
  goto ready
)
if exist "%~dp0.venv\Scripts\python.exe" (
  "%~dp0.venv\Scripts\python.exe" -c "import requests, bs4, lxml, openpyxl, zoneinfo" >nul 2>&1
  if not errorlevel 1 (
    set "monitorPython=%~dp0.venv\Scripts\python.exe"
    goto ready
  )
)
echo No se encuentra Python con las dependencias del monitor.
pause
exit /b 1
:ready
echo Macro Monitor local: http://127.0.0.1:8766/
echo Codigo activo: %monitorRoot%
"%monitorPython%" scripts\source_refresh_server.py --automatic
endlocal
