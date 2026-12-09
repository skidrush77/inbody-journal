@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if not errorlevel 1 goto use_py
python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if not errorlevel 1 goto use_python
echo Python 3.10 or newer was not found.
echo Install Python from https://www.python.org/downloads/windows/
echo Select "Add python.exe to PATH" if offered, then run this file again.
pause
exit /b 1

:use_py
py -3 "%~dp0inbody_export.py" %*
set "INBODY_EXPORT_EXIT=%ERRORLEVEL%"
goto finished

:use_python
python "%~dp0inbody_export.py" %*
set "INBODY_EXPORT_EXIT=%ERRORLEVEL%"

:finished
echo.
echo Results are in the exports folder next to this launcher.
echo If there is an error, share the error code or diagnostic.json.
pause
exit /b %INBODY_EXPORT_EXIT%
