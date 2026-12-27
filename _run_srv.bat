@echo off
rem ============================================================
rem  Developer X / Shadow Hosting - panel launcher (24/7, hidden)
rem  Pythonw diye app.py chole, tai console window dekha jay na.
rem  Task Scheduler / Startup theke _run_srv_hidden.vbs use koro.
rem ============================================================
cd /d "%~dp0"

rem --- double-start guard: port 15029 busy thakle ar start korbo na ---
netstat -ano | findstr ":15029" | findstr "LISTENING" >nul 2>&1
if %errorlevel%==0 exit /b 0

set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1
set PYTHONUNBUFFERED=1

rem --- admin key: /remove_all /ban_user /logout_all /setuser /hash_passwords ?key=... lage ---
set ADMIN_SECRET_KEY=DevX-Bnj4qT9mWx2LpRs7YcK1vZhE

set PYW=pythonw
where pythonw >nul 2>&1 || set PYW=python
start "" /b "%PYW%" app.py > server.log 2>&1
