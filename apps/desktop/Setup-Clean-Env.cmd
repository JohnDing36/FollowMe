@echo off
setlocal
if /I "%~1"=="--check" if exist "%~dp0.venv\Scripts\python.exe" goto check
where py.exe >nul 2>nul
if errorlevel 1 goto missing
py.exe -3.11 -I -B "%~dp0tools\setup_clean_environment.py" %*
goto result
:check
"%~dp0.venv\Scripts\python.exe" -I -B "%~dp0tools\setup_clean_environment.py" %*
:result
set "followmeInstallExit=%errorlevel%"
if "%~1"=="" pause
exit /b %followmeInstallExit%
:missing
echo Windows x64 Python 3.11 and its py launcher are required. See NEW-MACHINE.md.
if "%~1"=="" pause
exit /b 2
