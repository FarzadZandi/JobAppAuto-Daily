#!/bin/bash
# The daily run (search, letters, forms, lists). Used by the scheduled Claude task and by hand.
# Start jobfilter once with "Start jobfilter (Mac).command" first: it prepares the environment this file uses.
set -u
# A scheduled start can have a shortened PATH: make sure the system tools are found.
PATH="$PATH:/usr/bin:/bin:/usr/sbin:/sbin"; export PATH
cd "$(/usr/bin/dirname "$0")" || exit 1
venv="$HOME/Library/Application Support/JobAppAuto/venv"
if [ ! -x "$venv/bin/python" ]; then
  echo '{"error": "Start jobfilter (Mac).command has not been run on this Mac yet"}'
  exit 2
fi
# The Mac stays awake while the run works: no sleep, no display off, no screen saver (Farzad, 2026-12-19).
# caffeinate ends with the run; nothing in the settings changes.
awake=""; [ -x /usr/bin/caffeinate ] && awake="/usr/bin/caffeinate -dimsu"
# A double-click runs the daily run and keeps the window open; the scheduled task passes "auto" (a run only when one is due).
if [ "$#" -eq 0 ]; then
  echo "The daily run is starting. It ends by itself, at most after 4 hours; the lists open in jobfilter and in Today.md."
  $awake "$venv/bin/python" -m jobfilter.daily run
  echo
  echo "Done. Answer the READY jobs in the jobfilter window (Today: Yes, send / No / Later)."
  read -n 1 -s -r -p "Press any key to close this window."; echo
  exit 0
fi
exec $awake "$venv/bin/python" -m jobfilter.daily "$@"
