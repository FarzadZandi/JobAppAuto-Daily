"""Refuse a commit that names a person, employer, street or e-mail address of her folder (HQ, 14 Dec).

The list is read fresh from her folder every time (tools/build_clean_package.py person_names): her employers and
station ids, and the employers, contacts, streets and e-mail addresses of every package in out/applications. Nothing
of it is stored in the code.

    python tools/name_guard.py --staged            the files staged for the commit (pre-commit hook)
    python tools/name_guard.py --message FILE      the commit message (commit-msg hook)
    python tools/name_guard.py --install           write both hooks into .git/hooks of this folder

Exit code 1 with the file and the first three letters of each name found; 0 when clean."""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import build_clean_package as bcp  # noqa: E402

HOOK = """#!/bin/sh
# Installed by tools/name_guard.py: no name, street or e-mail of her folder in a commit (HQ, 14 Dec).
for python in "$LOCALAPPDATA/JobAppAuto/venv/Scripts/python.exe" \\
              "$HOME/Library/Application Support/JobAppAuto/venv/bin/python" python3 python py; do
  if command -v "$python" >/dev/null 2>&1 || [ -x "$python" ]; then
    exec "$python" "$(git rev-parse --show-toplevel)/tools/name_guard.py" {args}
  fi
done
echo "name_guard: no Python found; commit refused" >&2
exit 1
"""


def names() -> list[str]:
    return [name for name in bcp.person_names(ROOT) if not bcp.in_vocabulary(name, ROOT)]


def found_in(text: str, wanted: list[str]) -> list[str]:
    return [name for name in wanted if re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", text, re.I)]


def staged() -> list[tuple[str, str]]:
    listing = subprocess.run(["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR"], cwd=ROOT,
                             capture_output=True, text=True, check=True).stdout.splitlines()
    files = []
    for name in listing:
        if Path(name).suffix.lower() not in bcp.TEXT:
            continue
        shown = subprocess.run(["git", "show", f":{name}"], cwd=ROOT, capture_output=True)
        files.append((name, shown.stdout.decode("utf-8", errors="ignore")))
    return files


def install() -> None:
    hooks = ROOT / ".git" / "hooks"
    hooks.mkdir(parents=True, exist_ok=True)
    for hook, args in (("pre-commit", "--staged"), ("commit-msg", '--message "$1"')):
        path = hooks / hook
        path.write_text(HOOK.format(args=args), encoding="utf-8", newline="\n")
        path.chmod(0o755)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--staged", action="store_true")
    parser.add_argument("--message", type=Path)
    parser.add_argument("--install", action="store_true")
    args = parser.parse_args(argv)
    if args.install:
        install()
        print("name_guard: pre-commit and commit-msg hooks installed")
        return 0
    wanted = names()
    findings = []
    if args.staged:
        for name, text in staged():
            findings += [f"{name}: {hit[:3]}..." for hit in found_in(text, wanted)]
    if args.message:
        text = args.message.read_text(encoding="utf-8", errors="ignore")
        findings += [f"commit message: {hit[:3]}..." for hit in found_in(text, wanted)]
    if findings:
        print("name_guard: commit refused; a name, street or e-mail of her folder is in it:", file=sys.stderr)
        for line in findings:
            print(f"  {line}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
