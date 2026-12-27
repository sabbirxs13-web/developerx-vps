@echo off
rem Shadow Hosting - Task Scheduler setup (HIDDEN launcher)
rem Usage: _create_task.bat HH:mm  (one-time start time)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0_create_task.ps1" -StartTime %1
