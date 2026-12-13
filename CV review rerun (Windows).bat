@echo off
rem HQ's CV review: writes the letter and CV of two prepared jobs again with writer B (her Claude Code sign-in)
rem and compares the CV before and after (tools\cv_rerun.py). Nothing is opened, filled or sent.
setlocal
set "PATH=%PATH%;%SystemRoot%\System32;%SystemRoot%\System32\WindowsPowerShell\v1.0"
cd /d "%~dp0"
set "JFPY=%LOCALAPPDATA%\JobAppAuto\venv\Scripts\python.exe"
if not exist "%JFPY%" (
  echo Start jobfilter (Windows^).bat has not been run on this PC yet.
  pause
  exit /b 2
)
echo Writing two letters and CVs again (about five minutes). Nothing is sent.
"%JFPY%" tools\cv_rerun.py %* > out\cv_rerun.log 2>&1
type out\cv_rerun.log
echo.
echo The report is in out\cv_review\report.md
exit /b %errorlevel%
