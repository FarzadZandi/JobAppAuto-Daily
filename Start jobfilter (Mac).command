#!/bin/bash
# Double-click to start jobfilter on a Mac. First time: right-click this file, choose Open.
set -u
# Some Macs start a double-clicked file with a shortened PATH: make sure the system tools are found.
PATH="$PATH:/usr/bin:/bin:/usr/sbin:/sbin"; export PATH
cd "$(/usr/bin/dirname "$0")" || exit 1
status="out/setup_status.json"
mkdir -p out
pause() { echo; read -n 1 -s -r -p "Press any key to close this window."; echo; }
# Finds Python 3.11 or newer. Versions with ready-made package files come first; any 3.11 or newer is accepted.
# A double-clicked file does not read the shell profile, so the usual install folders are tried by their full path.
# Apple's /usr/bin/python3 is never 3.11 or newer, and on a Mac without the developer tools running it opens an
# "install the command line developer tools" window: it is never tried.
works() { [ -x "$1" ] || command -v "$1" >/dev/null 2>&1 || return 1
  case "$(command -v "$1" 2>/dev/null || echo "$1")" in /usr/bin/python3*) return 1;; esac
  "$1" -c 'import sys, venv, ensurepip; raise SystemExit(sys.version_info < (3, 11))' >/dev/null 2>&1; }
find_python() {
  local version candidate
  # python.org first, then Homebrew (Apple Silicon, then Intel), then a python3.x on the PATH (Search fix, 2026-12-12).
  for version in 3.13 3.12 3.11 3.14; do
    for candidate in "/Library/Frameworks/Python.framework/Versions/$version/bin/python3" \
        "/opt/homebrew/bin/python$version" "/usr/local/bin/python$version" \
        "/opt/homebrew/opt/python@$version/bin/python$version" "/usr/local/opt/python@$version/bin/python$version" \
        "python$version" "$HOME/.local/bin/python$version"; do
      if works "$candidate"; then echo "$candidate"; return 0; fi
    done
  done
  for candidate in python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 "$HOME/.pyenv/shims/python3" \
      "$HOME/anaconda3/bin/python3" "$HOME/miniconda3/bin/python3" /opt/anaconda3/bin/python3 /opt/miniconda3/bin/python3 \
      /opt/homebrew/anaconda3/bin/python3 /opt/homebrew/Caskroom/miniconda/base/bin/python3; do
    if works "$candidate"; then echo "$candidate"; return 0; fi
  done
  return 1
}
python="$(find_python)"
if [ "${1:-}" = "--which-python" ]; then
  if [ -n "$python" ]; then echo "$python"; exit 0; else echo none; exit 1; fi
fi
if [ -z "$python" ]; then
  printf '{"python_found": false, "os": "macOS", "checked_at": "%s"}\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$status"
  echo "Python 3.11 or newer was not found (the python3 that comes with macOS is too old)."
  echo
  echo "What this Mac has (paste these lines to Claude if you do have Python):"
  for candidate in python3 python3.11 python3.12 python3.13 python3.14; do
    found="$(command -v "$candidate" 2>/dev/null)"
    case "$found" in ""|/usr/bin/python3*) ;; *) echo "$found: $("$candidate" --version 2>&1)";; esac
  done
  ls /Library/Frameworks/Python.framework/Versions 2>/dev/null
  echo
  echo "To install Python: https://www.python.org/downloads/macos/ (Python 3.12 or 3.13), then double-click this file again."
  pause; exit 1
fi
# This project's own environment; another copy of the app keeps its own.
venv="$HOME/Library/Application Support/JobAppAuto/venv"
first=0
mkdir -p "$(dirname "$venv")"
# An environment whose Python was removed or updated cannot be repaired: build it again.
if [ -x "$venv/bin/python" ] && ! "$venv/bin/python" -c 'import sys' >/dev/null 2>&1; then rm -rf "$venv"; fi
if [ ! -x "$venv/bin/python" ]; then
  first=1
  echo "Preparing the jobfilter environment. This may take a moment..."
  "$python" -m venv "$venv" || { echo "Could not create the environment."; pause; exit 1; }
fi
hash=$(shasum -a 256 pyproject.toml | awk '{print $1}')
if [ ! -f "$venv/.jobfilter-hash" ] || [ "$(cat "$venv/.jobfilter-hash")" != "$hash" ]; then
  "$venv/bin/python" -m pip install --quiet --disable-pip-version-check -e . || { echo "Installing jobfilter failed. Nothing in the folder was deleted."; pause; exit 1; }
  printf '%s' "$hash" > "$venv/.jobfilter-hash"
  "$venv/bin/python" -m jobfilter doctor --json "$status" >/dev/null 2>&1
fi
if [ "$first" = "1" ]; then
  echo; echo "First-start setup check:"
  "$venv/bin/python" -m jobfilter doctor --json "$status"
  echo; echo "Review the OK and MISSING lines above. Run this check later with \"Check setup (Mac).command\"."
  pause
fi
nohup "$venv/bin/python" -m jobfilter.window >/dev/null 2>&1 &
echo "jobfilter is starting in its own window. You can close this Terminal window."
