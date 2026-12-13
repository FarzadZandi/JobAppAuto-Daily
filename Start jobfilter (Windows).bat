@echo off
setlocal
title jobfilter
cd /d "%~dp0"
rem Some PCs have a shortened PATH: make sure the Windows tools (where, powershell) are found.
set "PATH=%PATH%;%SystemRoot%\System32;%SystemRoot%\System32\WindowsPowerShell\v1.0"
if /i "%~1"=="--which-python" goto which_python
call :find_python
if not defined JFBOOT goto no_python
rem This project's own environment, outside OneDrive; another copy of the app keeps its own.
set "JFROOT=%LOCALAPPDATA%\JobAppAuto"
set "JFVENV=%JFROOT%\venv"
set "JFPY=%JFVENV%\Scripts\python.exe"
set "JFHASH=%JFVENV%\jobfilter_pyproject.sha256"
for /f %%H in ('powershell -NoProfile -Command "(Get-FileHash -Algorithm SHA256 -LiteralPath 'pyproject.toml').Hash"') do set "NEWHASH=%%H"
set "OLDHASH="
if exist "%JFHASH%" set /p OLDHASH=<"%JFHASH%"

if not exist "%JFPY%" set "JFFIRST=1"
if not exist "%JFPY%" goto install
if /i not "%OLDHASH%"=="%NEWHASH%" goto install
goto validate

:install
echo Preparing the jobfilter environment outside OneDrive. This may take a moment...
if not exist "%JFROOT%" mkdir "%JFROOT%"
rem An environment whose Python was removed or updated cannot be repaired: build it again.
if exist "%JFPY%" "%JFPY%" -c "import sys" >nul 2>nul
if exist "%JFPY%" if errorlevel 1 rmdir /s /q "%JFVENV%"
if not exist "%JFPY%" (
  if /i "%JFBOOT_KIND%"=="py" (
    py -%JFPYVER% -m venv "%JFVENV%"
  ) else (
    "%JFBOOT%" -m venv "%JFVENV%"
  )
)
if errorlevel 1 goto failed
"%JFPY%" -m pip install -e ".[dev]" --quiet --disable-pip-version-check
if errorlevel 1 goto failed
>"%JFHASH%" echo %NEWHASH%
if not defined JFFIRST "%JFPY%" -m jobfilter doctor --json "out\setup_status.json" >nul 2>nul

:validate
"%JFPY%" -c "import jobfilter" >nul 2>nul
if not errorlevel 1 goto ready
if defined JFTRIED goto failed
set "JFTRIED=1"
goto install

:ready
rem Remove only this project's obsolete environment, and only after the external one imports successfully.
if exist ".venv" powershell -NoProfile -Command "$project=(Resolve-Path -LiteralPath '.').Path; $old=(Resolve-Path -LiteralPath '.venv').Path; if ((Split-Path -Parent $old) -ne $project) { exit 9 }; Remove-Item -LiteralPath $old -Recurse -Force"
if errorlevel 1 goto failed

if defined JFFIRST (
  echo.
  echo First-start setup check:
  "%JFPY%" -m jobfilter doctor --json "out\setup_status.json"
  echo.
  echo Review the OK and MISSING lines above. You can run this check later with "Check setup (Windows).bat" or the app button.
  pause
)

if exist "%JFVENV%\Scripts\pythonw.exe" (
  start "" "%JFVENV%\Scripts\pythonw.exe" -m jobfilter.window
  exit /b 0
)
"%JFPY%" -m jobfilter app
if errorlevel 1 pause
exit /b %errorlevel%

:failed
echo.
echo The jobfilter environment could not be prepared. Nothing in the project was deleted.
pause
exit /b 1

:no_python
if not exist "out" mkdir "out"
>"out\setup_status.json" echo {"python_found": false, "os": "Windows", "checked_at": "%DATE% %TIME%"}
echo.
echo Python 3.11 or newer was not found.
echo.
echo What this computer has (paste these lines to Claude if you do have Python):
where py 2>nul
where python python3 2>nul
if exist "%LOCALAPPDATA%\Programs\Python" dir /b "%LOCALAPPDATA%\Programs\Python"
if exist "%LOCALAPPDATA%\Python" dir /b "%LOCALAPPDATA%\Python"
echo.
echo To install Python: https://www.python.org/downloads/windows/
echo Choose Python 3.12 or 3.13, run the installer and tick "Add python.exe to PATH".
echo Then double-click "Start jobfilter (Windows).bat" again.
pause
exit /b 1

:which_python
call :find_python
if not defined JFBOOT echo none
if not defined JFBOOT exit /b 1
if /i "%JFBOOT_KIND%"=="py" echo py -%JFPYVER%
if /i "%JFBOOT_KIND%"=="exe" echo %JFBOOT%
exit /b 0

:find_python
rem Finds Python 3.11 or newer. Versions with ready-made package files come first; any 3.11 or newer is accepted.
set "JFBOOT="
set "JFBOOT_KIND="
set "JFPYVER="
rem 1. The Python launcher (python.org installer, Python install manager).
where py >nul 2>nul
if errorlevel 1 goto find_path
for %%V in (3.13 3.12 3.11 3.14 3) do if not defined JFBOOT call :try_py %%V
if defined JFBOOT exit /b 0
:find_path
rem 2. Python on the PATH (python.org, Microsoft Store, conda, uv, scoop, winget).
for %%N in (python3.13 python3.12 python3.11 python3 python) do if not defined JFBOOT call :try_where %%N
if defined JFBOOT exit /b 0
rem 3. The usual install folders, also when Python is not on the PATH.
for %%V in (313 312 311 314) do if not defined JFBOOT call :try_python "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe"
for %%V in (313 312 311 314) do if not defined JFBOOT call :try_python "%ProgramFiles%\Python%%V\python.exe"
for %%V in (3.13 3.12 3.11 3.14) do if not defined JFBOOT call :try_python "%LOCALAPPDATA%\Python\pythoncore-%%V-64\python.exe"
for %%V in (3.13 3.12 3.11 3.14) do if not defined JFBOOT call :try_python "%LOCALAPPDATA%\Microsoft\WindowsApps\python%%V.exe"
for %%R in ("%USERPROFILE%\anaconda3" "%USERPROFILE%\miniconda3" "%ProgramData%\anaconda3" "%ProgramData%\miniconda3" "%LOCALAPPDATA%\anaconda3" "%LOCALAPPDATA%\miniconda3") do if not defined JFBOOT call :try_python "%%~R\python.exe"
if exist "%USERPROFILE%\.pyenv\pyenv-win\versions" for /d %%D in ("%USERPROFILE%\.pyenv\pyenv-win\versions\3.*") do if not defined JFBOOT call :try_python "%%~fD\python.exe"
exit /b 0

:try_py
py -%1 -c "import sys, venv, ensurepip; raise SystemExit(0 if sys.version_info >= (3,11) else 1)" >nul 2>nul
if errorlevel 1 exit /b 0
set "JFBOOT=py"
set "JFBOOT_KIND=py"
set "JFPYVER=%1"
exit /b 0

:try_where
for /f "delims=" %%P in ('where %1 2^>nul') do if not defined JFBOOT call :try_python "%%~fP"
exit /b 0

:try_python
rem A Microsoft Store placeholder without Python behind it fails this check without opening the Store.
if not exist "%~1" exit /b 0
"%~1" -c "import sys, venv, ensurepip; raise SystemExit(0 if sys.version_info >= (3,11) else 1)" >nul 2>nul
if errorlevel 1 exit /b 0
set "JFBOOT=%~1"
set "JFBOOT_KIND=exe"
exit /b 0
