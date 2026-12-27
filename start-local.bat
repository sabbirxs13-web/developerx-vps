@echo off
title Developer X VPS Panel - Local Server
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1
set PYTHONUNBUFFERED=1

python --version >nul 2>&1
if errorlevel 1 (
    echo.
    echo [X] Python paini. python.org theke Python 3.10+ install koro
    echo     ^(installer-e "Add Python to PATH" tick korte bhulo na^)
    echo.
    pause
    exit /b 1
)

python -c "import flask, requests, pytz" >nul 2>&1
if errorlevel 1 (
    echo Requirements install hocche...
    python -m pip install -r requirements.txt
)

echo.
echo   URL  : http://localhost:15029
echo   Login: root / root   ^(first login-ei password hash hoye jabe - pore change koro^)
echo   Bondho korte: ei window-te Ctrl+C
echo.
start "" http://localhost:15029
python app.py
pause
