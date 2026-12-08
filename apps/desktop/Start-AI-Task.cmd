@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" goto missing
".venv\Scripts\python.exe" -I -B tools\check_local_environment.py
if errorlevel 1 goto missing
if /I "%~1"=="--check" exit /b 0
start "" ".venv\Scripts\pythonw.exe" -I -B tools\start_local_task.py --with-model
if errorlevel 1 goto missing
exit /b 0
:missing
echo Local environment not ready. See NEW-MACHINE.md.
if /I "%~1"=="--check" exit /b 2
pause
exit /b 2
