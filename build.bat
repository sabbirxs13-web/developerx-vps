@echo off
rem DeveloperX sample build.bat — Files theke Play dile Linux-e translate hoye cholbe
set APP=DeveloperX
echo Building %APP% ...
cd /d %~dp0
if exist mini_node_bot.js (
echo Node bot pawa geche, run korchi
node mini_node_bot.js
) else (
echo mini_node_bot.js nai
)
if errorlevel 1 goto failed
echo BUILD_BAT_PASS %APP%
goto done
:failed
echo BUILD_BAT_FAIL
exit /b 1
:done
pause
