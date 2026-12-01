@echo off
title INFOLAN AGENT OFFLINE INSTALL

cd /d "%~dp0\.." || exit /b 1

py -3.14 -m pip install --no-index --find-links "Offline\wheels" psutil requests nvidia-ml-py
if errorlevel 1 (
    echo ERROR: Offline install failed. Python 3.14 x64 is required for the bundled wheels.
    pause
    exit /b 1
)

echo.
echo DONE
pause
