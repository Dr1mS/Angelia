@echo off
rem Double-click to start the relay, and leave this window open while you play.
rem With a launcher other than Tequila, drag the folder where VISE is installed onto
rem this file the first time. It is remembered.
title Angelia
cd /d "%~dp0"
set "PYTHON="
for %%P in ("py -3" "python") do if not defined PYTHON %%~P -c "import sys; sys.exit(sys.version_info < (3, 8))" >nul 2>&1 && set "PYTHON=%%~P"
if defined PYTHON (
    %PYTHON% relay\relay.py %*
) else (
    echo Python 3.8 or later was not found. Install it from https://www.python.org/downloads/
)
echo.
echo The relay has stopped. You can close this window.
pause >nul
