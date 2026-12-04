@echo off
setlocal
title WB imagej - do not close this window
cd /d "%~dp0"

set "BUNDLED="
call :findpy
if defined PY goto havepy

echo.
echo  [1/3] Python not found on this PC.
echo        Downloading and installing Python 3.12 automatically ...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install_python.ps1"
call :findpy
if defined PY goto havepy

echo.
echo  [ERROR] Could not set up Python automatically.
echo          Please install Python 3.10 or newer from:
echo            https://www.python.org/downloads/windows/
echo          Tick "Add python.exe to PATH" during setup, then run again.
echo.
pause
exit /b 1

:havepy
if defined BUNDLED goto deps
if exist "%~dp0.venv\Scripts\python.exe" goto deps

echo  [2/3] Creating local environment ^(first run only, please wait^) ...
"%PY%" %PYARG% -m venv "%~dp0.venv"
if not exist "%~dp0.venv\Scripts\python.exe" goto deps
set "PY=%~dp0.venv\Scripts\python.exe"

:deps
"%PY%" %PYARG% -c "import numpy, scipy, PIL, openpyxl" >nul 2>nul
if not errorlevel 1 goto launch
if defined BUNDLED goto bundledfail
echo  [3/3] Installing dependencies ^(needs internet^) ...
"%PY%" %PYARG% -m pip install --disable-pip-version-check -r "%~dp0requirements.txt"
"%PY%" %PYARG% -c "import numpy, scipy, PIL, openpyxl" >nul 2>nul
if errorlevel 1 goto depsfail

:launch
echo  Python: %PY% %PYARG%
if not "%~1"=="" goto args
"%PY%" %PYARG% -c "import tkinter" >nul 2>nul
if errorlevel 1 goto noweb2
echo  Starting window ...
"%PY%" %PYARG% -m wb_imagej.gui
if errorlevel 1 pause
goto eof

:noweb2
echo  [note] This build has no Tk GUI, starting the browser version instead ...
"%PY%" %PYARG% -m wb_imagej.web
if errorlevel 1 pause
goto eof

:args
"%PY%" %PYARG% -m wb_imagej %*
if errorlevel 1 pause
goto eof

:depsfail
echo.
echo  [ERROR] Dependencies failed to install.
echo          Check your network / proxy, or run manually:
echo            "%PY%" %PYARG% -m pip install -r "%~dp0requirements.txt"
echo.
pause
exit /b 1

:bundledfail
echo.
echo  [ERROR] The bundled Python runtime could not load its libraries.
echo          Usually caused by an incomplete unzip or antivirus blocking files.
echo          Please re-extract the whole zip to a local folder (e.g. D:\WB) and try again.
echo.
pause
exit /b 1

:findpy
set "PY="
set "PYARG="
if exist "%~dp0runtime\python.exe" set "PY=%~dp0runtime\python.exe"
if defined PY set "BUNDLED=1"
if defined PY goto :eof
if defined WB_PY if exist "%WB_PY%" set "PY=%WB_PY%"
if defined PY goto :eof
if exist "%~dp0.venv\Scripts\python.exe" set "PY=%~dp0.venv\Scripts\python.exe"
if defined PY goto :eof
py -3 -c "import sys" >nul 2>nul
if not errorlevel 1 set "PY=py"
if defined PY set "PYARG=-3"
if defined PY goto :eof
python -c "import sys" >nul 2>nul
if not errorlevel 1 set "PY=python"
if defined PY goto :eof
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do if exist "%%D\python.exe" set "PY=%%D\python.exe"
if defined PY goto :eof
for /d %%D in ("C:\Program Files\Python3*") do if exist "%%D\python.exe" set "PY=%%D\python.exe"
goto :eof

:eof
