@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" goto missing
".venv\Scripts\python.exe" -I -B tools\check_environment.py
if errorlevel 1 goto missing
if /I "%~1"=="--check" (
  echo FollowMe Excel DEMO environment ready. No workbook was read.
  exit /b 0
)
if "%~1"=="" (
  start "" ".venv\Scripts\pythonw.exe" -I -B tools\start_desktop.py --backend excel-demo --workbook "%~dp0outputs\followme-excel-demo-20261120\FollowMe-Demo.xlsx"
) else (
  start "" ".venv\Scripts\pythonw.exe" -I -B tools\start_desktop.py --backend excel-demo %*
)
exit /b 0
:missing
echo FollowMe Excel DEMO environment is not ready. See NEW-MACHINE.md.
echo New computers: from the repository root, run Install-FollowMe.cmd --download or --wheelhouse PATH.
echo Setup-Local-Env.cmd is only for the original machine. See EXCEL-DEMO-GUIDE.md after setup.
if /I "%~1"=="--check" exit /b 2
pause
exit /b 2
