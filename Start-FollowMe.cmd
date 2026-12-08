@echo off
setlocal
if exist "%USERPROFILE%\.followme\server.env" (
    call "%~dp0apps\desktop\Start-AI-Task.cmd" %*
) else (
    call "%~dp0apps\desktop\Start-Local-Task.cmd" %*
)
exit /b %errorlevel%
