@echo off
rem Developer X - create the 1-minute self-healing guard task (HIDDEN)
rem The task runs wscript.exe + _guard_hidden.vbs, so no console window flashes every minute.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0_create_guard_task.ps1"
