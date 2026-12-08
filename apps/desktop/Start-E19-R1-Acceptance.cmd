@echo off
setlocal
"%~dp0.venv\Scripts\pythonw.exe" "%~dp0tools\start_e19_r1_acceptance.py" --new-batch
endlocal