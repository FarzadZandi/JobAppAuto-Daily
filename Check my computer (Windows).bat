@echo off
setlocal
title jobfilter computer check
cd /d "%~dp0"
rem Double-click to check this PC for jobfilter. Works before anything is installed and changes nothing without a yes.
rem Some PCs have a shortened PATH: make sure the Windows tools (where, powershell) are found.
set "PATH=%PATH%;%SystemRoot%\System32;%SystemRoot%\System32\WindowsPowerShell\v1.0"
if not exist "out" mkdir "out"
echo jobfilter computer check
echo.
rem Python is found as "Start jobfilter (Windows).bat" finds it (Search fix, 2026-12-12): first the app's own
rem environment, which the Start file made and the app runs with; then the Python launcher (py), then the PATH and
rem the usual install folders, never a Microsoft Store placeholder (the block at the end is a copy of the Start file's;
rem a test keeps both equal).
set "JFAPP=%LOCALAPPDATA%\JobAppAuto\venv\Scripts\python.exe"
if not exist "%JFAPP%" goto search
"%JFAPP%" -c "import sys; raise SystemExit(0 if sys.version_info >= (3,11) else 1)" >nul 2>nul
if errorlevel 1 goto search
"%JFAPP%" -m jobfilter.machine --json "out\computer_check.json"
set "JFCODE=%errorlevel%"
goto done

:search
call :find_python
if not defined JFBOOT goto no_python
if /i "%JFBOOT_KIND%"=="py" (
  py -%JFPYVER% -m jobfilter.machine --json "out\computer_check.json"
) else (
  "%JFBOOT%" -m jobfilter.machine --json "out\computer_check.json"
)
set "JFCODE=%errorlevel%"

:done
echo.
pause
exit /b %JFCODE%

:no_python
>"out\computer_check.json" echo {"python_found": false, "os": "Windows", "checked_at": "%DATE% %TIME%"}
echo MISSING  Python: Python 3.11 or newer was not found.
echo          To do: download Python 3.12 from https://www.python.org/downloads/windows/ , run the installer,
echo          tick "Add python.exe to PATH", then double-click this check again.
set "JFCLAUDE="
if exist "%USERPROFILE%\.local\bin\claude.exe" set "JFCLAUDE=%USERPROFILE%\.local\bin\claude.exe"
if not defined JFCLAUDE for /f "delims=" %%P in ('where claude.exe 2^>nul') do if not defined JFCLAUDE set "JFCLAUDE=%%P"
rem Single-line ifs: a path with "(x86)" would end a bracketed block early.
if defined JFCLAUDE echo OK       Claude Code: "%JFCLAUDE%" - the sign-in is checked once Python is installed
if not defined JFCLAUDE echo MISSING  Claude Code: open PowerShell and paste: irm https://claude.ai/install.ps1 ^| iex
set "JFBROWSER="
for %%B in ("%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe" "%ProgramFiles%\Microsoft\Edge\Application\msedge.exe" "%ProgramFiles%\Google\Chrome\Application\chrome.exe" "%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe") do if exist "%%~B" set "JFBROWSER=%%~B"
if defined JFBROWSER echo OK       browser: "%JFBROWSER%"
if not defined JFBROWSER echo MISSING  browser: install Microsoft Edge or Google Chrome
set "JFPDF="
for %%W in ("%ProgramFiles%\Microsoft Office\root\Office16\WINWORD.EXE" "%ProgramFiles(x86)%\Microsoft Office\root\Office16\WINWORD.EXE" "%ProgramFiles%\LibreOffice\program\soffice.exe") do if exist "%%~W" set "JFPDF=%%~W"
if defined JFPDF echo OK       PDF engine: "%JFPDF%" - a test export follows once Python is installed
if not defined JFPDF echo MISSING  PDF engine: install Microsoft Word, or LibreOffice, free: https://www.libreoffice.org/download/
echo.
echo Do this first: install Python ^(the first MISSING line^), then double-click this check again.
pause
exit /b 1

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
