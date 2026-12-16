"""Unattended start (HQ 14 Dec 23:20, item 12; tightened by HQ 15 Dec item 3, Codex review 3 P0-1): the running
jobfilter app starts one daily run when out/daily/start_request.json appears, removes the file and writes what it
did, so no click on the screen is needed.

The request starts the daily run and nothing else:

    {"what": "daily", "id": "<unique, 6 to 64 letters, digits, - or _>", "at": "<ISO time it was written>", "by": "HQ"}

It is refused (and removed) when it is older than MAX_AGE seconds or dated in the future, when its id was handled
before, when it asks for anything but the daily run, or while another operation works (a daily run, or any
out/daily/busy_*.json whose process is alive). The daily run itself takes an atomic run lock (daily.hold_run). The
run prepares only: sending needs her yes and auto_send (off by default). Every answer is appended to
out/daily/start_requests.jsonl; the newest one is also in out/daily/start_request_result.json.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

REQUEST = "out/daily/start_request.json"
RESULT = "out/daily/start_request_result.json"
HISTORY = "out/daily/start_requests.jsonl"
MAX_AGE = 15 * 60
REQUEST_ID = re.compile(r"^[A-Za-z0-9_-]{6,64}$")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _answer(folder: Path, answer: dict[str, Any]) -> dict[str, Any]:
    answer = {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), **answer}
    path = folder / RESULT
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(answer, ensure_ascii=False, indent=1), encoding="utf-8")
    with (folder / HISTORY).open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(answer, ensure_ascii=False) + "\n")
    return answer


def _handled(folder: Path) -> set[str]:
    try:
        lines = (folder / HISTORY).read_text(encoding="utf-8").splitlines()
    except OSError:
        return set()
    found = set()
    for line in lines:
        try:
            found.add(str((json.loads(line).get("request") or {}).get("id") or ""))
        except ValueError:
            continue
    return found - {""}


def busy(folder: Path) -> str:
    """What is working now: a daily run, or another operation that left out/daily/busy_<name>.json with its pid."""
    from .daily import run_going
    from .osutil import process_alive
    if run_going(folder):
        return "a daily run is going"
    for path in sorted((folder / "out" / "daily").glob("busy_*.json")):
        try:
            held = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if process_alive(int(held.get("pid") or 0)):
            return f"another operation is working ({path.stem[5:]})"
    return ""


def check(folder: Path, request: dict[str, Any], now: float | None = None) -> str:
    """"" when the request may start the daily run, else why not."""
    now = time.time() if now is None else now
    if str(request.get("what") or "") != "daily":
        return "only the daily run can be started by a request"
    request_id = str(request.get("id") or "")
    if not REQUEST_ID.match(request_id):
        return "the request has no valid id"
    try:
        written = datetime.fromisoformat(str(request.get("at") or "")).timestamp()
    except ValueError:
        return "the request has no valid time"
    if written > now + 60:
        return "the request is dated in the future"
    if now - written > MAX_AGE:
        return f"the request is stale (older than {MAX_AGE // 60} minutes)"
    if request_id in _handled(folder):
        return "this request was handled before"
    working = busy(folder)
    if working:
        return f"refused: {working}"
    return ""


def handle(folder: Path, config_path: Path, python: str | None = None, *, popen=subprocess.Popen,
           now: float | None = None) -> dict[str, Any] | None:
    """Looks for a request once; starts the daily run when it is allowed, removes it and answers. None when there is
    no request."""
    folder = Path(folder)
    path = folder / REQUEST
    if not path.is_file():
        return None
    try:
        request = json.loads(path.read_text(encoding="utf-8-sig") or "{}")
        if not isinstance(request, dict):
            raise ValueError("the request is not a JSON object")
        problem = ""
    except (OSError, ValueError) as error:
        request, problem = {}, f"unreadable request: {error}"
    try:
        path.unlink()
    except OSError as error:
        return _answer(folder, {"started": False, "why": f"could not remove the request: {error}", "request": request})
    problem = problem or check(folder, request, now)
    if problem:
        return _answer(folder, {"started": False, "why": problem, "request": request})
    command = [python or sys.executable, "-m", "jobfilter.daily", "run", "--config", str(Path(config_path))]
    log = folder / "out" / "daily" / f"start_request_{time.strftime('%Y%m%d-%H%M%S')}.log"
    stream = log.open("a", encoding="utf-8")
    process = popen(command, cwd=str(folder), stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT,
                    creationflags=NO_WINDOW)
    return _answer(folder, {"started": True, "what": "daily", "by": request.get("by") or "", "request": request,
                            "pid": getattr(process, "pid", None), "log": str(log.relative_to(folder))})
