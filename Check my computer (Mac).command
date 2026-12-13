#!/bin/bash
# Double-click to check this Mac for jobfilter. Works before anything is installed and changes nothing without a yes.
# If macOS refuses to open it the first time: docs/INSTALL_MAC_FIRST_RUN.md, step 2.
set -u
# A double-clicked file may start with a short PATH: add Homebrew (Apple Silicon, then Intel) and the system folders.
PATH="$PATH:/usr/bin:/bin:/usr/sbin:/sbin"; PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"; export PATH
cd "$(/usr/bin/dirname "$0")" || exit 1
mkdir -p out
pause() { echo; read -n 1 -s -r -p "Press any key to close this window."; echo; }
if [ "$(uname)" = "Darwin" ] && [ "$(id -u)" = "0" ]; then
  echo "Please do not run this with sudo. Close this window and double-click the file again."; pause; exit 1
fi
echo "jobfilter computer check, macOS $(sw_vers -productVersion 2>/dev/null || echo unknown) on $(uname -m)"
echo
# Python as the app finds it (Search fix, 2026-12-12): first the app's own environment, which the Start file made and
# the app runs with; then the Start file's search (one place for it): python.org, then Homebrew, then the rest.
python=""
app="$HOME/Library/Application Support/JobAppAuto/venv/bin/python"
if [ -x "$app" ] && "$app" -c 'import sys; raise SystemExit(sys.version_info < (3, 11))' >/dev/null 2>&1; then
  python="$app"
fi
[ -n "$python" ] || python="$(/bin/bash "./Start jobfilter (Mac).command" --which-python 2>/dev/null)"
if [ -n "$python" ] && [ "$python" != "none" ]; then
  "$python" -m jobfilter.machine --json out/computer_check.json
  code=$?
  pause
  exit $code
fi
# No usable Python yet: the plain shell checks what it can, so the person sees every missing part at once.
have() { [ -e "$1" ] && echo "OK" || echo "MISSING"; }
echo "MISSING  Python: Python 3.11 or newer was not found (the python3 that comes with macOS is too old)."
echo "         To do: download Python 3.12 from https://www.python.org/downloads/macos/ , open the .pkg and install it,"
echo "         then double-click this check again."
for candidate in python3 python3.11 python3.12 python3.13 python3.14; do
  found="$(command -v "$candidate" 2>/dev/null)"
  # Apple's /usr/bin/python3 is not run: without the developer tools it opens an install window.
  case "$found" in ""|/usr/bin/python3*) ;; *) echo "         found but not usable: $found ($("$candidate" --version 2>&1))";; esac
done
claude=""
for candidate in "$HOME/.local/bin/claude" /opt/homebrew/bin/claude /usr/local/bin/claude "$HOME/.claude/local/claude" "$HOME/.npm-global/bin/claude"; do
  if [ -z "$claude" ] && [ -x "$candidate" ]; then claude="$candidate"; fi
done
if [ -n "$claude" ]; then echo "OK       Claude Code: $claude (sign-in is checked once Python is installed)"
else echo "MISSING  Claude Code: in Terminal paste: curl -fsSL https://claude.ai/install.sh | bash  then: ~/.local/bin/claude auth login"; fi
browser="MISSING"
for app in "/Applications/Microsoft Edge.app" "/Applications/Google Chrome.app" "$HOME/Applications/Microsoft Edge.app" "$HOME/Applications/Google Chrome.app"; do
  [ -e "$app" ] && browser="OK"
done
if [ "$browser" = "OK" ]; then echo "OK       browser: Microsoft Edge or Google Chrome found"
else echo "MISSING  browser: install Chrome (https://www.google.com/chrome/) or Edge (https://www.microsoft.com/edge)"; fi
word="$(have "/Applications/Microsoft Word.app")"; office="$(have "/Applications/LibreOffice.app")"
if [ "$word" = "OK" ]; then echo "OK       PDF engine: Microsoft Word for Mac (a test export follows once Python is installed)"
elif [ "$office" = "OK" ]; then echo "OK       PDF engine: LibreOffice (a test export follows once Python is installed)"
else echo "MISSING  PDF engine: install Microsoft Word for Mac, or LibreOffice (free): https://www.libreoffice.org/download/"; fi
printf '{"python_found": false, "os": "macOS", "checked_at": "%s"}\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > out/computer_check.json
echo
echo "Do this first: install Python (the first MISSING line), then double-click this check again."
pause
exit 1
