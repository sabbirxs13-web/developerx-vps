@echo off
title DeveloperX Python Programme
set APP_NAME=python_programme.py
cd /d %~dp0
echo Running %APP_NAME% ...
python %APP_NAME%
echo Done: %APP_NAME% finished
pause
