@echo off
setlocal
cd /d "%~dp0Source"
if errorlevel 1 goto fail
py -3 launch.py
if errorlevel 1 goto fail
exit /b 0
:fail
echo AOD Balancer could not start. Review the message above.
pause
exit /b 1
