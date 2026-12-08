@echo off
setlocal
cd /d "%~dp0"
if not exist "..\..\..\FollowMe\.venv\Scripts\python.exe" goto missing
"..\..\..\FollowMe\.venv\Scripts\python.exe" -I -B tools\setup_local_environment.py
set "followmeSetupExit=%errorlevel%"
pause
exit /b %followmeSetupExit%
:missing
echo Prepared local Python environment missing. See NEW-MACHINE.md.
pause
exit /b 2
