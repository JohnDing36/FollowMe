@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto missing
".venv\Scripts\python.exe" -I -B tools\configure_model_backend.py
pause
exit /b
:missing
echo Local environment missing. See README.md or NEW-MACHINE.md.
pause
exit /b 2
