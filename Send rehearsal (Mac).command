#!/bin/bash
# Send rehearsal: the whole path of a "yes" on a local test employer, fictional data only (tools/send_rehearsal.py).
# Needs Chrome open with Claude in Chrome and the jobfilter extension. Close the jobfilter window first.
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
echo "The send rehearsal is starting (a few minutes). Nothing leaves this computer."
"$JFPY" tools/send_rehearsal.py "$@"
status=$?
echo
echo "The report is in out/send_rehearsal.md"
[ "$#" -eq 0 ] && read -r -p "Press Return to close."
exit $status
