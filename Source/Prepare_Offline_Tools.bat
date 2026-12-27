@echo off
cd /d "%~dp0"
py -3 prepare_bundle.py
if errorlevel 1 pause
