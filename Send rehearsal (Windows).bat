@echo off
rem Send rehearsal: the whole path of a "yes" on a local test employer, fictional data only (tools\send_rehearsal.py).
rem Needs Chrome open with Claude in Chrome and the jobfilter extension. Close the jobfilter window first.
setlocal
set "PATH=%PATH%;%SystemRoot%\System32;%SystemRoot%\System32\WindowsPowerShell\v1.0"
cd /d "%~dp0"
set "JFPY=%LOCALAPPDATA%\JobAppAuto\venv\Scripts\python.exe"
if not exist "%JFPY%" (
  echo Start jobfilter (Windows^).bat has not been run on this PC yet.
  pause
  exit /b 2
)
echo The send rehearsal is starting (a few minutes). Nothing leaves this computer.
"%JFPY%" tools\send_rehearsal.py %*
echo.
echo The report is in out\send_rehearsal.md
if "%~1"=="" pause
exit /b %errorlevel%
