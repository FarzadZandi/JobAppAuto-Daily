"""The daily run (Track B, HQ 2026-12-12): search, fill, letters, lists, one question per job, sends after her yes.

Driven by ``python -m jobfilter.daily`` (the skill .claude/skills/jobappauto-daily runs it, on a schedule or by hand;
"Run daily" runs it by a double-click). It talks to the running jobfilter app over its local address, so the browser
extension fills the forms as usual. No model is used here; the only tokens are writer B's letters.

  run                         search, fill each form first, write letters (not for forms that need a login, an
                              account or a CAPTCHA), sort; prints the lists as JSON; writes Today.md
  answer yes|no|later all     her answer for every job of the phone question
  answer yes|no|later NAME..  for some (an id, or a word of the employer's name)
  answer rest                 no answer by the end of the run: "later" for the jobs not answered
  lists                       the lists again

One question per job, ever (Farzad's rule): the answer is stored with the package. yes: filled again, sent once,
counted only with the page's confirmation. no: skipped for good ("Nicht beworben" in the tracker). later, or no
answer: FOR HER, decided at the Mac. Every step has a time limit; the run always ends with its lists. Nothing here
ticks a consent box, solves a CAPTCHA, types a password or creates an account.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from datetime import date
from typing import Any, Callable, Mapping, Sequence

LIMITS = {"start": 90.0, "prepare": 3600.0, "letter": 900.0, "fill": 150.0, "send": 120.0, "run": 4 * 3600.0}
POLL = 2.0
LISTS = ("ready", "for_her", "failed", "sent", "next", "not_today")
TITLES = {"ready": "READY (filled; your answer: yes, no or later)", "for_her": "FOR HER (decide at the Mac)",
          "failed": "FAILED", "sent": "SENT (confirmed by the employer's page)",
          "next": "Next, when you are here (prepared; no letter yet)",
          "not_today": "Not for you today (\u201eApply anyway\u201c in the jobfilter window)"}
FORM_HARD = {"login": "a login", "account": "an account", "captcha": "a CAPTCHA"}
DEFAULT_TOKENS = {"letter": 27000, "form": 30000, "form_start": 125000, "check": 3000}   # until her own runs show the real numbers
HARD = ("a login", "an account", "a CAPTCHA")   # forms she must open herself: no letter until she picks them up
_BLOCKERS = (("captcha", "a CAPTCHA"), ("passwor", "a login"), ("kennwort", "a login"), ("anmelden", "a login"),
             ("sign in", "a login"), ("log in", "a login"), ("login", "a login"), ("konto", "an account"),
             ("account", "an account"), ("registr", "an account"), ("consent", "a consent box"),
             ("einwillig", "a consent box"), ("datenschutz", "a consent box"))



def _open_for_her(client, application_id: str, step: str) -> dict[str, Any]:
    """A job only she can go on with (an Arbeitsagentur login, an account site): its letter and CV are exported as
    PDFs into the package folder ("Company - Job") and the page opens in a window of its own and stays open for her
    (Farzad, 2026-12-18). Best effort: a failure is noted, the run goes on."""
    try:
        client.post("api/open", {"id": application_id, "strict": True})
        return {"opened_for_her": True, "her_step": step}
    except Exception as error:  # noqa: BLE001
        return {"opened_for_her": False, "her_step": step, "open_problem": str(error)[:160]}

class DailyError(Exception):
    pass


# Signed out = stop (HQ 2026-12-13): at 11:40 every cheap check failed with "Failed to authenticate", each failure
# counted as passed and seven unchecked jobs went on. Now the sign-in is checked before anything else, a sign-in
# failure anywhere ends the run at once, and a check that could not run never counts as passed.
SIGNED_OUT = "Claude is signed out. Sign in, then run again."
SIGN_IN = re.compile(r"sign(?:ed)?[ -]?(?:in|out)|log ?in|authenticat|auth login|time limit and cannot be renewed", re.I)


class SignedOut(Exception):
    pass


def signed_in_problem() -> str:
    """"" when Claude Code is installed and signed in with the plan (claude auth status: no tokens), else why not."""
    from .claude_writer import ClaudeUnavailable, check_plan
    try:
        check_plan()
    except ClaudeUnavailable as error:
        return str(error)
    except Exception:  # noqa: BLE001 - an unreadable status: the first request decides
        return ""
    return ""


def is_signed_out(text: object) -> bool:
    return bool(SIGN_IN.search(str(text or "")))


class Client:
    """The running jobfilter app (out/app_session.json holds its address and token)."""

    def __init__(self, url: str, token: str, timeout: float = 30.0) -> None:
        self.url, self.token, self.timeout = url.rstrip("/") + "/", token, timeout

    def _call(self, path: str, body: dict | None = None) -> dict[str, Any]:
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(self.url + path.lstrip("/"), data=data, method="GET" if body is None else "POST",
                                         headers={"X-JF-Token": self.token, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:  # noqa: S310 - local app only
                return json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as error:
            try:
                detail = json.loads(error.read() or b"{}").get("error") or str(error)
            except ValueError:
                detail = str(error)
            raise DailyError(f"{path}: {detail}") from error
        except (OSError, ValueError) as error:
            raise DailyError(f"{path}: the jobfilter app did not answer ({error})") from error

    def get(self, path: str) -> dict[str, Any]:
        return self._call(path)

    def post(self, path: str, body: dict) -> dict[str, Any]:
        return self._call(path, body)


# ------------------------------------------------------------------------------------------------------ the app

def _session(folder: Path) -> dict[str, Any]:
    try:
        return json.loads((folder / "out" / "app_session.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _start_app(folder: Path) -> None:
    """Start jobfilter as the Start file does (its own window, no console), detached from this run."""
    python = Path(sys.executable)
    if os.name == "nt":
        windowless = python.with_name("pythonw.exe")
        flags = 0x00000008 | 0x00000200 | 0x08000000   # DETACHED_PROCESS, NEW_PROCESS_GROUP, NO_WINDOW
        subprocess.Popen([str(windowless if windowless.exists() else python), "-m", "jobfilter.window"], cwd=folder,
                         creationflags=flags, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        subprocess.Popen([str(python), "-m", "jobfilter.window"], cwd=folder, start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def connect(folder: Path, *, starter: Callable[[Path], None] = _start_app, clock=time.monotonic, sleep=time.sleep,
            limit: float | None = None) -> tuple[Client | None, str]:
    """The running app of this folder; started once when none runs (never a second instance)."""
    from .app import folder_id, hello_of
    mine = folder_id(folder / "config.yaml")

    def running() -> Client | None:
        session = _session(folder)
        url = str(session.get("url") or "http://127.0.0.1:8791/")
        hello = hello_of(url)
        if hello and str(hello.get("folder") or "") == mine and session.get("token"):
            return Client(url, str(session["token"]))
        return None

    client = running()
    if client:
        return client, "running"
    hello = hello_of("http://127.0.0.1:8791/")
    if hello and not hello.get("folder"):
        return None, ("an older jobfilter is running and cannot be driven; press Quit jobfilter in its window once "
                      "(or start it again with the Start file)")
    starter(folder)
    deadline = clock() + (LIMITS["start"] if limit is None else limit)
    while clock() < deadline:
        sleep(1.0)
        client = running()
        if client:
            return client, "started"
    return None, "jobfilter did not start within %d s" % int(LIMITS["start"] if limit is None else limit)


# ------------------------------------------------------------------------------------------------------ sorting

def blocker(text: str) -> str:
    lowered = str(text or "").casefold()
    return next((name for word, name in _BLOCKERS if word in lowered), "")


def sort_package(application_id: str, info: dict[str, Any]) -> tuple[str, str]:
    """(list, why) for one package after the run, and after her answers."""
    answer = info.get("answer") or {}
    if info.get("status") == "submitted" or info.get("confirmation"):
        return "sent", ""
    if answer.get("answer") == "no" or info.get("status") in {"skipped", "expired"}:
        return "", ""                                        # skipped for good: in the tracker, in no list
    if answer.get("answer") == "yes":
        result = str(answer.get("result") or "")
        if result.startswith("failed"):
            return "failed", "send " + result
        return "for_her", "you said yes; sending" if not result else "you said yes: " + result
    if answer.get("answer") == "later":
        return "for_her", "no answer on the phone (later)" if answer.get("by") == "no answer" else "you chose later"
    if info.get("hard"):
        return "for_her", f"the form needs {info['hard']}; the letter is written when you pick it up"
    letter_state = info.get("letter_state") or {}
    state = str(letter_state.get("state") or "")
    if state == "knockout" or info.get("knockout"):
        return "not_today", "knock-out: " + str(info.get("knockout") or letter_state.get("text") or "")[:200]
    if state == "limit" or info.get("carry"):
        return "next", "plan limit reached today"
    if state == "needs_ad":
        return "for_her", "the ad text could not be read: paste it in the letter window"
    if state == "error" or (not info.get("letter") and state != "writing"):
        return "failed", "letter: " + str(letter_state.get("text") or "no letter was written")[:200]
    if state == "writing":
        return "failed", "the letter was not ready within the time limit"
    review = info.get("review") or {}
    marks = review.get("writer_marks") or review.get("letter_marks") or []
    if marks:
        named = ["decide: \u201e" + str(item.get("text") or "")[:120] + "\u201c" if item.get("kind") == "decide"
                 else "fill " + str(item.get("text") or "") for item in marks]
        return "for_her", "; ".join(named)
    if info.get("route") == "email":
        if info.get("draft"):
            return "for_her", "e-mail ready: open and send"
        return "for_her", "e-mail draft: " + str(info.get("draft_reason") or "not built")
    result = info.get("form_result")
    if isinstance(result, dict):
        return _sort_claude_form(info, result)
    form = info.get("form_state") or {}
    if not form:
        return "for_her", str(info.get("gate") or info.get("fill_problem")
                              or "the form was not filled (no answer from the extension)")
    reason = str(form.get("reason") or "")
    found = blocker(reason)
    if int(form.get("consent") or 0):
        found = found or "a consent box"
    if found:
        return "for_her", f"the form needs {found}" + (f" ({reason})" if reason else "")
    if form.get("state") != "ready" or int(form.get("open") or 0) or int(form.get("manual_uploads") or 0):
        return "for_her", "the form has open points: " + (reason or "check the form")
    if info.get("asked"):
        return "for_her", "no answer on the phone (later)"   # asked once already: never asked again
    return "ready", ""


def _sort_claude_form(info: dict[str, Any], result: dict[str, Any]) -> tuple[str, str]:
    """The list of a job whose form Claude in Chrome filled (form_filler: claude)."""
    from .formfill import plain
    stopped = str(result.get("stopped_at") or "")
    if stopped == "limit":
        return "next", "plan limit reached today"
    if result.get("skipped"):
        if result.get("her_step"):
            # Opened in its own window with letter and CV in the job's folder (Farzad, 2026-12-19).
            return "for_her", (f"{result['her_step']}. The page is open in its own window; letter and CV are in the "
                               f"folder of this job. After signing in, press Signed in, fill now")
        return "for_her", f"{result.get('why')}; the letter is ready"
    if stopped in FORM_HARD:
        return "for_her", f"the form needs {FORM_HARD[stopped]}; the letter is ready"
    if result.get("uploads_empty"):
        return "for_her", "attachments not uploaded: " + ", ".join(str(item) for item in result["uploads_empty"][:4]) \
            + (f"; {plain(result)}" if stopped != "send" else "")
    if stopped == "send" and not result.get("fields_open"):
        if info.get("asked"):
            return "for_her", "no answer on the phone (later)"
        return "ready", ""
    return "for_her", plain(result)


SEARCH = re.compile(r"detail pages considered=(\d+).*?dropped=(\d+), PRIORITY=(\d+), REVIEW=(\d+).*?elapsed=([\d.]+)s")


def gated(folder: Path, ids: list[str], config, extras: dict[str, dict], stage: str) -> list[str]:
    """HQ 15 Dec, item 1: the ids that pass submission_allowed at this stage; the others go to FOR HER with the
    reason (extras "gate")."""
    from .gate import submission_allowed
    dirs = _package_dirs(folder)
    allowed = []
    for application_id in ids:
        if application_id not in dirs:
            continue
        ok, why = submission_allowed(dirs[application_id], config, stage)
        if ok:
            allowed.append(application_id)
        else:
            extras.setdefault(application_id, {})["gate"] = why
    return allowed


def qualities(folder: Path, ids: list[str], config, extras: dict[str, dict], daily: "Run") -> dict[str, dict]:
    """The quality record of every written application (no model); under 8 of 10 the job is not READY."""
    from . import chance, quality
    try:
        context = chance.context(config)
    except Exception:  # noqa: BLE001 - the comparison then lacks the app's own reader
        context = None
    dirs = _package_dirs(folder)
    records = {}
    for application_id in ids:
        if application_id not in dirs:
            continue
        try:
            record = quality.build(dirs[application_id], config, context)
        except Exception as error:  # noqa: BLE001 - a record never stops the run
            daily.note(f"quality {application_id}: {str(error)[:160]}")
            continue
        if record:
            records[application_id] = record
            extras.setdefault(application_id, {})["quality"] = {"ok": record["ok"], "line": record["line"],
                                                                "score": record["score"],
                                                                "needs_her": record.get("needs_her") or [],
                                                                "coverage": record.get("coverage") or {},
                                                                "numbers": record.get("numbers") or {},
                                                                "blocked": bool(record.get("blocked")),
                                                                "severity": record.get("severity") or {}}
    return records


def quality_reading(folder: Path, records: dict[str, dict], config, daily: "Run") -> list[dict]:
    if not records or not getattr(config, "quality_review", True):
        return []
    from . import quality
    try:
        return quality.review(_package_dirs(folder), records, config)
    except Exception as error:  # noqa: BLE001
        daily.note(f"quality reading: {str(error)[:160]}")
        return []


def quality_summary(records: dict[str, dict]) -> dict[str, Any]:
    from collections import Counter
    failed = Counter(name for record in records.values() for name in record.get("failed") or [])
    return {"checked": len(records), "ok": sum(1 for record in records.values() if record.get("ok")),
            "failed_most": [name for name, _ in failed.most_common(3)]}


# ------------------------------------------------------------------------------------------------- runs a day

def _running(folder: Path) -> Path:
    return _daily_dir(folder) / "running.json"


def _held(folder: Path) -> dict[str, Any]:
    try:
        held = json.loads(_running(folder).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return held if isinstance(held, dict) else {}


def run_going(folder: Path) -> bool:
    """A daily run of this folder is going: its process is alive. An alive process is never treated as finished
    because a time limit passed (Codex review 3, P0-1)."""
    from .osutil import process_alive
    held = _held(folder)
    return bool(held) and process_alive(int(held.get("pid") or 0))


def hold_run(folder: Path) -> str:
    """"" and the run is ours; else why not. The lock is taken atomically (the file is created only if it does not
    exist), so two starts at the same moment cannot both run; a lock whose process has ended is taken over."""
    from .osutil import process_alive
    path = _running(folder)
    path.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            handle = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            held = _held(folder)
            if not held:
                # Created a moment ago and not written yet (another start at the same moment): busy, unless the
                # empty file is old (a start that died between creating and writing it).
                try:
                    young = time.time() - path.stat().st_mtime < 30
                except OSError:
                    continue
                if young:
                    return "a run is starting at this moment"
            elif process_alive(int(held.get("pid") or 0)):
                started = float(held.get("at") or 0)
                return f"a run is still going (since {time.strftime('%H:%M', time.localtime(started))})"
            # The process of that lock has ended: take the lock away by renaming it (only one start can), and give
            # it back if what was renamed is a newer lock than the one read.
            aside = path.with_name(f"running.stale.{os.getpid()}.{time.time_ns()}.json")
            try:
                os.rename(str(path), str(aside))
            except OSError:
                return "a run is starting at this moment"
            try:
                moved = json.loads(aside.read_text(encoding="utf-8") or "{}")
            except (OSError, ValueError):
                moved = {}
            if moved != held:
                try:
                    os.link(str(aside), str(path))   # fails if a lock exists again; either way someone holds it
                except OSError:
                    pass
                return "a run is starting at this moment"
            try:
                aside.unlink()
            except OSError:
                pass
            continue
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(json.dumps({"pid": os.getpid(), "at": time.time()}))
        return ""
    return "a run lock cannot be taken"


def release_run(folder: Path) -> None:
    held = _held(folder)
    if int(held.get("pid") or 0) == os.getpid():
        try:
            _running(folder).unlink()
        except OSError:
            pass


_LEGAL = re.compile(r"\b(?:gmbh|ag|se|kg|kgaa|ohg|ug|co|mbh|e\.?\s?v|holding|group|gruppe|deutschland|germany)\b\.?",
                    re.I)


def employer_key(name: object) -> str:
    """"Muster AG" and "Muster GmbH & Co. KG" are one employer."""
    words = re.sub(r"[^\w\s]", " ", _LEGAL.sub(" ", str(name or ""))).casefold().split()
    return " ".join(words[:2])


def employers_today(folder: Path) -> set[str]:
    """The employers that already got an application today (a letter in an earlier run's lists)."""
    found: set[str] = set()
    for path in runs_of(folder):
        try:
            summary = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for name in ("ready", "for_her", "sent"):
            for item in summary.get(name) or []:
                if item.get("letter") and employer_key(item.get("employer")):
                    found.add(employer_key(item.get("employer")))
    return found


SITE_SEARCHES_PER_RUN = 5
SITE_DAYS = 30


def _site_cache(folder: Path) -> Path:
    return Path(folder) / "out" / "career_pages.json"


def site_search_for(folder: Path, package: Path, employer: object) -> str:
    """The employer's homepage to search for this job (stored in the package by apply-routes), or "" when there is
    none or this employer was searched in the last SITE_DAYS days without a result."""
    try:
        manifest = json.loads((Path(package) / "application.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return ""
    homepage = str(manifest.get("employer_homepage") or "")
    if not homepage.startswith("http") or "arbeitsagentur.de" in homepage:
        return ""
    try:
        cache = json.loads(_site_cache(folder).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    known = cache.get(employer_key(employer)) or {}
    if known and known.get("result") == "not found":
        try:
            age = (date.today() - date.fromisoformat(str(known.get("at")))).days
        except ValueError:
            age = SITE_DAYS
        if age < SITE_DAYS:
            return ""
    manifest["site_search"] = homepage
    (Path(package) / "application.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return homepage


def site_search_done(folder: Path, package: Path | None, employer: object, result: Mapping[str, Any]) -> None:
    """Keep what the search found per employer (form URL or "not found"), and the job's own link in its package."""
    found = str(result.get("found_url") or "")
    found = found if found.startswith("http") and "arbeitsagentur.de" not in found else ""
    path = _site_cache(folder)
    try:
        cache = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    cache[employer_key(employer)] = {"result": found or "not found", "at": date.today().isoformat(),
                                     "stopped_at": str(result.get("stopped_at") or "")}
    path.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
    if package is None:
        return
    manifest_path = Path(package) / "application.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return
    manifest.pop("site_search", None)
    if found:
        manifest["external_url"], manifest["external_source"] = found, "the job on the employer's site (Claude in Chrome)"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")


def runs_of(folder: Path, day: str | None = None) -> list[Path]:
    day = day or time.strftime("%Y%m%d")
    return sorted(_daily_dir(folder).glob(f"run_{day}-*.json"))


def due(folder: Path, config, now: float | None = None) -> tuple[bool, str]:
    """Whether the scheduled task should start a run now: the first run of the day at once, then every
    daily_every_hours, at most daily_max_runs a day (Farzad's plan, 2026-12-13)."""
    now = time.time() if now is None else now
    every = int(getattr(config, "daily_every_hours", 0) or 0)
    if every <= 0:
        return False, "runs by hand only (daily_every_hours: 0)"
    today = runs_of(folder, time.strftime("%Y%m%d", time.localtime(now)))
    most = int(getattr(config, "daily_max_runs", 4) or 4)
    if len(today) >= most:
        return False, f"{len(today)} runs today, the most there are"
    last = max((path.stat().st_mtime for path in _daily_dir(folder).glob("run_*.json")), default=0.0)
    started = 0.0
    try:
        started = time.mktime(time.strptime(sorted(_daily_dir(folder).glob("run_*.json"))[-1].stem[4:], "%Y%m%d-%H%M%S"))
    except (IndexError, ValueError):
        started = last
    wait = every * 3600 - (now - started)
    if wait > 0:
        return False, "next run at " + time.strftime("%H:%M", time.localtime(now + wait))
    return True, ""


def search_counts(line: str) -> dict[str, Any]:
    """Ads read, kept and skipped by the search, from its summary line ({} when there is none)."""
    match = SEARCH.search(str(line or ""))
    if not match:
        return {}
    read, dropped, priority, review, seconds = match.groups()
    return {"read": int(read), "kept": int(priority) + int(review), "skipped": int(dropped),
            "minutes": round(float(seconds) / 60, 1)}


def _package_dirs(folder: Path) -> dict[str, Path]:
    from .applications import package_folders
    return package_folders(Path(folder) / "out" / "applications")


def _carry_path(folder: Path) -> Path:
    return _daily_dir(folder) / "carry.json"


def carried(folder: Path) -> list[str]:
    try:
        return [str(item) for item in json.loads(_carry_path(folder).read_text(encoding="utf-8"))]
    except (OSError, ValueError):
        return []


def set_carried(folder: Path, ids: list[str]) -> None:
    from .agentwriter import write_json
    write_json(_carry_path(folder), sorted(set(ids)))


QUEUE = "queue.json"
OPEN_STATES = {"eligible, waiting", "waiting: one job per employer a day", "waiting: not checked yet",
               "prepared, letter when she starts it", "waiting: plan limit"}


def reconcile(folder: Path, ids: Sequence[str], extras: Mapping[str, Mapping[str, Any]], order: Sequence[str],
              written: Sequence[str], search: Mapping[str, Any] | None = None, checked: Sequence[str] = ()) -> dict[str, Any]:
    """HQ review P1.6: every job of the run has a traceable state, kept across runs in out/daily/queue.json; an
    eligible job that waits (another job at its employer first, the daily limits, the plan limit) keeps its place
    and is taken up again by the next run (it stays an open package, see prepare). Returns the counts: found,
    duplicates, hard stops by reason, below the cut, eligible, prepared today, waiting."""
    from .agentwriter import write_json
    path = _daily_dir(folder) / QUEUE
    try:
        queue = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        queue = {}
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    hard: dict[str, int] = {}
    counts = {"found": len(ids), "duplicates": 0, "hard_stops": 0, "below_cut": 0, "eligible": 0,
              "prepared_today": 0, "waiting": 0, "not_checked": 0}
    eligible = set(order)
    for key in ids:
        extra = extras.get(key) or {}
        why = str(extra.get("not_today") or extra.get("next") or "")
        if key in written:
            state = "prepared today"
        elif extra.get("not_today") and why.startswith("weak match"):
            state = "below the cut: " + why
            counts["below_cut"] += 1
        elif extra.get("not_today"):
            state = "hard stop: " + why
            reason = why.split(":", 1)[-1].strip()[:60] or "other"
            hard[reason] = hard.get(reason, 0) + 1
            counts["hard_stops"] += 1
        elif "employer" in why:
            state = "waiting: one job per employer a day"
            counts["duplicates"] += 1
            eligible.add(key)
        elif extra.get("carry"):
            state = "waiting: plan limit"
            eligible.add(key)
        elif "prepared; letter" in why:
            state = "prepared, letter when she starts it"
            eligible.add(key)
        elif key in eligible:
            state = "eligible, waiting"
        elif checked and key not in checked:
            state = "waiting: not checked yet"
            counts["not_checked"] += 1
        else:
            state = "eligible, waiting"
            eligible.add(key)
        old = queue.get(key) or {}
        queue[key] = {"state": state, "since": old.get("since") if old.get("state") == state else now,
                      "first_seen": old.get("first_seen") or now, "last_run": now}
    counts["eligible"] = len(eligible)
    counts["prepared_today"] = sum(1 for key in ids if key in written)
    counts["waiting"] = sum(1 for key in eligible if key not in written)
    counts["hard_stops_by_reason"] = dict(sorted(hard.items(), key=lambda item: -item[1]))
    counts["search_skipped"] = int((search or {}).get("skipped") or 0)
    counts["open_in_queue"] = sum(1 for item in queue.values() if item.get("state") in OPEN_STATES)
    write_json(path, queue)
    return counts


def reconcile_line(counts: Mapping[str, Any]) -> str:
    if not counts:
        return ""
    reasons = ", ".join(f"{reason} {number}" for reason, number in list((counts.get("hard_stops_by_reason") or {}).items())[:4])
    return (f"Reconciliation: found {counts.get('found', 0)}, one-per-employer duplicates {counts.get('duplicates', 0)}, "
            f"hard stops {counts.get('hard_stops', 0)}" + (f" ({reasons})" if reasons else "") +
            f", below the cut {counts.get('below_cut', 0)}, not checked yet {counts.get('not_checked', 0)}, "
            f"eligible {counts.get('eligible', 0)}, prepared today {counts.get('prepared_today', 0)}, waiting "
            f"{counts.get('waiting', 0)} (open in the queue: {counts.get('open_in_queue', 0)}).")


def averages(folder: Path) -> dict[str, int]:
    """Tokens of one letter (all its sessions), one form and one check, from her earlier runs."""
    found = dict(DEFAULT_TOKENS)
    try:   # a letter: all its sessions (a second session counts too)
        letters: dict[str, int] = {}
        for line in (Path(folder) / "out" / "writer_usage.jsonl").read_text(encoding="utf-8").splitlines()[-300:]:
            record = json.loads(line) if line.strip().startswith("{") else {}
            if record.get("kind") == "session" and int(record.get("tokens") or 0) > 0:
                key = f"{record.get('application_id')}|{str(record.get('time') or '')[:13]}"
                letters[key] = letters.get(key, 0) + int(record["tokens"])
        if letters:
            values = list(letters.values())[-30:]
            found["letter"] = int(sum(values) / len(values))
    except (OSError, ValueError):
        pass
    for kind, name, test in (("form", "form_usage.jsonl", lambda record: int(record.get("position") or 1) > 1
                              or not record.get("forms_in_session")),
                             ("form_start", "form_usage.jsonl", lambda record: int(record.get("position") or 0) == 1),
                             ("check", "check_usage.jsonl", lambda record: record.get("by") == "haiku")):
        try:
            lines = (Path(folder) / "out" / name).read_text(encoding="utf-8").splitlines()[-200:]
        except OSError:
            continue
        values = []
        for line in lines:
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if test(record) and int(record.get("tokens") or 0) > 0:
                values.append(int(record["tokens"]))
        if values:
            found[kind] = int(sum(values[-30:]) / len(values[-30:]))
    return found


# ------------------------------------------------------------------------------------------------------ the run

class Run:
    def __init__(self, folder: Path, client: Client, *, clock=time.monotonic, sleep=time.sleep, limits=None) -> None:
        self.folder, self.client, self.clock, self.sleep = Path(folder), client, clock, sleep
        self.limits = {**LIMITS, **(limits or {})}
        self.started = clock()
        self.log: list[str] = []

    def note(self, text: str) -> None:
        self.log.append(time.strftime("%H:%M:%S ") + text)

    def left(self, step: str) -> float:
        return min(self.limits[step], self.limits["run"] - (self.clock() - self.started))

    def status(self, ids: list[str]) -> dict[str, Any]:
        return self.client.get("api/daily-status?ids=" + ",".join(ids))

    def one(self, application_id: str) -> dict[str, Any]:
        return self.status([application_id])["packages"].get(application_id) or {}

    def wait(self, step: str, ready: Callable[[], bool]) -> bool:
        deadline = self.clock() + max(0.0, self.left(step))
        while True:
            try:
                if ready():
                    return True
            except DailyError as error:
                self.note(f"{step}: {error}")
            if self.clock() >= deadline:
                return False
            self.sleep(POLL)

    def close_unanswered(self) -> None:
        """A question of an earlier run that got no answer counts as "later" (one question per job, ever)."""
        try:
            packages = self.status([])["packages"]
        except DailyError as error:
            self.note(f"earlier questions: {error}")
            return
        for application_id, item in packages.items():
            if item.get("asked") and not (item.get("answer") or {}).get("answer") \
                    and item.get("status") not in {"submitted", "skipped", "expired"}:
                try:
                    self.client.post("api/daily-answer", {"id": application_id, "answer": "later", "by": "no answer"})
                except DailyError as error:
                    self.note(f"answer {application_id}: {error}")

    def prepare(self, jobs: int, max_ads: int = 0) -> list[str]:
        try:
            before = set(self.status([])["packages"])
        except DailyError as error:
            self.note(f"prepare skipped: {error}")
            return []
        started = self.clock()
        try:
            self.client.post("api/task", {"name": "prepare", "limit": max(1, jobs), "max_ads": max(0, max_ads)})
        except DailyError as error:
            self.note(f"prepare not started: {error}")
        finished = self.wait("prepare", lambda: not self.status(["-"])["task"].get("running"))
        if not finished:
            self.note("prepare did not finish within its time limit; the jobs found so far are used")
        self.search_minutes = round((self.clock() - started) / 60, 1)
        try:
            status = self.status([])
            after = status["packages"]
            self.search = search_counts((status.get("task") or {}).get("search") or "")
        except DailyError as error:
            self.note(f"prepare: {error}")
            return []
        carry = [key for key in carried(self.folder) if (after.get(key) or {}).get("status") == "needs_hook"
                 and not (after.get(key) or {}).get("letter")]
        anyway = [key for key, item in after.items() if item.get("fit_override") and item.get("status") == "needs_hook"
                  and not item.get("letter") and not item.get("answer")]
        # Jobs left out before are judged again with her current settings (My search, HQ 2026-12-13).
        again = [item["id"] for item in latest(self.folder).get("not_today") or []
                 if (after.get(item["id"]) or {}).get("status") == "needs_hook" and not (after.get(item["id"]) or {}).get("answer")
                 and not (after.get(item["id"]) or {}).get("letter")]
        fresh = [key for key, item in after.items() if key not in before and item.get("status") == "needs_hook"]
        waiting = [key for key, item in after.items() if key in before and item.get("status") == "needs_hook"
                   and item.get("confirmed") and not item.get("answer")]   # confirmed earlier, letter not written yet
        # Every job prepared before and still open without a letter or an answer competes again with the new ones
        # (Farzad's plan of 2026-12-13: ten per run, the best not yet handled); none is prepared twice.
        earlier = [key for key, item in after.items() if key in before and item.get("status") == "needs_hook"
                   and not item.get("letter") and not item.get("answer")]
        # A job she added by hand (Manual job links) is hers: it goes to the front of the run, whatever its title
        # (HQ 2026-12-13, item 6). It is not new work on top: it takes a place of the run like any other job.
        hand = [key for key, item in after.items() if item.get("manual") and item.get("status") == "needs_hook"
                and not item.get("letter") and not item.get("answer")]
        fresh = [key for key in fresh if key not in hand][:max(jobs - len(hand), 0)]
        self.fresh = set(fresh) | set(key for key in hand if key not in before)
        taken = []
        for key in hand + waiting + carry + anyway + fresh + again + earlier:
            if key not in taken:
                taken.append(key)
        return taken

    def fill(self, application_id: str, extras: dict[str, dict], connected: bool) -> dict[str, Any]:
        """Open the form so the extension fills it (no tokens); the form's state, or {} when there is none."""
        info = self.one(application_id)
        if info.get("route") == "form" and not connected:
            extras[application_id] = {"fill_problem": "the browser extension is not connected (Chrome or Edge with "
                                                      "jobfilter is not open)", "browser_help": True}
            return {}
        try:
            opened = self.client.post("api/daily-open", {"id": application_id})
        except DailyError as error:
            extras[application_id] = {"fill_problem": str(error)}
            return {}
        if opened.get("route") == "email":
            extras[application_id] = {"draft": opened.get("draft") or "", "draft_reason": opened.get("reason") or ""}
            return {}
        before = (info.get("form_state") or {}).get("at")
        filled = self.wait("fill", lambda: bool(self.one(application_id).get("form_state")))
        if not filled:
            extras[application_id] = {"fill_problem": f"the extension did not fill the form within "
                                                      f"{int(self.limits['fill'])} s", "browser_help": True}
            self.note(f"form {application_id}: no fill result")
            return {}
        extras.get(application_id, {}).pop("fill_problem", None)
        return self.one(application_id).get("form_state") or {}

    def forms_first(self, ids: list[str], extras: dict[str, dict], connected: bool) -> list[str]:
        """Fill each form before any letter: a form that needs a login, an account or a CAPTCHA gets no letter now."""
        writable = []
        for application_id in ids:
            form = self.fill(application_id, extras, connected) if connected else {}
            found = blocker(str(form.get("reason") or ""))
            if found in HARD:
                extras[application_id] = {"hard": found}
                self.note(f"form {application_id}: needs {found}; no letter")
                continue
            writable.append(application_id)
        return writable

    def letters(self, ids: list[str]) -> None:
        for application_id in ids:
            try:
                self.client.post("api/daily-write", {"id": application_id})
            except DailyError as error:
                self.note(f"letter {application_id}: {error}")
                continue
            done = self.wait("letter", lambda: str((self.one(application_id).get("letter_state") or {}).get("state") or "")
                             != "writing")
            if not done:
                self.note(f"letter {application_id}: not ready within {int(self.limits['letter'])} s")

    def check(self, ids: list[str], config, packages: dict[str, dict], extras: dict[str, dict],
              need: int | None = None, floor: int = 0) -> list[str]:
        """The cheap check (Claude Haiku, one request per job): the jobs that pass, in the order given. With ``need``
        (HQ 14 Dec, tokens) the check stops once that many passing jobs reach the run's minimum chance: a job this
        run cannot prepare is not checked; it waits unlisted and competes again next run."""
        from . import fitcheck
        dirs = _package_dirs(self.folder)
        passed = []
        enough = 0
        for position, application_id in enumerate(ids):
            if need is not None and enough >= need:
                left = [key for key in ids[position:] if not (packages.get(key) or {}).get("manual")]
                for key in left:   # HQ 15 Dec, item 10: never unlisted; it waits for the check under Next
                    extras.setdefault(key, {})["next"] = "waits for the check (this run had enough good jobs)"
                if left:
                    self.note(f"{len(left)} job(s) not checked: this run has enough good jobs; they wait for the next run")
                    break
            info = packages.get(application_id) or {}
            folder = dirs.get(application_id)
            if folder is None:
                continue
            self.checked = getattr(self, "checked", set()) | {application_id}
            if info.get("fit_override"):
                passed.append(application_id)
                continue
            try:
                verdict = fitcheck.check(folder, config)   # reuses its verdict while her settings are unchanged
            except Exception as error:  # noqa: BLE001
                if is_signed_out(error):
                    raise SignedOut(str(error)) from error
                # A check that could not run never counts as passed; the job is judged again next run.
                self.note(f"check {application_id}: {str(error)[:160]}")
                extras[application_id] = {"not_today": f"the check could not run ({str(error)[:120]}); it runs again next time"}
                continue
            if verdict.get("skip"):
                # English in the app and in Today.md; the German reason stays in fit_check.json (HQ 13 Dec late, 4e).
                knockout = verdict.get("knockout_en") or verdict.get("knockout")
                why = ("knock-out: " + knockout) if knockout else verdict.get("reason_en") or verdict.get("reason") or "not a fit"
                if info.get("manual"):
                    # She chose this job herself: the check's reason is shown, the job is prepared anyway.
                    extras.setdefault(application_id, {})["chosen"] = f"you added it yourself; the check says: {why}"
                    passed.append(application_id)
                    continue
                extras[application_id] = {"not_today": why}
                continue
            if verdict.get("decision") == "review" and not info.get("manual"):
                # HQ 15 Dec, item 10: a hard stop the check could not prove is REVIEW: visible, not written alone.
                extras[application_id] = {"next": "review: " + str(verdict.get("overruled") or "an unproven hard stop")
                                                  + "; Write and fill now if it fits you"}
                continue
            if verdict.get("requirements"):
                try:
                    fitcheck.rerate(folder, config, verdict["requirements"])
                except Exception as error:  # noqa: BLE001
                    self.note(f"rating {application_id}: {str(error)[:160]}")
            passed.append(application_id)
            if need is not None:
                try:
                    score = self.one(application_id).get("chance")
                except DailyError:
                    score = None
                if not isinstance(score, (int, float)) or score >= floor:
                    enough += 1
        return passed

    def forms(self, ids: list[str], config, extras: dict[str, dict], mode: str = "fill") -> dict[str, dict]:
        """The forms of these jobs in one Claude in Chrome session (form_filler: claude), the app's extension
        uploading the files beside it; an e-mail job gets its draft instead. Results merged per job."""
        from . import formfill, sitenotes
        from .agentwriter import write_json
        since = time.strftime("%Y-%m-%dT%H:%M:%S")
        sitenotes.backfill(self.folder)
        forms = []
        site_searches, searching = 0, {}
        for application_id in ids:
            info = self.one(application_id)
            if info.get("route") == "email":
                try:
                    opened = self.client.post("api/daily-open", {"id": application_id})
                    extras.setdefault(application_id, {}).update(
                        {"draft": opened.get("draft") or "", "draft_reason": opened.get("reason") or ""})
                except DailyError as error:
                    extras.setdefault(application_id, {})["fill_problem"] = str(error)
                continue
            try:
                data = self.client.post("api/form-data", {"id": application_id})
            except DailyError as error:
                extras.setdefault(application_id, {})["form_result"] = {"stopped_at": "error", "why": str(error)[:200]}
                continue
            folder = _package_dirs(self.folder).get(application_id)
            # She signed in on this job's page and pressed "Signed in, fill now": the form session runs this once,
            # on that page in her signed-in Chrome, with no search on the employer's site (Farzad, 2026-12-19). The
            # run still stops at consent, CAPTCHA and send.
            signed_in = os.environ.get("JOBFILTER_SIGNED_IN") == application_id
            if (not signed_in and data.get("link_kind") == "job board" and "arbeitsagentur.de" in str(data.get("url") or "")
                    and folder is not None and site_searches < SITE_SEARCHES_PER_RUN and mode == "fill"):
                homepage = site_search_for(self.folder, folder, data.get("employer"))
                if homepage:
                    # One Haiku step looks for the job on the employer's own site (HQ 13 Dec night): at most
                    # SITE_SEARCHES_PER_RUN jobs per run, the result kept per employer for SITE_DAYS days.
                    site_searches += 1
                    data = self.client.post("api/form-data", {"id": application_id})
                    data["find_on_site"] = {"homepage": homepage, "title": data.get("title")}
                    searching[application_id] = str(data.get("employer") or "")
            if (not signed_in and data.get("link_kind") == "job board"
                    and "arbeitsagentur.de" in str(data.get("url") or "")):
                # No employer link and no e-mail in the package: the contact is behind the Arbeitsagentur CAPTCHA,
                # so no Claude session is started for it (HQ 2026-12-13, no tokens).
                result = {"stopped_at": "captcha", "why": "only an Arbeitsagentur link: CAPTCHA expected",
                          "url": data.get("url"), "tokens": 0, "skipped": True}
                if mode == "fill":
                    result.update(_open_for_her(self.client, application_id,
                                                "Bewerben über die Jobbörse der Agentur für Arbeit (mit ihrem Login)"))
                folder = _package_dirs(self.folder).get(application_id)
                if folder is not None:
                    write_json(folder / ("form_result.json" if mode == "fill" else "send_result.json"), result)
                extras.setdefault(application_id, {})["form_result"] = result
                continue
            note = None if signed_in else sitenotes.lookup(self.folder, data.get("url"))
            if note:
                # What this site needs is known (out/site_notes.json): no form session for it (HQ 2026-12-13).
                where = sitenotes.domain(data.get("url"))
                result = {"stopped_at": note["need"], "url": data.get("url"), "tokens": 0, "skipped": True,
                          "why": f"{where} needs {sitenotes.NEEDS[note['need']]} (seen {note.get('seen')})"}
                if mode == "fill":
                    result.update(_open_for_her(self.client, application_id,
                                                f"{where}: {sitenotes.NEEDS[note['need']]}, then fill the form"))
                folder = _package_dirs(self.folder).get(application_id)
                if folder is not None:
                    write_json(folder / ("form_result.json" if mode == "fill" else "send_result.json"), result)
                extras.setdefault(application_id, {})["form_result"] = result
                continue
            if mode == "send":   # review 3 P1-B: the send session compares the page with what the fill saw
                filled = _package_dirs(self.folder).get(application_id)
                try:
                    seen = json.loads((filled / "form_result.json").read_text(encoding="utf-8")).get("required_seen")
                except Exception:  # noqa: BLE001 - no record: the session reads the page as it is
                    seen = None
                if seen:
                    data["required_seen"] = list(seen)
            forms.append(data)
        if not forms:
            return {}
        # The career-page searches come last (HQ 14 Dec): a search stopped at its cap ends no other form.
        forms = [item for item in forms if not item.get("find_on_site")] + [item for item in forms if item.get("find_on_site")]
        results = formfill.fill_all(forms, config, mode=mode, base_url=self.client.url)
        noted = sitenotes.record(self.folder, results, {str(item.get("id")): str(item.get("url") or "") for item in forms})
        if noted:
            self.note("site notes: " + ", ".join(noted))
        dirs = _package_dirs(self.folder)
        for application_id, employer in searching.items():
            if not (results.get(application_id) or {}).get("not_searched"):
                site_search_done(self.folder, dirs.get(application_id), employer, results.get(application_id) or {})
        for application_id, result in results.items():
            folder = dirs.get(application_id)
            if folder is not None:
                result = formfill.merge(result, formfill.uploads_since(folder, since))
                sent_files = next((item.get("files") or {} for item in forms if str(item.get("id")) == application_id), {})
                result["files"] = formfill.per_file(sent_files, result)
                try:   # every answered question with its source, for the same question later (HQ 14 Dec, C.10)
                    from . import formquestions
                    unexplained = formquestions.summary([result])["empty_without_reason"]
                    if unexplained:
                        # A required field left empty without a reason: listed as waiting for her, with that said.
                        result.setdefault("questions", [])
                        result["questions"] += [{"label": label, "required": True, "status": "waiting", "answer": "",
                                                 "source": "", "why": "left empty by the form session without a reason"}
                                                for label in unexplained]
                    entry = next((item for item in forms if str(item.get("id")) == application_id), {})
                    wrong = formquestions.source_check(result, entry)   # review 3 P1-B: answers against sources
                    if wrong:
                        self.note(f"form {application_id}: answer not found in its source for " + ", ".join(wrong[:4]))
                    open_now = formquestions.check_record(result)   # HQ review P1.7: required controls read again
                    if open_now:
                        self.note(f"form {application_id}: no answer record for " + ", ".join(open_now[:4]))
                    formquestions.remember(self.folder, application_id, result.get("questions") or [])
                except Exception as error:  # noqa: BLE001
                    self.note(f"form answers {application_id}: {str(error)[:120]}")
                write_json(folder / ("form_result.json" if mode == "fill" else "send_result.json"), result)
                if mode == "fill":
                    from . import quality
                    quality.refresh_attachments(folder)
            results[application_id] = result
            extras.setdefault(application_id, {})["form_result"] = result
            if result.get("stopped_at") in {"unavailable", "permission"}:
                extras[application_id]["browser_help"] = True
        return results

    def forms_again(self, ids: list[str], extras: dict[str, dict], connected: bool) -> None:
        """With the letter written: the form filled again (now with the letter), or the e-mail draft built."""
        for application_id in ids:
            info = self.one(application_id)
            if not info.get("letter") or (info.get("review") or {}).get("letter_hold"):
                continue                       # no letter or open marks: it goes to FOR HER as it is
            self.fill(application_id, extras, connected)


def everyone_so_far(ids: list[str], queue: list[str]) -> list[str]:
    """Every job of the run, for its token count so far (the order does not matter)."""
    return list(dict.fromkeys([*ids, *queue]))


def usage(folder: Path, ids: list[str], since: str = "") -> dict[str, int]:
    """Tokens of this run (out/writer_usage.jsonl and out/check_usage.jsonl, out/form_usage.jsonl): every letter
    session, also failed and second ones; the fit checks; the forms."""
    total = {"letters": 0, "letter_cache_writes": 0, "letter_cache_reads": 0, "sessions": 0,
             "checks": 0, "check_count": 0, "forms": 0, "form_count": 0}
    wanted = set(ids)

    def lines(name: str):
        try:
            text = (folder / "out" / name).read_text(encoding="utf-8")
        except OSError:
            return []
        found = []
        for line in text.splitlines():
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if record.get("application_id") in wanted and str(record.get("time") or "") >= since:
                found.append(record)
        return found

    letters = lines("writer_usage.jsonl")
    sessions = [record for record in letters if record.get("kind") == "session"]
    for record in sessions or [record for record in letters if record.get("kind") in {None, "letter"}]:
        total["letters"] += int(record.get("tokens") or 0)
        usage_ = record.get("usage") or {}
        total["letter_cache_writes"] += int(usage_.get("cache_creation_input_tokens") or 0)
        total["letter_cache_reads"] += int(usage_.get("cache_read_input_tokens") or 0)
        total["sessions"] += 1
    for record in lines("check_usage.jsonl"):
        total["checks"] += int(record.get("tokens") or 0)
        total["check_count"] += 1
    for record in lines("form_usage.jsonl"):
        total["forms"] += int(record.get("tokens") or 0)
        total["form_count"] += 1
    return total


def salary_note(config) -> str:
    """"" when her salary is confirmed (or she gave none), else the line for the phone question."""
    from .profilecheck import _yaml, salary_confirmed
    docs = Path(config.job_documents_dir)
    profile = _yaml(Path(getattr(config, "applicant_profile_path", docs / "bewerberprofil.yaml")))
    bank_path = getattr(config, "answer_bank_path", None)
    facts = _yaml(Path(bank_path) if bank_path else docs / "antworten.yaml").get("facts") or {}
    wording = facts.get("salary") if isinstance(facts, dict) else None
    bank_value = (wording.get("de") or wording.get("en")) if isinstance(wording, dict) else ""
    salary = str(bank_value or profile.get("salary") or profile.get("salary_expectation") or "").strip()
    if not salary or salary_confirmed(docs):
        return ""
    return f"The salary in the letters and forms ({salary}) is provisional until you confirm it."


SHOWN = "shown_not_today.json"


def shown_not_today(folder: Path) -> set[str]:
    try:
        return set(json.loads((_daily_dir(folder) / SHOWN).read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return set()


def save_shown_not_today(folder: Path, shown: set[str]) -> None:
    from .agentwriter import write_json
    write_json(_daily_dir(folder) / SHOWN, sorted(shown))


def lists_of(ids: list[str], packages: dict[str, dict], extras: dict[str, dict]) -> dict[str, list]:
    lists: dict[str, list] = {name: [] for name in LISTS}
    for application_id in ids:
        info = {**(packages.get(application_id) or {}), **extras.get(application_id, {})}
        if not info.get("title"):
            lists["failed"].append({"id": application_id, "why": "the package could not be read"})
            continue
        if info.get("unlisted"):
            continue
        if info.get("not_today"):
            name, why = "not_today", str(info["not_today"])
        elif info.get("next"):
            name, why = "next", str(info["next"])
        else:
            name, why = sort_package(application_id, info)
        record = info.get("quality") or {}
        if info.get("gate") and name == "ready":
            name, why = "for_her", "not ready: " + str(info["gate"])   # HQ 15 Dec, item 1 (submission_allowed)
        elif info.get("gate") and record.get("blocked") and name in {"failed", "for_her"}:
            why = str(info["gate"])
        elif record.get("blocked") and name in {"ready", "for_her"}:
            # HQ review P0.4: a critical failure blocks the job whatever its score and is shown first.
            name, why = "for_her", "blocked: " + str(record.get("line") or "")
        elif name == "ready" and record and not record.get("ok"):
            name, why = "for_her", "quality: " + str(record.get("line") or "")
        elif name == "ready" and record.get("needs_her"):
            # HQ 14 Dec (B.7): a term she has is still in neither the CV nor the letter after the repair passes.
            name, why = "for_her", "needs her: " + ", ".join(record["needs_her"][:4]) + " not in the CV or the letter"
        if not name:
            continue
        entry = {"id": application_id, "employer": info.get("employer"), "title": info.get("title"),
                 "letter": info.get("letter") or "", "url": info.get("url") or "", "why": why}
        if (info.get("quality") or {}).get("line"):
            entry["quality"] = info["quality"]["line"]
        if (info.get("quality") or {}).get("numbers"):
            from .quality import numbers_line
            entry["coverage"] = numbers_line(info["quality"]["numbers"])   # HQ review P0.2: numerator/denominator
        elif (info.get("quality") or {}).get("coverage"):
            from .quality import coverage_line
            entry["coverage"] = coverage_line(info["quality"]["coverage"])
        if info.get("chosen"):
            entry["chosen"] = str(info["chosen"])
        for key in ("draft", "browser_help", "confirmation", "chance"):
            if info.get(key) is not None and info.get(key) != "" and info.get(key) is not False:
                entry[key] = info[key]
        lists[name].append(entry)
    for name in LISTS:   # best first; under FOR HER the e-mails she only opens and sends come first (HQ 13 Dec late)
        lists[name].sort(key=lambda item: (not str(item.get("why") or "").startswith("e-mail ready"),
                                           -(item.get("chance") if isinstance(item.get("chance"), (int, float)) else 0)))
    lists["for_her"].sort(key=lambda entry: not str(entry.get("why") or "").startswith("blocked:"))
    return lists


# ------------------------------------------------------------------------------------------------------ files

def _daily_dir(folder: Path) -> Path:
    path = Path(folder) / "out" / "daily"
    path.mkdir(parents=True, exist_ok=True)
    return path


def save(folder: Path, summary: dict[str, Any]) -> Path:
    from .agentwriter import write_json
    try:   # named by the run's start, so "every 5 hours" counts from the start
        started = time.strptime(str(summary.get("time") or "")[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        started = time.localtime()
    path = summary.get("file") or str(_daily_dir(folder) / time.strftime("run_%Y%m%d-%H%M%S.json", started))
    summary["file"] = path
    write_json(Path(path), summary)
    today(folder, summary)
    return Path(path)


def latest(folder: Path) -> dict[str, Any]:
    try:
        files = sorted(_daily_dir(folder).glob("run_*.json"))
        return json.loads(files[-1].read_text(encoding="utf-8")) if files else {}
    except (OSError, ValueError):
        return {}


def _manifests(folder: Path) -> dict[str, dict]:
    found = {}
    for path in (Path(folder) / "out" / "applications").glob("*/application.json"):
        try:
            manifest = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        found[str(manifest.get("application_id") or "")] = manifest
    return found


def refreshed(folder: Path, summary: dict[str, Any]) -> dict[str, Any]:
    """The last run's lists with the answers and sends recorded since (read from the packages on disk)."""
    if not summary:
        return summary
    manifests = _manifests(folder)
    entries = {item["id"]: item for name in LISTS for item in summary.get(name) or []}
    lists: dict[str, list] = {name: [] for name in LISTS}
    for application_id, item in entries.items():
        manifest = manifests.get(application_id) or {}
        answer = manifest.get("daily_answer") or {}
        status = manifest.get("submission_status")
        if status == "submitted" or manifest.get("send_confirmation"):
            lists["sent"].append({**item, "why": "", "confirmation": manifest.get("send_confirmation") or item.get("confirmation", "")})
        elif answer.get("answer") == "no" or status in {"skipped", "expired"}:
            continue
        elif manifest.get("fit_override") and item in (summary.get("not_today") or []):
            lists["next"].append({**item, "why": "you chose Apply anyway: written in the next run"})
        elif answer.get("answer"):
            name, why = sort_package(application_id, {"answer": answer, "status": status})
            lists[name].append({**item, "why": why})
        else:
            lists[next(name for name in LISTS if item in (summary.get(name) or []))].append(item)
    return {**summary, **lists}


def latest_summary(config) -> dict[str, Any]:
    folder = Path(config.application_output_dir).resolve().parents[1]
    summary = refreshed(folder, latest(folder))
    return {**summary, "counts": headline(summary)} if summary else summary


def _link(path: str) -> str:
    return Path(path).resolve().as_uri() if path else ""


def headline(summary: dict[str, Any]) -> list[str]:
    """The counts in plain words at the top of Today.md."""
    search = summary.get("search") or {}
    lines = []
    if search.get("read") is not None:
        lines.append(f"The search read {search['read']} ads, kept {search['kept']} and left out {search['skipped']} "
                     f"({search.get('run_minutes') or search.get('minutes')} minutes).")
    good, auto = int(summary.get("good") or 0), int(summary.get("auto") or 0)
    found = len(summary.get("jobs") or [])
    left_out = len(summary.get("not_today") or [])
    if found:
        lines.append(f"{good} good job{'s' if good != 1 else ''} today, of {found} found; {left_out} not for you today. "
                     f"{auto} were prepared completely, the rest wait under \u201eNext\u201c.")
    elif summary.get("time"):
        lines.append("No new job today.")
    asked = summary.get("form_questions") or {}
    if asked.get("seen"):
        lines.append(f"Form questions: {asked['seen']} seen, {asked['answered']} answered, {len(asked.get('waiting') or [])} "
                     "waiting for you (each with its reason in the job's form result).")
    budget = summary.get("budget") or {}
    if budget:
        lines.append(f"Token budget reached ({int(budget.get('used') or 0):,} of {int(budget.get('budget') or 0):,}): "
                     "no new job was prepared after that; the good jobs left wait for the next run.")
    if summary.get("reconciliation"):
        lines.append(reconcile_line(summary["reconciliation"]))
    if emails_line(summary):
        lines.append(emails_line(summary).capitalize() + " (they are listed first under FOR HER; the app never sends e-mail).")
    return lines


def _entry(item: dict[str, Any]) -> str:
    parts = [f"**{item.get('employer') or item['id']}**, {item.get('title') or ''}"]
    if isinstance(item.get("chance"), (int, float)):
        parts.append(f"chance {int(item['chance'])}")
    if item.get("letter"):
        parts.append(f"[letter]({_link(item['letter'])})")
    if item.get("draft"):
        parts.append(f"[e-mail draft]({_link(item['draft'])})")
    if item.get("url"):
        parts.append(f"[form]({item['url']})")
    if item.get("why"):
        parts.append(item["why"])
    if item.get("quality") and not str(item.get("why") or "").startswith("quality"):
        parts.append("quality: " + str(item["quality"]))
    if item.get("confirmation"):
        parts.append(f"confirmation: \u201e{item['confirmation']}\u201c")
    if item.get("coverage"):
        parts.append(str(item["coverage"]))   # HQ 14 Dec 15:20: her terms and all of the ad's, CV and letter apart
    return "- " + " \u00b7 ".join(parts)


def _tokens_line(tokens: dict[str, Any]) -> str:
    return (f"checks {int(tokens.get('checks', 0)):,} ({tokens.get('check_count', 0)}), letters {int(tokens.get('letters', 0)):,} "
            f"({tokens.get('sessions', 0)} session(s)), forms {int(tokens.get('forms', 0)):,} ({tokens.get('form_count', 0)})")


def run_section(summary: dict[str, Any], number: int) -> list[str]:
    """One run of the day: its time, counts, lists, quality, reading and tokens."""
    from .quality import NAMES
    start = str(summary.get("time") or "")[11:16]
    counts = {name: len(summary.get(name) or []) for name in LISTS}
    lines = [f"## Run {number} at {start}: {counts['ready']} ready, {counts['sent']} sent, {counts['for_her']} for you, "
             f"{counts['not_today']} left out", "", *headline(summary), ""]
    for name in ("sent", "ready", "for_her", "next", "not_today", "failed"):
        items = summary.get(name) or []
        if not items:
            continue
        lines += [f"### {TITLES[name]}: {len(items)}", "", *[_entry(item) for item in items], ""]
    record = summary.get("quality") or {}
    if record.get("checked"):
        lines += [f"Quality: {record['ok']} of {record['checked']} applications passed at least 8 of 10 checks"
                  + (f"; failed most often: {'; '.join(NAMES.get(name, name) for name in record.get('failed_most') or [])}"
                     if record.get("failed_most") else "") + ".", ""]
    if summary.get("reading"):
        lines += ["### What a recruiter would notice (Claude Sonnet, the three weakest and the three best)", ""]
        for item in summary["reading"]:
            lines.append(f"- **{item.get('employer')}**, {item.get('title')} ({item.get('score')}):")
            lines += [f"  {line}" for line in item.get("lines") or []]
        lines.append("")
    lines += [f"Tokens of this run: {_tokens_line(summary.get('tokens') or {})}. Expected before writing: "
              f"{int(summary.get('estimate') or 0):,}.", ""]
    if summary.get("log"):
        lines += ["<details><summary>Log</summary>", "", *[f"- {line}" for line in summary["log"]], "", "</details>", ""]
    return lines


def today(folder: Path, summary: dict[str, Any]) -> Path:
    """Today.md: one page for the day (HQ 2026-12-13): the day's totals on top, then a section per run, newest
    first. Each run's lists are read again from the packages, so answers and sends since then show."""
    from .agentwriter import write_text
    day = str(summary.get("time") or time.strftime("%Y-%m-%dT"))[:10].replace("-", "")
    runs = []
    for path in runs_of(folder, day):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if str(Path(str(data.get("file") or path))) == str(Path(str(summary.get("file") or ""))):
            data = summary
        runs.append(refreshed(folder, data))
    if summary.get("file") and all(str(item.get("file")) != str(summary.get("file")) for item in runs):
        runs.append(summary)
    total = {name: sum(len(run.get(name) or []) for run in runs) for name in LISTS}
    tokens: dict[str, int] = {}
    for run in runs:
        for key, value in (run.get("tokens") or {}).items():
            if isinstance(value, (int, float)):
                tokens[key] = tokens.get(key, 0) + int(value)
    date = f"{day[:4]}-{day[4:6]}-{day[6:]}"
    lines = [f"# Today, {date}", ""] + ([f"**{SIGNED_OUT}**", ""] if runs and runs[-1].get("signed_out") else []) + [
             f"{len(runs)} run{'s' if len(runs) != 1 else ''} today. Applications ready: {total['ready']}, sent: "
             f"{total['sent']}, for you: {total['for_her']}, left out: {total['not_today']}, next: {total['next']}.",
             f"Tokens today: {_tokens_line(tokens)}.", ""]
    for number, run in sorted(enumerate(runs, 1), key=lambda pair: pair[0], reverse=True):
        lines += run_section(run, number)
    return write_text(Path(folder) / "Today.md", "\n".join(lines) + "\n")


# ------------------------------------------------------------------------------------------------------ steps

def run(folder: Path, client: Client, jobs: int, config=None, **kwargs) -> dict[str, Any]:
    """The morning run. Search up to daily_prepare jobs; the cheap check leaves out the jobs that do not fit; the rest
    are rated and ordered, best first; jobs below daily_min_chance are never used to fill places. The best daily_auto
    get letter, CV and form (best first); the others wait in "Next, when you are here" without tokens. A plan limit
    ends the writing, never the run."""
    held = hold_run(folder)
    if held:
        return {"skipped": held}
    try:
        problem = signed_in_problem() if config is not None else ""
        if problem:
            return signed_out(folder, problem, time.strftime("%Y-%m-%dT%H:%M:%S"))
        try:
            return _run(folder, client, jobs, config, **kwargs)
        except SignedOut as error:
            return signed_out(folder, str(error), time.strftime("%Y-%m-%dT%H:%M:%S"))
    finally:
        release_run(folder)


def signed_out(folder: Path, why: str, since: str) -> dict[str, Any]:
    """The run stops: nothing more is prepared, no unchecked job is listed as good; Today.md says it on top."""
    summary = {"time": since, "jobs": [], **{name: [] for name in LISTS}, "signed_out": True,
               "tokens": {}, "log": [f"{time.strftime('%H:%M:%S')} {SIGNED_OUT} ({why[:200]})"]}
    save(folder, summary)
    return summary


def _run(folder: Path, client: Client, jobs: int, config=None, **kwargs) -> dict[str, Any]:
    daily = Run(folder, client, **kwargs)
    daily.search, daily.search_minutes, daily.fresh = {}, 0.0, set()
    daily.budget = {}
    daily.questions = {}
    since = time.strftime("%Y-%m-%dT%H:%M:%S")
    claude_forms = config is not None and str(getattr(config, "form_filler", "extension")) == "claude"
    auto_count = int(getattr(config, "daily_auto", jobs)) if config is not None else jobs
    prepare_count = int(getattr(config, "daily_prepare", jobs)) if config is not None else jobs
    daily.close_unanswered()
    if config is not None:
        try:
            from .profilecheck import check as profile_check
            for line in profile_check(config):
                daily.note(line)
        except Exception as error:  # noqa: BLE001 - a question for her never stops the run
            daily.note(f"profile check: {str(error)[:120]}")
    ids = daily.prepare(prepare_count, int(getattr(config, "daily_read_limit", 0) or 0) if config is not None else 0)
    daily.note(f"{len(ids)} job(s) found")
    extras: dict[str, dict] = {}
    try:
        packages = daily.status(ids)["packages"] if ids else {}
    except DailyError as error:
        daily.note(f"status: {error}")
        packages = {}
    floor = int(getattr(config, "daily_min_chance", 0) or 0) if config is not None else 0
    if config is not None:
        # Check the likeliest jobs first and only as many as this run can prepare (HQ 14 Dec): her own jobs, then the
        # best chance before the check; one job per employer a day, so a second one of an employer is not checked.
        def before(key: str) -> tuple:
            info = packages.get(key) or {}
            score = info.get("chance")
            return (0 if info.get("manual") else 1, -(score if isinstance(score, (int, float)) else 0))
        taken, ordered, second = employers_today(folder), [], []
        for key in sorted(ids, key=before):
            name = employer_key((packages.get(key) or {}).get("employer"))
            if name and name in taken and not (packages.get(key) or {}).get("manual"):
                second.append(key)
                continue
            if name:
                taken.add(name)
            ordered.append(key)
        reserve = max(2, auto_count // 4)   # a writer knock-out gives its place to the next good job
        good = daily.check(ordered, config, packages, extras, need=auto_count + reserve, floor=floor)
        # HQ Monday test, item 6c: a second job of an employer is checked too and waits only when it passed.
        for key in daily.check(second, config, packages, extras, need=len(second), floor=floor) if second else []:
            extras[key] = {"next": "passed the check; another job at this employer goes first today, this one waits "
                                   "for tomorrow"}
    else:
        good = list(ids)
    try:
        packages = daily.status(ids)["packages"] if ids else {}
    except DailyError as error:
        daily.note(f"status: {error}")
    floor = int(getattr(config, "daily_min_chance", 0) or 0) if config is not None else 0
    rated = []
    for application_id in good:
        score = (packages.get(application_id) or {}).get("chance")
        info = packages.get(application_id) or {}
        if isinstance(score, (int, float)) and score < floor and info.get("manual"):
            extras.setdefault(application_id, {})["chosen"] = (
                str(extras.get(application_id, {}).get("chosen") or "you added it yourself")
                + f"; weak match (chance {int(score)} of 100)")
        elif isinstance(score, (int, float)) and score < floor and not info.get("fit_override"):
            extras[application_id] = {"not_today": f"weak match (chance {int(score)} of 100)"}
            continue
        # Her own jobs first (item 6), then the best chance.
        rated.append((0 if info.get("manual") else 1, -(score if isinstance(score, (int, float)) else floor), application_id))
    order = [item[-1] for item in sorted(rated)]
    # At most one application per employer per day, the best-fitting one (HQ 13 Dec late, 4c); the others wait.
    taken_today = employers_today(folder)
    kept_order = []
    for application_id in order:
        name = employer_key((packages.get(application_id) or {}).get("employer"))
        if name and name in taken_today:
            extras[application_id] = {"next": "another job at this employer goes first today; this one waits for "
                                              "tomorrow"}
            continue
        if name:
            taken_today.add(name)
        kept_order.append(application_id)
    order = kept_order
    auto, manual = order[:auto_count], order[auto_count:auto_count + max(prepare_count - auto_count, 0)]
    # Lists stay short: a job left out is listed in the run that first judged it; the open jobs of earlier runs beyond
    # the best ones wait unlisted and compete again next run.
    listed = set(auto) | set(manual)
    # HQ Monday test, item 6: a job left out appears once under "Not for you today" (with "Apply anyway"), also when
    # it was prepared in an earlier run; a job that passed the check and waits for a place is listed under Next, best
    # chance first; a job of an employer that already had one today is listed after its check.
    shown = shown_not_today(folder)
    for application_id in order:
        if application_id not in listed and not extras.get(application_id, {}).get("next"):
            score = (packages.get(application_id) or {}).get("chance")
            extras[application_id] = {"next": "passed the check; waits for a free place"
                                              + (f" (chance {int(score)})" if isinstance(score, (int, float)) else "")}
    for application_id in ids:
        if application_id in listed:
            continue
        extra = extras.get(application_id, {})
        # HQ 15 Dec, item 10 (review 2 P1-A, review 3 P1-9): every job is in exactly one visible list, every run.
        if "not_today" in extra:
            shown.add(application_id)
        elif not extra.get("next"):
            extras.setdefault(application_id, {})["next"] = "waits for the check"
    save_shown_not_today(folder, shown)
    averages_ = averages(folder)
    estimate = len(auto) * (averages_["letter"] + (averages_["form"] if claude_forms else 0)) \
        + (averages_["form_start"] if claude_forms and auto else 0)
    daily.note(f"{len(order)} good job(s); {len(auto)} automatic, about {estimate:,} tokens expected")
    for application_id in manual:
        extras[application_id] = {"next": "prepared; letter and form when you start it"}
    carry_now: list[str] = []
    stopped = False
    records: dict[str, dict] = {}
    reading: list[dict] = []
    if claude_forms:
        written = []
        # Refill the slots (HQ 2026-12-13: six of ten were stopped as knock-outs and seven good jobs stayed in "Next"):
        # a job stopped before its letter gives its place to the next good job, until daily_auto letters are written
        # or no good job is left. All letters first, best first (they share the writer's cache).
        queue = list(order)
        tried: list[str] = []
        budget = int(getattr(config, "daily_token_budget", 0) or 0)
        while queue and len(written) < auto_count and not stopped:
            if budget:
                spent = usage(folder, everyone_so_far(ids, queue), since)
                used = spent["letters"] + spent["checks"] + spent["forms"]
                if used >= budget:
                    # HQ 14 Dec: the run stops preparing new jobs at the budget; the good jobs left wait.
                    daily.note(f"token budget reached ({used:,} of {budget:,}): no new job is prepared in this run")
                    daily.budget = {"used": used, "budget": budget}
                    break
            application_id = queue.pop(0)
            tried.append(application_id)
            for mark in ("next", "unlisted"):
                extras.get(application_id, {}).pop(mark, None)
            daily.letters([application_id])
            letter_state = daily.one(application_id).get("letter_state") or {}
            state = str(letter_state.get("state") or "")
            if state == "error" and is_signed_out(letter_state.get("text")):
                raise SignedOut(str(letter_state.get("text")))
            if state == "limit":
                daily.note("plan limit reached: the rest waits for the next run")
                stopped = True
                carry_now.append(application_id)
                extras[application_id] = {"carry": True}
            elif state not in {"knockout", "error", "needs_ad", "writing"}:
                written.append(application_id)
            elif queue:
                daily.note(f"{application_id} stopped before its letter ({state}); its place goes to the next good job")
        if stopped:                          # the plan limit: the good jobs not reached wait for the next run
            for application_id in [key for key in auto if key not in tried]:
                carry_now.append(application_id)
                extras[application_id] = {"carry": True}
        manual = [key for key in queue if key not in carry_now][:max(prepare_count - auto_count, 0)]
        for application_id in [key for key in queue if key not in manual and key not in carry_now]:
            # HQ Monday test, item 6b: a job that passed the check and waits is listed under Next, never hidden.
            score = (packages.get(application_id) or {}).get("chance")
            extras[application_id] = {"next": "passed the check; waits for a free place"
                                              + (f" (chance {int(score)})" if isinstance(score, (int, float)) else "")}
        for application_id in manual:
            extras[application_id] = {"next": "prepared; letter and form when you start it"}
        auto = tried
        # HQ 15 Dec, item 1: one gate before uploads (a current quality record, no critical failure, attachments)
        qualities(folder, written, config, extras, daily)
        fillable = gated(folder, written, config, extras, "fill")
        results = daily.forms(fillable, config, extras) if fillable else {}
        try:
            from . import formquestions
            daily.questions = formquestions.summary(results.values())
        except Exception:  # noqa: BLE001
            pass
        out = [result for result in results.values() if result.get("stopped_at") == "unavailable" and is_signed_out(result.get("why"))]
        if out:
            raise SignedOut(str(out[0].get("why")))
        if any(result.get("stopped_at") == "limit" for result in results.values()):
            daily.note("plan limit reached in the forms: the rest waits for the next run")
        records = qualities(folder, written, config, extras, daily)
        gated(folder, fillable, config, extras, "ready")   # before READY: the form and its answers verified
        reading = quality_reading(folder, records, config, daily)
    else:
        try:
            connected = bool(daily.status(["-"]).get("extension"))
        except DailyError as error:
            daily.note(f"forms: {error}")
            connected = False
        from .gate import gated_extension
        if gated_extension(config):
            daily.letters(auto)
            qualities(folder, auto, config, extras, daily)
            fillable = gated(folder, auto, config, extras, "fill")
            daily.forms_again(fillable, extras, connected)
            gated(folder, fillable, config, extras, "ready")
        else:
            writable = daily.forms_first(auto, extras, connected)
            daily.letters(writable)
            daily.forms_again(writable, extras, connected)
    set_carried(folder, [key for key in carried(folder) if key not in auto] + carry_now)
    everyone = list(dict.fromkeys(ids))
    try:
        packages = daily.status(everyone)["packages"] if everyone else {}
    except DailyError as error:
        daily.note(f"lists: {error}")
        packages = {}
    lists = lists_of(everyone, packages, extras)
    ready = [item["id"] for item in lists["ready"]]
    if ready:
        try:
            client.post("api/daily-asked", {"ids": ready})   # in this run's phone question: never asked again
        except DailyError as error:
            daily.note(f"asked: {error}")
    summary = {"time": since, "jobs": ids, **lists,
               "quality": quality_summary(records), "reading": reading, "tokens": usage(folder, everyone, since),
               "search": {**daily.search, "run_minutes": daily.search_minutes}, "good": len(order),
               "auto": len(auto), "estimate": estimate, "log": daily.log, "budget": daily.budget,
               "form_questions": daily.questions,
               "seconds": round(daily.clock() - daily.started, 1)}
    try:
        summary["salary_note"] = salary_note(config) if config is not None else ""
    except Exception:  # noqa: BLE001
        summary["salary_note"] = ""
    try:   # HQ review P1.6: every job's state, and the counts that add up
        summary["reconciliation"] = reconcile(folder, ids, extras, order, written if claude_forms else auto,
                                              daily.search, checked=sorted(getattr(daily, "checked", set())))
    except Exception as error:  # noqa: BLE001 - the counts wait for the next run
        daily.note(f"reconciliation: {error}")
    try:   # Skills the market asks for (HQ 14 Dec 18:30, item 4): no tokens
        from . import marketskills
        summary["market_skills"] = marketskills.after_run(folder, config)
    except Exception as error:  # noqa: BLE001 - the list waits for the next run
        daily.note(f"market skills: {error}")
    save(folder, summary)
    return summary


def pick(summary: dict[str, Any], names: list[str], *, every: bool = False) -> list[dict]:
    ready = summary.get("ready") or []
    if every or not names or [name.casefold() for name in names] == ["all"]:
        return list(ready)
    wanted = [name.casefold() for name in names]
    return [item for item in ready if item["id"].casefold() in wanted
            or any(word in str(item.get("employer") or "").casefold() for word in wanted)]


def send(folder: Path, client: Client, ids: list[str] | str, config, daily: "Run | None" = None) -> list[dict[str, Any]]:
    """After her yes (form_filler: claude): Claude in Chrome fills these forms again in one session (the extension
    uploads the files) and presses send once each; the app records a job as sent only with the page's confirmation."""
    from .formfill import plain
    ids = [ids] if isinstance(ids, str) else list(ids)
    daily = daily or Run(folder, client)
    extras: dict[str, dict] = {}
    # HQ 15 Dec, item 1: the gate before Send; item 2: nothing is submitted while auto_send is off.
    if not getattr(config, "auto_send", False):
        for application_id in ids:
            extras.setdefault(application_id, {})["gate"] = "approved, send it yourself (auto_send is off)"
        allowed: list[str] = []
    else:
        from .gate import claim_send
        dirs = _package_dirs(folder)
        allowed = []
        for application_id in gated(folder, ids, config, extras, "send"):
            claimed, why = claim_send(dirs[application_id], "claude") if application_id in dirs else (False, "package not found")
            if claimed:
                allowed.append(application_id)
            else:
                extras.setdefault(application_id, {})["gate"] = why
    results = daily.forms(allowed, config, extras, mode="send") if allowed else {}
    recorded = []
    for application_id in ids:
        result = results.get(application_id)
        if extras.get(application_id, {}).get("gate"):
            body = {"id": application_id, "ok": False, "reason": str(extras[application_id]["gate"]),
                    "approved": True}
        elif result is None:
            reason = ("an e-mail job: open the draft and send it yourself" if "draft" in extras.get(application_id, {})
                      else str((extras.get(application_id, {}).get("form_result") or {}).get("why") or "the form could not be opened"))
            body = {"id": application_id, "ok": False, "reason": reason}
        else:
            # The page confirmed it: it was sent, whatever else is noted (the rehearsal of 2026-12-13 showed a confirmed
            # send not counted because an optional field stayed empty). A file that did not go along is named.
            ok = bool(result.get("sent") and result.get("confirmation"))
            missing = [str(item) for item in result.get("uploads_empty") or []]
            body = {"id": application_id, "ok": ok, "reason": plain(result) if not ok else
                    ("sent; not attached: " + ", ".join(missing) if missing else ""),
                    "confirmation": result.get("confirmation") or "" if ok else ""}
        try:
            recorded.append(client.post("api/daily-sent", body))
        except DailyError as error:
            daily.note(f"send {application_id}: {error}")
            recorded.append({"recorded": False, **body})
    return recorded


def one(folder: Path, client: Client, ids: list[str], config, **kwargs) -> dict[str, Any]:
    """"Write and fill now" for jobs of "Next" (she is at the computer): letter, then the form; the last run's lists
    are updated. Not asked on the phone: she is here."""
    daily = Run(folder, client, **kwargs)
    extras: dict[str, dict] = {}
    written = []
    for application_id in ids:
        daily.letters([application_id])
        if str((daily.one(application_id).get("letter_state") or {}).get("state") or "") in {"ready", ""}:
            written.append(application_id)
    if written:
        qualities(folder, written, config, extras, daily)
        fillable = gated(folder, written, config, extras, "fill")   # HQ 15 Dec, item 1
        if fillable:
            daily.forms(fillable, config, extras)
            gated(folder, fillable, config, extras, "ready")
    summary = latest(folder)
    if not summary:   # no daily run yet (fix of 2026-12-17): the job's result still gets its lists
        summary = {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "jobs": list(ids), **{name: [] for name in LISTS}}
    try:
        packages = daily.status(ids)["packages"]
    except DailyError as error:
        daily.note(f"lists: {error}")
        packages = {}
    for name in LISTS:
        summary[name] = [item for item in summary.get(name) or [] if item["id"] not in ids]
    for name, items in lists_of(ids, packages, extras).items():
        summary[name] = (summary.get(name) or []) + items
    summary["log"] = list(summary.get("log") or []) + daily.log
    save(folder, summary)
    set_carried(folder, [key for key in carried(folder) if key not in ids])
    return summary


def answer(folder: Path, client: Client, words: list[str], config=None, **kwargs) -> dict[str, Any]:
    """Her answers to this run's question: yes, no or later, for all or for named jobs; "rest" closes the question."""
    summary = latest(folder)
    if not summary:
        return {"error": "no daily run yet"}
    daily = Run(folder, client, **kwargs)
    words = [word for word in words if word]
    if words[:1] == ["rest"]:
        choice, chosen, by = "later", list(summary.get("ready") or []), "no answer"
    else:
        choice = {"ja": "yes", "nein": "no", "spaeter": "later", "später": "later", "jetzt": "later"}.get(
            words[0].casefold(), words[0].casefold()) if words else ""
        if choice not in {"yes", "no", "later"}:
            return {"error": "answer yes, no, later or rest"}
        chosen, by = pick(summary, words[1:], every=words[1:2] == ["all"]), "phone"
    to_send: list[str] = []
    for item in chosen:
        try:
            given = client.post("api/daily-answer", {"id": item["id"], "answer": choice, "by": by})
        except DailyError as error:
            daily.note(f"answer {item['id']}: {error}")
            continue
        if choice == "yes" and not given.get("again") and not getattr(config, "auto_send", False):
            daily.note(f"{item['id']}: approved, send it yourself (auto_send is off)")   # HQ 15 Dec, item 2
        elif choice == "yes" and not given.get("again") and config is not None \
                and str(getattr(config, "form_filler", "extension")) == "claude":
            to_send.append(item["id"])
        elif choice == "yes" and not given.get("again"):
            done = daily.wait("send", lambda: bool((daily.one(item["id"]).get("answer") or {}).get("result")))
            if not done:
                daily.note(f"send {item['id']}: no result within {int(daily.limits['send'])} s")
    if to_send:
        send(folder, client, to_send, config, daily)       # one session for all her yes answers
    summary["log"] = list(summary.get("log") or []) + daily.log
    summary = refreshed(folder, summary)
    save(folder, summary)
    return summary


def emails_line(summary: dict[str, Any]) -> str:
    """"5 e-mails ready: open and send" for the phone message, or ""."""
    count = sum(1 for item in summary.get("for_her") or [] if str(item.get("why") or "").startswith("e-mail ready"))
    return f"{count} e-mail{'s' if count != 1 else ''} ready: open and send" if count else ""


def brief(summary: dict[str, Any]) -> dict[str, Any]:
    """What the skill needs for the phone question: short lines only (least tokens)."""
    def line(item):
        return {key: item[key] for key in ("id", "employer", "title", "why", "chosen", "letter", "confirmation") if item.get(key)}
    return {"signed_out": SIGNED_OUT if summary.get("signed_out") else "",
            "today": str(Path(summary["file"]).parents[2] / "Today.md") if summary.get("file") else "",
            "ask": [line(item) for item in summary.get("ready") or []],
            "sent": [line(item) for item in summary.get("sent") or []],
            "for_her": len(summary.get("for_her") or []), "failed": len(summary.get("failed") or []),
            # E-mail drafts are named in the message, never asked as yes/no: the app never sends e-mail (HQ 14 Dec).
            "emails": emails_line(summary),
            "next": len(summary.get("next") or []), "not_today": len(summary.get("not_today") or []),
            "counts": headline(summary),
            "browser_help": [line(item) for item in summary.get("for_her") or [] if item.get("browser_help")],
            "tokens": summary.get("tokens"), "problems": (summary.get("log") or [])[-5:],
            # HQ Monday test, item 11d: a salary she has not confirmed is named provisional in the phone question.
            "salary_note": summary.get("salary_note") or ""}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m jobfilter.daily")
    parser.add_argument("action", nargs="?", default="run", choices=["run", "auto", "answer", "lists", "send", "one"])
    parser.add_argument("words", nargs="*")
    parser.add_argument("--config", default="config.yaml")
    args = parser.parse_args(argv)
    folder = Path(args.config).resolve().parent
    if args.action == "lists":
        print(json.dumps(brief(refreshed(folder, latest(folder))), ensure_ascii=False))
        return 0
    from .config import Config
    config = Config.load(args.config)
    jobs = int(config.daily_jobs)
    if args.action == "auto":            # the scheduled task: a run only when one is due (no app start, no tokens)
        ready, why = due(folder, config)
        if not ready:
            print(json.dumps({"due": False, "why": why}, ensure_ascii=False))
            return 0
        args.action = "run"
    client, how = connect(folder)
    if client is None:
        summary = {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "jobs": [], **{name: [] for name in LISTS},
                   "tokens": {}, "log": [f"jobfilter could not be reached: {how}"]}
        save(folder, summary)
        print(json.dumps(brief(summary), ensure_ascii=False))
        return 1
    if args.action == "one":
        print(json.dumps(brief(one(folder, client, args.words, config)), ensure_ascii=False))
        return 0
    if args.action == "send":
        results = send(folder, client, args.words, config)
        save(folder, refreshed(folder, latest(folder))) if latest(folder) else None
        print(json.dumps(results, ensure_ascii=False))
        return 0
    summary = run(folder, client, jobs, config) if args.action == "run" else answer(folder, client, args.words, config)
    if summary.get("skipped"):
        print(json.dumps({"due": False, "why": summary["skipped"]}, ensure_ascii=False))
        return 0
    print(json.dumps(brief(summary) if "error" not in summary else summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
