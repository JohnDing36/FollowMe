@echo off
setlocal
call "%~dp0apps\desktop\Setup-Clean-Env.cmd" %*
exit /b %errorlevel%
