@echo off
rem Run with a console window to see error messages (troubleshooting)
cd /d "%~dp0"
"%~dp0python\python.exe" "%~dp0app\main.py" %*
echo.
echo Error log: settings\error.log (or %%APPDATA%%\LargeMicrographEditor\error.log)
pause
