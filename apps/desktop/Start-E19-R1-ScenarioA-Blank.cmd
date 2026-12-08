@echo off
setlocal
chcp 65001 >nul
set "PY=%~dp0.venv\Scripts\pythonw.exe"
set "APP=%~dp0tools\start_e19_r1_scenario_a.py"
set "WB=%TEMP%\followme-e19r1-acceptance\A-家庭开支-真空白.xlsx"
if not exist "%PY%" (echo [FollowMe] 解释器不存在: "%PY%" & pause & exit /b 1)
if not exist "%APP%" (echo [FollowMe] 入口脚本不存在: "%APP%" & pause & exit /b 1)
if not exist "%WB%" (echo [FollowMe] 合成工作簿不存在: "%WB%" & pause & exit /b 1)
"%PY%" "%APP%" --source "%WB%" --sheet "Sheet1" %*
endlocal
