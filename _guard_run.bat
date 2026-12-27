@echo off
rem ==============================================================
rem  Developer X - self-healing panel guard (every 1 minute)
rem  Panel offline thakle abar chalu korbe; log -> logs\guard.log
rem ==============================================================
cd /d "%~dp0"
netstat -ano | findstr ":15029 " | findstr "LISTENING" >nul 2>&1
if %errorlevel%==0 exit /b 0

if not exist logs mkdir logs
echo [%date% %time%] panel down -^> starting >> logs\guard.log
call "%~dp0_run_srv.bat"
exit /b 0
