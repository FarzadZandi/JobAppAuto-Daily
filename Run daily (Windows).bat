@echo off
rem The daily run (search, letters, forms, lists). Used by the scheduled Claude task and by hand.
rem Start jobfilter once with "Start jobfilter (Windows).bat" first: it prepares the environment this file uses.
setlocal
rem A scheduled start can have a shortened PATH: make sure the Windows tools are found.
set "PATH=%PATH%;%SystemRoot%\System32;%SystemRoot%\System32\WindowsPowerShell\v1.0"
cd /d "%~dp0"
set "JFPY=%LOCALAPPDATA%\JobAppAuto\venv\Scripts\python.exe"
if not exist "%JFPY%" (
  echo {"error": "Start jobfilter (Windows).bat has not been run on this PC yet"}
  exit /b 2
)
rem A double-click runs the daily run and keeps the window open; the scheduled task passes "auto" (a run only when one is due).
if "%~1"=="" (
  echo The daily run is starting. It ends by itself, at most after 4 hours; the lists open in jobfilter and in Today.md.
  "%JFPY%" -m jobfilter.daily run
  echo.
  echo Done. Answer the READY jobs in the jobfilter window (Today: Yes, send / No / Later^).
  pause
  exit /b 0
)
"%JFPY%" -m jobfilter.daily %*
exit /b %errorlevel%
