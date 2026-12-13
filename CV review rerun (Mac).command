#!/bin/bash
# HQ's CV review: writes the letter and CV of two prepared jobs again with writer B (her Claude Code sign-in)
# and compares the CV before and after (tools/cv_rerun.py). Nothing is opened, filled or sent.
set -u
# A double-clicked file may start with a shortened PATH: make sure the system tools are found.
PATH="$PATH:/usr/bin:/bin:/usr/sbin:/sbin"; export PATH
cd "$(/usr/bin/dirname "$0")" || exit 2
JFPY="$HOME/Library/Application Support/JobAppAuto/venv/bin/python"
if [ ! -x "$JFPY" ]; then
  echo "Start jobfilter (Mac).command has not been run on this Mac yet."
  read -r -p "Press Return to close."
  exit 2
fi
echo "Writing two letters and CVs again (about five minutes). Nothing is sent."
"$JFPY" tools/cv_rerun.py "$@" > out/cv_rerun.log 2>&1
status=$?
cat out/cv_rerun.log
echo
echo "The report is in out/cv_review/report.md"
exit $status
