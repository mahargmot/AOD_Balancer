@echo off
setlocal
cd /d "%~dp0"
echo Building AOD Balance Editor V6.4 for Windows x64...
echo This creates an isolated build environment and downloads PyInstaller plus official utilities and their portable runtime at BUILD time.
echo It does not touch the game or your existing editor.
py -3.13 -c "import sys,struct; assert struct.calcsize('P') == 8" >nul 2>&1
if not errorlevel 1 (set "PYVER=-3.13"&goto found)
py -3.12 -c "import sys,struct; assert struct.calcsize('P') == 8" >nul 2>&1
if not errorlevel 1 (set "PYVER=-3.12"&goto found)
py -3.11 -c "import sys,struct; assert struct.calcsize('P') == 8" >nul 2>&1
if not errorlevel 1 (set "PYVER=-3.11"&goto found)
echo Install an x64 Python 3.13 or 3.12 from https://www.python.org/downloads/windows/
echo The supported build versions are 3.11, 3.12 and 3.13. End users do not need Python.
goto fail
:found
py %PYVER% -m venv ".build-venv" || goto fail
".build-venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements-build.txt || goto fail
".build-venv\Scripts\python.exe" test_release.py || goto fail
".build-venv\Scripts\python.exe" test_links.py || goto fail
".build-venv\Scripts\python.exe" test_roster.py || goto fail
".build-venv\Scripts\python.exe" test_catalog.py || goto fail
".build-venv\Scripts\python.exe" test_inline.py || goto fail
".build-venv\Scripts\python.exe" test_roster_groups.py || goto fail
".build-venv\Scripts\python.exe" prepare_bundle.py || goto fail
".build-venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onefile --windowed --name AOD_Balance_Editor --add-data "data;data" --add-data "Bundle/payload.zip;Bundle" --add-data "THIRD_PARTY_NOTICES.txt;." launch.py || goto fail
if not exist "dist\AOD_Balance_Editor.exe" goto fail
echo.
echo SUCCESS: "%CD%\dist\AOD_Balance_Editor.exe"
echo Test on a Windows PC before distributing.
pause
exit /b 0
:fail
echo.
echo Build did not finish. Read the error above; no game files were changed.
pause
exit /b 1
