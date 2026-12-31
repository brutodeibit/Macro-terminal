@echo off
setlocal
cd /d "%~dp0"
if exist ".worktrees\finish-20261201\v7_tradytics_credentials.py" cd /d ".worktrees\finish-20261201"
python v7_tradytics_credentials.py
pause
endlocal
