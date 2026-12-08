@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" goto missing
".venv\Scripts\python.exe" -I -B tools\start_desktop.py --check
if errorlevel 1 goto broken
if /I "%~1"=="--check" (
  echo FollowMe DEMO environment ready.
  exit /b 0
)
start "" ".venv\Scripts\pythonw.exe" -I -B tools\start_desktop.py --backend demo
if errorlevel 1 goto broken
exit /b 0
:missing
echo FollowMe DEMO: local Python environment is missing.
echo New computers: from the repository root, run Install-FollowMe.cmd --download or --wheelhouse PATH.
echo See NEW-MACHINE.md. Setup-Local-Env.cmd is only for the original machine.
goto failed
:broken
echo FollowMe DEMO: environment check or startup failed.
echo See NEW-MACHINE.md for environment recovery and DEMO-GUIDE.md for demo diagnostics.
:failed
if /I "%~1"=="--check" exit /b 2
pause
exit /b 2
