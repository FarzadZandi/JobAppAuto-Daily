"""Local control panel: one page that walks through search, letters and applying.

A small web server on 127.0.0.1 only, shown in its own window. It runs the same jobfilter commands as
the command line and never submits an application. Letter writing is configurable: Claude through the
user's plan, the opt-in OpenAI Responses API, or deterministic standard text.
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import queue
import secrets
import re
import struct
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from datetime import date, datetime
from dataclasses import replace
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .autofill import letter_review
from . import queueorder
from .config import Config
from .notify import notify

# A job made ready for its form stays in the extension's data this long (one daily run's form session).
FORM_KEEP_SECONDS = 45 * 60
FORM_KEEP_MAX = 20
TRACKER_NAME = "Bewerbungs_Tracker.xlsx"
INSTALL_COMMAND = "irm https://claude.ai/install.ps1 | iex" if os.name == "nt" else "curl -fsSL https://claude.ai/install.sh | bash"
DEFAULT_LOGIN = '& "$env:USERPROFILE\\.local\\bin\\claude.exe" auth login' if os.name == "nt" else "~/.local/bin/claude auth login"


def _queue_rows(output_dir: str | Path) -> list[dict[str, object]]:
    """Lightweight manifest view for the idle app; package-building code stays out of RAM."""
    found = []
    for path in Path(output_dir).glob("*/application.json"):
        try:
            manifest = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        found.append((path, manifest))
    sheet_order = {name: index for index, name in enumerate(("PRIORITY", "DE Required", "INDUSTRY-PhD", "REVIEW"))}
    def number(value):
        try: return float(value or 0)
        except (TypeError, ValueError): return 0.0
    by_chance = queueorder.current() == "chance"
    found.sort(key=lambda item: queueorder.chance_key(item[1], item[0].parent.name) if by_chance else (
        0 if str(item[1].get("board") or "").casefold() == "manual" else 1,
        sheet_order.get(str(item[1].get("source_sheet")), 99),
        -number(item[1].get("score")), item[0].parent.name.casefold(),
    ))
    rows = []
    for rank, (path, manifest) in enumerate(found, 1):
        folder = path.parent.resolve()
        external = str(manifest.get("external_url") or "").strip()
        url = str(manifest.get("url") or manifest.get("application_url") or "").strip()
        rows.append({
            "application_id": str(manifest.get("application_id") or ""), "queue_rank": rank,
            "source_sheet": str(manifest.get("source_sheet") or ""), "score": number(manifest.get("score")),
            "title": str(manifest.get("title") or ""), "employer": str(manifest.get("employer") or ""),
            "posted": str(manifest.get("posted") or ""), "deadline": str(manifest.get("deadline") or ""),
            "url": url, "external_url": external, "application_url": external or url,
            "selected_cv": str(manifest.get("selected_cv") or ""), "cover_letter": str(manifest.get("cover_letter") or ""),
            "package_dir": str(folder), "submission_status": str(manifest.get("submission_status") or "not_submitted"),
            "manual": str(manifest.get("board") or "").casefold() == "manual",
            "legacy": "" if int(number(manifest.get("manifest_version"))) >= 2 else "yes",
            "chance": queueorder.brief(manifest) if by_chance else None,
        })
    return rows


def _freeze_chance(manifest: dict[str, object]) -> None:
    """The chance at confirmation ("Ich bewerbe mich"), kept for the tracker's column "Chance" so outcomes can be
    compared with it later (tools/chance_report.py). A later confirmation of the same package takes it again."""
    found = queueorder.brief(manifest)
    if found:
        manifest["chance_at_confirmation"] = {"score": found["score"], "band": found["band"],
                                              "at": str(manifest.get("confirmed_at") or "")}


def set_application_status(*args, **kwargs):
    from .applications import set_application_status as function
    return function(*args, **kwargs)


def letter_text(*args, **kwargs):
    from .autofill import letter_text as function
    return function(*args, **kwargs)


def load_profile(path: str | Path) -> dict[str, str]:
    import yaml
    profile_path = Path(path)
    if not profile_path.exists():
        raise RuntimeError(f"Applicant profile not found: {profile_path}")
    raw = yaml.safe_load(profile_path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise RuntimeError(f"{profile_path} must contain key: value pairs")
    profile = {key: str(value or "").strip() for key, value in raw.items()}
    missing = [key for key in ("first_name", "last_name", "email") if not profile.get(key)]
    if missing:
        raise RuntimeError(f"Profile {profile_path} needs: {', '.join(missing)}")
    for key in PROFILE_OPTIONAL:
        profile.setdefault(key, "")
    return profile


def find_claude() -> str | None:
    name = "claude.exe" if os.name == "nt" else "claude"
    found = shutil.which(name)
    default = Path.home() / ".local" / "bin" / name
    return found or (str(default) if default.is_file() else None)


def login_command(executable: str) -> str:
    return "claude auth login" if shutil.which("claude.exe" if os.name == "nt" else "claude") == executable else (f'& "{executable}" auth login' if os.name == "nt" else f'"{executable}" auth login')


def claude_status():
    from .claude_writer import claude_status as function
    return function()


def answer_fields(*args, **kwargs):
    from .formanswers import answer_fields as function
    return function(*args, **kwargs)


def answer_bank_functions():
    from .answerbank import ensure_bank, save_entry, unresolved_from_log
    return ensure_bank, save_entry, unresolved_from_log


def build_draft(*args, **kwargs):
    from .maildraft import build_draft as function
    return function(*args, **kwargs)


def clean_address(*args, **kwargs):
    from .maildraft import clean_address as function
    return function(*args, **kwargs)


def append_links(*args, **kwargs):
    from .manual_links import append_links as function
    return function(*args, **kwargs)


def load_pending(path: str | Path) -> list[dict[str, object]]:
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
        rows = value if isinstance(value, list) else []
        for row in rows:
            if not isinstance(row, dict):
                continue
            candidates = [str(item) for item in row.get("candidates", [])]
            joined = next((item for item in reversed(candidates) if item and " " not in item), "")
            if joined and len(str(row.get("title") or "").split()) >= 3:
                row["title"] = joined[:1].upper() + joined[1:]
            if row.get("reason") == "no 80% title and city match":
                row["reason"] = "not found on Arbeitsagentur or the employer feed"
        return [row for row in rows if isinstance(row, dict)]
    except (OSError, ValueError):
        return []


def load_manual_drafts(path: str | Path) -> dict[str, dict[str, str]]:
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(value, dict):
        return {}
    return {
        str(key): {"text": str(item.get("text") or ""), "employer": str(item.get("employer") or "")}
        for key, item in value.items() if isinstance(item, dict)
    }


def load_manual_results(path: str | Path) -> list[dict[str, object]]:
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [dict(item) for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _url_key(value: object) -> str:
    try:
        parts = urlsplit(str(value or ""))
        return f"{parts.scheme.casefold()}://{parts.netloc.casefold()}{parts.path.rstrip('/') or '/'}"
    except ValueError:
        return ""


def save_manual_draft(path: str | Path, pending_id: str, text: str, employer: str) -> None:
    target = Path(path)
    drafts = load_manual_drafts(target)
    drafts[pending_id] = {"text": text, "employer": employer}
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.tmp")
    temporary.write_text(json.dumps(drafts, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(target)


def create_prepare_schedule(config_path: Path, *, runner=subprocess.run, python: str = sys.executable) -> None:
    """Create the opt-in 03:00 Windows task; nothing is scheduled until this is called."""
    if os.name != "nt":
        raise ValueError("Nightly Prepare is available on Windows only.")
    command = subprocess.list2cmdline([python, "-m", "jobfilter.nightly", "--config", str(config_path)])
    done = runner(
        ["schtasks.exe", "/Create", "/F", "/SC", "DAILY", "/ST", "03:00", "/TN", "jobfilter Prepare",
         "/TR", command],
        capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW,
    )
    if getattr(done, "returncode", 1):
        raise ValueError((getattr(done, "stderr", "") or getattr(done, "stdout", "") or "Could not create scheduled task").strip())

PAGE = Path(__file__).with_name("app_page.html")
APP_ICON = Path(__file__).resolve().parent.parent / "extension" / "icon128.png"
# Fingerprint of the code: a restart after an update must not reconnect to an app still running old code.
APP_VERSION = hashlib.sha256(
    b"".join(path.read_bytes() for path in sorted(Path(__file__).parent.glob("*.py")))
).hexdigest()[:12]
OPEN_STATUSES = ("not_submitted", "approved", "opened")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _own_group() -> dict[str, object]:
    """Popen options that give a child its own process group (POSIX), so a stop ends it and every process it
    started (the Claude sessions of a daily run) at once (Farzad, 2026-12-19: a running search could not be stopped)."""
    return {"start_new_session": True} if os.name == "posix" else {}


def keep_awake(pid: int) -> None:
    """On a Mac, the computer stays awake (no sleep, no display off, no screen saver) while this process runs
    (Farzad, 2026-12-19: ``caffeinate -dimsu`` for the runs). It ends by itself with the process."""
    if sys.platform != "darwin" or not shutil.which("caffeinate"):
        return
    try:
        subprocess.Popen(["caffeinate", "-dimsu", "-w", str(int(pid))], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


def end_group(process: "subprocess.Popen | None", grace: float = 5.0) -> bool:
    """Ends a child and everything it started; True when one was running."""
    if process is None or process.poll() is not None:
        return False
    try:
        if os.name == "posix":
            import signal
            os.killpg(process.pid, signal.SIGTERM)
        else:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True,
                           creationflags=NO_WINDOW)
    except (OSError, ProcessLookupError):
        try:
            process.terminate()
        except OSError:
            pass
    try:
        process.wait(grace)
    except subprocess.TimeoutExpired:
        try:
            if os.name == "posix":
                import signal
                os.killpg(process.pid, signal.SIGKILL)
            else:
                process.kill()
        except (OSError, ProcessLookupError):
            pass
    return True
# Job boards: their pages are never the employer's form; career words mark an apply link in an ad's text.
from .applyroute import CAREER, JOB_BOARD  # noqa: E402 - one list for the route and the form link


def prepare_chain(max_ads: int = 0, limit: int = 10, *, export: bool = True) -> list[list[str]]:
    """The steps of Prepare (and of "auto" and "search"): links pasted by hand, the search of every job source (the
    Arbeitsagentur searches of urls.txt, company boards, an Indeed import), the packages, then the PDFs and the
    extension's data. The persona run runs this same list (Setup for anyone, 2026-12-11)."""
    commands = [["add-links"], ["run", "--max-ads", str(max_ads)], ["prepare-applications", "--limit", str(limit)],
                ["apply-routes"]]   # the employer's form or an e-mail address before the Arbeitsagentur page
    return commands + ([["export-autofill"]] if export else [])


def _failure_line(log: list[str]) -> str:
    """The line that says why a step stopped. Errors are printed at once and normal output at the end of a step, so
    the last line is often an ordinary one: the error's own line comes first when there is one."""
    lines = [line.strip() for line in log if line.strip()]
    for line in reversed(lines):
        if re.match(r"^(?:[\w.]+(?:Error|Exception)\b|Error:|ERROR\b|NOTHING PREPARED|No job source:)", line):
            return line[:300]
    return lines[-1] if lines else "See the log in the app."


IDLE_SECONDS = 900  # the window stopped reporting: it was closed
FORM_LOG_LIMIT = 2 * 1024 * 1024
TASK_TITLES = {
    "auto": "Prepare and apply next", "search": "Search and packages", "prepare": "Prepare",
    "letters": "Letters and PDFs", "pdf": "PDFs", "links": "Manual job links",
    "manual-text": "Manual advertisement",
    "prepare-manual": "Manual application package",
    "prepare-anyway": "Prepare anyway",
}
# The groups of prepare_notes.json whose jobs "Prepare anyway" can still package (HQ's review of #10, B).
LEFT_OUT = ("moved_out", "far")
PROFILE_OPTIONAL = (
    "salutation", "phone", "street", "house_number", "postal_code", "city", "german_level", "english_level",
    "disability", "start_date", "salary", "salary_max", "notice_period", "relocation", "travel_willingness", "driving_licence",
    "work_authorisation_text",
)


def _ad_unreadable(folder: Path) -> dict[str, str] | None:
    try:
        from .adtext import unreadable
        return unreadable(folder)
    except Exception:  # noqa: BLE001 - the row is shown without the paste box rather than not at all
        return None


def _past_start_date(value: str) -> bool:
    try:
        return datetime.strptime(value, "%d.%m.%Y").date() < date.today()
    except (TypeError, ValueError):
        return False


def _form_log_summary(path: Path) -> dict[str, object]:
    try:
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    except (OSError, ValueError):
        rows = []
    return {"count": len(rows), "last": str(rows[-1].get("time") or "") if rows else ""}


def _step_items(command: list[str], lines: list[str]) -> int:
    """Extract the main item count printed by a command, without retaining command-specific state."""
    patterns = {
        "export-autofill": r"Packages in the extension:\s*(\d+)",
        "prepare-applications": r"Prepared\s+(\d+)",
        "write-hooks": r"Letters (?:written by \w+|with the standard text):\s*(\d+)",
        "run": r"(?:collected|processed|scored)\D{0,20}(\d+)",
        "add-links": r"(?:processed|added|matched)\D{0,20}(\d+)",
    }
    pattern = patterns.get(command[0], r"\b(\d+)\b")
    values = [int(match.group(1)) for line in lines for match in re.finditer(pattern, line, re.IGNORECASE)]
    return sum(values) if command[0] == "write-hooks" else (values[-1] if values else 0)


class Task:
    """One background job at a time: a list of jobfilter commands run in order."""

    def __init__(self, config_path: Path, on_done=None, timings_path: Path | None = None) -> None:
        self.config_path = config_path
        self.on_done = on_done
        self.lock = threading.Lock()
        self.name = ""
        self.running = False
        self.failed = False
        self.code = 0
        self.log: list[str] = []
        self.steps: list[dict[str, object]] = []
        self.timings_path = timings_path
        self.thread: threading.Thread | None = None
        self.process: subprocess.Popen | None = None
        self.stop_requested = threading.Event()

    def start(self, name: str, commands: list[list[str]], after=None) -> bool:
        """Run the commands in order; ``after`` runs once all of them succeeded."""
        with self.lock:
            if self.running:
                return False
            self.name, self.running, self.failed, self.code, self.log, self.steps = name, True, False, 0, [], []
            self.stop_requested.clear()
        self.thread = threading.Thread(target=self._run, args=(commands, after), name="jobfilter-task", daemon=True)
        self.thread.start()
        return True

    def _run(self, commands: list[list[str]], after=None) -> None:
        package_parent = str(Path(__file__).resolve().parent.parent)
        environment = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
        environment["PYTHONPATH"] = os.pathsep.join(filter(None, [package_parent, environment.get("PYTHONPATH", "")]))
        try:
            for command in commands:
                if self.stop_requested.is_set():
                    break
                started = time.perf_counter()
                self.log.append("> jobfilter " + " ".join(command))
                process = subprocess.Popen(
                    [sys.executable, "-m", "jobfilter", "--config", str(self.config_path), *command],
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=self.config_path.parent,
                    env=environment, text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW,
                    **_own_group(),
                )
                self.process = process
                keep_awake(process.pid)
                assert process.stdout is not None
                for line in process.stdout:
                    self.log.append(line.rstrip())
                    del self.log[:-400]
                code = process.wait()
                self.process = None
                seconds = round(time.perf_counter() - started, 3)
                recent = self.log[-25:]
                step = {"step": command[0], "seconds": seconds, "items": _step_items(command, recent)}
                self.steps.append(step)
                if self.timings_path:
                    from .metrics import append_jsonl
                    append_jsonl(self.timings_path, {"time": datetime_now(), "task": self.name, **step})
                if code != 0:
                    self.failed, self.code = True, process.returncode
                    self.log.append(f"Stopped: the step ended with code {process.returncode}.")
                    break
            if after is not None and not self.failed:
                after()
        except (OSError, ValueError) as error:
            self.failed = True
            self.log.append(f"Could not finish: {error}")
        finally:
            self.process = None
            self.running = False
            if self.on_done is not None:
                self.on_done(self)

    def stop(self, timeout: float = 10.0) -> None:
        self.stop_requested.set()
        if end_group(self.process):
            self.log.append("Stopped by the person.")
        thread = self.thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout)

    def snapshot(self) -> dict[str, object]:
        return {"name": self.name, "running": self.running, "failed": self.failed, "log": self.log[-60:], "steps": self.steps}


def phone_for_forms(phone: str) -> dict[str, str]:
    """The phone number for a form, digits only: "+49 170 1234567" typed as "170 1234567" was a wrong number on a real
    form (2026-12-17). The CV and the letter keep the readable form with spaces."""
    text = re.sub(r"\(0\)", "", phone.strip())
    digits = re.sub(r"\D", "", text)
    if not digits:
        return {}
    plus = text.startswith("+") or text.startswith("00")
    if text.startswith("00"):
        digits = digits[2:]
    if not plus:
        national = digits.lstrip("0")
        return {"phone": digits, "phone_national": national} if digits.startswith("0") else {"phone": digits}
    if digits.startswith("49"):
        national = digits[2:].lstrip("0")
        return {"phone": "+49" + national, "phone_country_code": "+49", "phone_national": national}
    return {"phone": "+" + digits}


class App:
    def __init__(self, config_path: str | Path) -> None:
        self.config_path = Path(config_path).resolve()
        self.token = secrets.token_urlsafe(24)
        initial = Config.load(self.config_path)
        if _ats_on(initial):
            # ATS Match: simplemma loads its German word list once (about one second); do it now, in the background,
            # so the first job's keywords take the usual few hundredths of a second.
            from .keywords import lemma
            threading.Thread(target=lemma, args=("Analysen", "de"), name="jobfilter-ats-warmup", daemon=True).start()
        metrics_dir = initial.output_dir if initial.output_dir.is_absolute() else self.config_path.parent / initial.output_dir
        self.task = Task(self.config_path, self.task_done, metrics_dir / "timings.jsonl")
        self.notices: list[dict[str, str]] = []
        self.notifier = notify
        self.opener = open_urls
        self.mail_opener = open_file
        self.last_draft_reason = ""  # why the last e-mail draft was not offered (Forms fix, 2026-12-12)
        self.answer_runner = subprocess.run
        self.agent_runner = subprocess.run      # Writer B's Claude Code session (tests put a stand-in here)
        self._writing_all = False   # "Write letters now" runs (writer: agent)
        self.writer_notes: dict[str, str] = {}  # "Write again" with a note for Claude, per package
        self.writer_fallback: dict[str, str] = {}
        self.cv_states: dict[str, dict[str, object]] = {}
        self.current = ""  # the application whose form is open right now (one at a time)
        self.form_states: dict[str, dict[str, object]] = {}
        self.letter_states: dict[str, dict[str, object]] = {}
        self.cv_pending: set[str] = set()      # CVs being written again: the form waits with the CV upload
        self._ats_stamps: dict[str, str] = {}  # keywords read again this session (ad, rules and facts unchanged)
        self.letter_cancellations: dict[str, threading.Event] = {}
        self.letter_cancel_outcomes: dict[str, str] = {}
        # Explicit, per-session permission to spend tokens for one opened application.  Merely
        # opening a form never writes a letter and never asks Claude.
        self.confirmed: set[str] = set()
        self.deferred: set[str] = set()  # "Later" in this session: not offered again until restart
        # "Next form, not sent yet" in this session (Held-letter fix, 2026-12-11): still in the queue, after the others.
        self.requeued: list[str] = []
        self.processing: set[str] = set()
        # Winnability 3 (Farzad, 2026-12-10): every open package can be opened; one outside the export window is made
        # ready on the click ("Preparing this package ...").
        self.converter = None                       # the PDF converter of the exports (None: Word or LibreOffice)
        self._export_lock = threading.RLock()       # one export at a time (the click, the window, the follow-up)
        self.preparing: set[str] = set()
        # Jobs made ready for a form, with the time (Track B fault of 2026-12-13): each stays in the extension's data for
        # FORM_KEEP_SECONDS, so one form session with several jobs finds all of them.
        self.form_ready: dict[str, float] = {}
        self.prepare_errors: dict[str, str] = {}
        self._window_tried: tuple[str, ...] = ()
        self._stopping = threading.Event()
        self._threads_lock = threading.Lock()
        self._threads: set[threading.Thread] = set()
        self._io_jobs: queue.Queue[tuple[str, object | None]] = queue.Queue()
        self._io_thread = threading.Thread(target=self._io_worker, name="jobfilter-io", daemon=True)
        self._io_thread.start()
        self.last_ping = 0.0
        self.bye_at = 0.0
        self.quit_requested = threading.Event()
        # Daily run (Track B, 2026-12-12): forms the person allowed to send, and what each send showed.
        self.send_requests: dict[str, dict[str, object]] = {}
        self.send_results: dict[str, dict[str, object]] = {}
        self.storage_summary = self._storage_summary()
        self.extension_version = ""
        self.extension_seen = 0.0
        self.startup_reset: list[str] = []
        self.startup_gated: list[str] = []
        from .safeio import trim_jsonl
        trim_jsonl(self.config.application_output_dir / "form_log.jsonl", FORM_LOG_LIMIT)
        self._restore_opened_and_gate_waiting()

    def _io_worker(self) -> None:
        """Serialize slow OneDrive/tracker/export work away from HTTP requests."""
        while True:
            name, action = self._io_jobs.get()
            if action is None:
                self._io_jobs.task_done()
                return
            started = time.perf_counter()
            error = ""
            try:
                action()
            except Exception as caught:  # the foreground route is already usable
                error = str(caught)[:300]
                self.notice("jobfilter background step", f"{name}: {error}", "error")
            finally:
                try:
                    from .metrics import append_jsonl
                    append_jsonl(self.config.output_dir / "timings.jsonl", {
                        "time": datetime_now(), "task": "apply", "step": name,
                        "seconds": round(time.perf_counter() - started, 3), "items": 1,
                        **({"error": error} if error else {}),
                    })
                finally:
                    self._io_jobs.task_done()

    def _enqueue_io(self, name: str, action) -> None:
        if not self._stopping.is_set():
            self._io_jobs.put((name, action))

    def _start_background(self, target, *args, name: str) -> threading.Thread | None:
        if self._stopping.is_set():
            return None
        def run() -> None:
            try:
                target(*args)
            finally:
                with self._threads_lock:
                    self._threads.discard(threading.current_thread())
        thread = threading.Thread(target=run, name=name, daemon=True)
        with self._threads_lock:
            self._threads.add(thread)
        thread.start()
        return thread

    def stop(self, timeout: float = 15.0) -> None:
        """Finish or cancel owned workers so no test/app instance writes after shutdown."""
        if self._stopping.is_set():
            return
        self._stopping.set()
        for cancellation in tuple(self.letter_cancellations.values()):
            cancellation.set()
        self.task.stop(timeout)
        deadline = time.monotonic() + max(0.0, timeout)
        while True:
            with self._threads_lock:
                threads = tuple(self._threads)
            if not threads or time.monotonic() >= deadline:
                break
            for thread in threads:
                thread.join(max(0.0, min(0.2, deadline - time.monotonic())))
        self._io_jobs.join()
        self._io_jobs.put(("stop", None))
        self._io_thread.join(max(0.0, deadline - time.monotonic()))

    def _write_manifest(self, row: dict[str, object], manifest: dict[str, object]) -> bool:
        from .safeio import atomic_write_json
        return atomic_write_json(Path(str(row["package_dir"])) / "application.json", manifest)

    def _confirmed_from_disk(self) -> set[str]:
        confirmed = set()
        for row in _queue_rows(self.config.application_output_dir):
            try:
                if self.manifest(row).get("confirmed_at"):
                    confirmed.add(str(row["application_id"]))
            except (OSError, ValueError):
                pass
        return confirmed

    def _restore_opened_and_gate_waiting(self) -> None:
        """Keep only the newest open form after restart and gate stale waiting titles once."""
        config = self.config
        output = config.application_output_dir
        opened = [row for row in _queue_rows(output) if row["submission_status"] == "opened" and not row["legacy"]]
        if opened:
            def changed(row):
                try: return str(self.manifest(row).get("status_updated_at") or "")
                except (OSError, ValueError): return ""
            current = max(opened, key=changed)
            self.current = str(current["application_id"])
            for row in opened:
                application_id = str(row["application_id"])
                if application_id == self.current:
                    continue
                try:
                    set_application_status(output, application_id, "not_submitted")
                    self.startup_reset.append(application_id)
                except (OSError, ValueError):
                    pass
        self.startup_gated.extend(item["label"] for item in self._apply_title_gate(_queue_rows(output)))
        self.confirmed = self._confirmed_from_disk()
        if self.startup_reset or self.startup_gated:
            from .metrics import append_jsonl
            append_jsonl(config.output_dir / "timings.jsonl", {
                "time": datetime_now(), "task": "startup", "step": "queue-cleanup", "seconds": 0,
                "items": len(self.startup_reset) + len(self.startup_gated),
                "reset": self.startup_reset, "gated": self.startup_gated,
            })

    def _apply_title_gate(self, rows: list[dict[str, object]]) -> list[dict[str, str]]:
        """Retire every queued non-manual package rejected by the current title rules."""
        from .scoring import load_keywords, title_gate
        try:
            keywords = load_keywords(self.config.keywords_path)
        except (OSError, ValueError):
            return []
        gated: list[dict[str, str]] = []
        for row in rows:
            status = str(row.get("submission_status") or "")
            if status not in {"needs_hook", "not_submitted", "approved"} or bool(row.get("manual")):
                continue
            gate = title_gate(str(row.get("title") or ""), keywords)
            if not gate or gate[0] != "DROP":
                continue
            manifest = self.manifest(row)
            manifest["title_gate_previous_status"] = status
            manifest["submission_status"] = "skipped"
            manifest["status_reason"] = "title gate"
            manifest["status_updated_at"] = datetime_now()
            manifest.pop("confirmed_at", None)
            self._write_manifest(row, manifest)
            application_id = str(row["application_id"])
            self.archive_outcome(application_id, "skipped", reason="title gate")
            self.confirmed.discard(application_id)
            gated.append({
                "id": application_id, "title": str(row.get("title") or ""),
                "employer": str(row.get("employer") or ""),
                "label": f"{row['title']} ({application_id})",
            })
        return gated

    def title_gated_rows(self) -> list[dict[str, str]]:
        rows = []
        for row in _queue_rows(self.config.application_output_dir):
            try:
                manifest = self.manifest(row)
            except (OSError, ValueError):
                continue
            if row["submission_status"] == "skipped" and manifest.get("status_reason") == "title gate":
                rows.append({"id": str(row["application_id"]), "title": str(row["title"]), "employer": str(row["employer"])})
        return rows

    def prepare_notes(self) -> dict[str, object]:
        """What the last Prepare left out and why (out/prepare_notes.json, Filter quality 2026-12-11): ads without
        text to open yourself, jobs of another profession or the other side of the person's field, jobs far from the
        person's targets, jobs moved to REVIEW, the same ad posted again and jobs a staffing agency's cap holds back.
        A job left out (another profession, far from the targets) carries ``job_url`` for "Prepare anyway", and
        ``prepared`` once it has a package."""
        config = self.config
        path = Path(config.output_dir) / "prepare_notes.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict):
            return {}
        from .store import canonicalize_url
        packaged = ({canonicalize_url(row["url"]) for row in _queue_rows(config.application_output_dir) if row.get("url")}
                    if any(data.get(name) for name in LEFT_OUT) else set())
        groups = {}
        for name in ("no_text", "moved_out", "far", "moved", "same_ad", "agency_cap"):
            items = data.get(name) or []
            if not isinstance(items, list):
                continue
            rows = []
            for item in items[:200]:
                if not isinstance(item, dict):
                    continue
                url = str(item.get("url") or "")
                row = ({key: str(item.get(key) or "") for key in ("title", "employer", "location", "reason")}
                       | {"url": url if url.startswith(("https://", "http://")) else ""})
                job_url = str(item.get("job_url") or "")
                if name in LEFT_OUT and job_url.startswith(("https://", "http://")):
                    row["job_url"] = job_url
                    row["prepared"] = canonicalize_url(job_url) in packaged
                rows.append(row)
            if rows:
                groups[name] = rows
        return {"time": str(data.get("time") or ""), "groups": groups} if groups else {}

    def prepare_anyway(self, url: str) -> dict[str, object]:
        """HQ's review of #10 (B): a job the last Prepare left out (another profession, far from the targets) gets
        its package after all: prepare-applications --job-url for this one job, then the PDFs and the extension's
        data. Only a job_url of prepare_notes.json is accepted."""
        if self.task.running:
            raise ValueError("Another step is still running.")
        groups = self.prepare_notes().get("groups") or {}
        item = next((row for name in LEFT_OUT for row in groups.get(name, []) if row.get("job_url") == url), None)
        if item is None:
            raise FileNotFoundError("This job is not among the jobs the last Prepare left out.")
        if item.get("prepared"):
            raise ValueError("This job already has a package.")
        if not self.task.start("prepare-anyway", [["prepare-applications", "--job-url", url, "--limit", "1"],
                                                  ["export-autofill"]]):
            raise ValueError("Another step is still running.")
        return {"started": url}

    def restore_title_gated(self, application_id: str) -> dict[str, object]:
        row = next((item for item in _queue_rows(self.config.application_output_dir)
                    if item["application_id"] == application_id), None)
        if row is None:
            raise FileNotFoundError("Application not found")
        manifest = self.manifest(row)
        if manifest.get("status_reason") != "title gate":
            raise ValueError("This application was not removed by the title filter.")
        previous = str(manifest.pop("title_gate_previous_status", "") or "not_submitted")
        manifest.pop("status_reason", None)
        manifest["submission_status"] = previous if previous in {"needs_hook", "not_submitted", "approved"} else "not_submitted"
        manifest["status_updated_at"] = datetime_now()
        self._write_manifest(row, manifest)
        return {"restored": application_id, "status": manifest["submission_status"]}

    def _storage_summary(self) -> str:
        from .storage import human_size, project_size
        report = project_size(self.config_path.parent)
        names = ", ".join(f"{item['name']} {human_size(int(item['bytes']))}" for item in report["largest"][:3])
        return f"Project {human_size(int(report['bytes']))}; largest: {names}"

    def notice(self, title: str, text: str, kind: str = "info") -> None:
        """A small notification window plus a line at the top of the app."""
        self.notices.append({"title": title, "text": text, "kind": kind, "time": time.strftime("%H:%M")})
        del self.notices[:-8]
        # Only what needs the person pops up (Farzad, 2026-12-08); everything else stays in the list in the window.
        if kind in {"error", "needs"}:
            self.notifier(title, text)

    def task_done(self, task: Task) -> None:
        title = TASK_TITLES.get(task.name, task.name)
        if task.failed:
            needs = [line for line in task.log if line.startswith("NEEDS YOU")]
            if needs:
                self.notice("jobfilter needs you", needs[-1].split(": ", 1)[-1], "needs")
            else:
                tail = _failure_line(task.log[:-1])
                self.notice(f"jobfilter stopped: {title}", tail, "error")
            return
        self.storage_summary = self._storage_summary()
        state = self.state(with_task=False)
        ready = sum(1 for p in state["packages"] if p["status"] in {"needs_hook", "not_submitted", "approved"} and p["ready"])
        opened = sum(1 for p in state["packages"] if p["status"] == "opened")
        waiting = len(state["waiting"])
        parts = [f"{ready} ready to open" if ready else "", f"{opened} form(s) open for your check" if opened else "",
                 f"{waiting} waiting for a letter" if waiting else ""]
        self.notice(f"jobfilter finished: {title}", ", ".join(filter(None, parts)) or "Nothing new to apply for.")

    @property
    def config(self) -> Config:
        config = Config.load(self.config_path)
        # Paths left at their defaults are relative: anchor them at the project folder, not the working directory.
        base = self.config_path.parent
        fixes = {
            name: base / getattr(config, name)
            for name in (
                "keywords_path", "cache_dir", "database_path", "output_dir", "companies_path",
                "indeed_import_path", "job_documents_dir", "application_workbook", "application_output_dir",
                "github_catalog_path", "github_cache_path", "applicant_profile_path", "answer_bank_path",
                "cv_data_path", "evidence_path", "cv_selection_dir", "experience_bank_path", "autofill_extension_dir",
                "application_archive_dir",
            )
            if not Path(getattr(config, name)).is_absolute()
        }
        return replace(config, **fixes) if fixes else config

    def bank(self, config: Config) -> Path:
        return config.job_documents_dir / "anschreiben_bausteine.yaml"

    def manual_paths(self) -> tuple[Path, Path, Path, Path, Path]:
        imports = self.config_path.parent / "imports"
        return (
            imports / "links.txt", imports / "links_done.txt", imports / "manual_pending.json",
            imports / "manual_drafts.json", imports / "manual_results.json",
        )

    def attachments_changed(self, config: Config) -> bool:
        """True when her attachment list or an attachment file changed since the extension's data was written
        (Track B, HQ 2026-12-13): every form then gets a fresh export first."""
        if not getattr(config, "attachment_index", False):
            return False
        from .attachtypes import attachments_key
        try:
            data = json.loads((config.autofill_extension_dir / "data" / "data.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        if "attachments_key" not in data:
            # Written before the fingerprint existed: stale only for a person with the named files (Anlagen), so her
            # first run after this update exports again; older setups keep their data.
            from .attachtypes import folder as anlagen
            return anlagen(config.job_documents_dir).is_dir()
        return data.get("attachments_key") != attachments_key(config.attachment_index_path, config.job_documents_dir)

    def refresh_attachments(self) -> dict[str, object]:
        """After "Confirm this list": the extension's data of the open prepared jobs again, with her files."""
        try:
            return self._export("", make_pdf=True)
        except Exception as error:  # noqa: BLE001 - the next form refreshes it; the page says why
            return {"error": str(error)[:300]}

    def exported(self, config: Config) -> set[str]:
        """IDs of the packages whose PDFs are in the extension, so their forms can be filled."""
        data_file = config.autofill_extension_dir / "data" / "data.json"
        if not data_file.exists():
            return set()
        text = None
        for attempt in range(4):   # OneDrive or the extension may hold the file a moment (2026-12-08)
            try:
                text = data_file.read_text(encoding="utf-8")
                break
            except OSError:
                time.sleep(0.25)
        if text is None:
            return set(getattr(self, "_exported_last", set()))
        try:
            data = json.loads(text)
            self._exported_last = {
                item["id"] for item in data["packages"]
                if not all(kind in item for kind in ("cv", "letter")) or all(
                    (config.autofill_extension_dir / str(item[kind]["path"])).is_file()
                    for kind in ("cv", "letter")
                )
            }
            return set(self._exported_last)
        except (ValueError, KeyError, TypeError):
            return set()

    def ready_rows(self, config: Config) -> list[dict[str, object]]:
        """Packages whose form can be opened, in queue order; Arbeitsagentur pages behind a CAPTCHA come last."""
        output = config.application_output_dir
        current_rows = _queue_rows(output) if output.is_dir() else []
        newly_gated = self._apply_title_gate(current_rows)
        if newly_gated:
            self.startup_gated.extend(item["label"] for item in newly_gated)
            current_rows = _queue_rows(output)
        exported = self.exported(config)
        # Winnability 3: every open package counts, also one outside the export window (made ready when it is next).
        rows = [
            row for row in current_rows
            if not row["legacy"] and row["submission_status"] in {"needs_hook", "not_submitted", "approved"}
            and row["application_url"]
            and (row["application_id"] in exported or not self.blocked_reason(row, self.manifest(row)))
            and row["application_id"] not in self.deferred and row["application_id"] not in self.processing
        ]
        later = {identifier: number for number, identifier in enumerate(self.requeued)}
        return sorted(rows, key=lambda row: (row["application_id"] in later, later.get(row["application_id"], -1),
                                             self.needs_captcha(row)))

    @staticmethod
    def manifest(row: dict[str, object]) -> dict[str, object]:
        path = Path(str(row["package_dir"])) / "application.json"
        for attempt in range(25):
            try:
                return json.loads(path.read_text(encoding="utf-8-sig"))
            except PermissionError:
                # Windows: a background thread is replacing the file; it is readable again a moment later.
                if attempt == 24:
                    raise
                time.sleep(0.02)
        raise PermissionError(path)

    def needs_captcha(self, row: dict[str, object]) -> bool:
        host = urlsplit(str(row["application_url"])).netloc
        return host.endswith("arbeitsagentur.de") and self.route_of(row)[0] != "email"

    def route_of(self, row: dict[str, object], manifest: dict[str, object] | None = None) -> tuple[str, str]:
        """One route per job (Letters, 2026-12-11): the portal form when there is one, else the e-mail draft when the
        ad or the employer's page gives an application address (jobfilter/maildraft.py)."""
        from .maildraft import route
        manifest = manifest if manifest is not None else self.manifest(row)
        try:
            brief = json.loads((Path(str(row["package_dir"])) / "letter_brief.json").read_text(encoding="utf-8-sig"))
        except (OSError, ValueError, KeyError):
            brief = {}
        return route(manifest, brief.get("ad_text_full") or brief.get("ad_text") or "")

    def _via(self, row: dict[str, object], manifest: dict[str, object] | None = None) -> str:
        return self.route_of(row, manifest)[0]

    def observations(self):
        from .learning import ObservationStore
        return ObservationStore(self.config.application_output_dir / "observed.json")

    def archive_outcome(self, application_id: str, status: str, *, reason: str = "") -> None:
        """Stellenarchiv entry for a package; failures are logged, never raised."""
        from .jdarchive import archive_package
        row = next((item for item in _queue_rows(self.config.application_output_dir)
                    if item["application_id"] == application_id), None)
        if row:
            archive_package(self.config.jd_archive_dir, row["package_dir"], status, reason=reason)

    def record_outcome(self, application_id: str, outcome: str) -> dict[str, int]:
        """Submitted teaches the answer bank; skipped forgets what was typed; later keeps it."""
        if not application_id or outcome not in {"submitted", "skipped"}:
            return {}
        archive = getattr(self, "archive_outcome", None)
        if archive is not None:
            archive(application_id, "applied" if outcome == "submitted" else "skipped")
        store = self.observations()
        if outcome == "skipped":
            store.discard(application_id)
            return {}
        if getattr(self.config, "answer_review", False):
            return self._review_after_sending(application_id, store.take_all(application_id))
        observed = store.take(application_id)
        if not observed:
            return {}
        row = next((item for item in _queue_rows(self.config.application_output_dir)
                    if item["application_id"] == application_id), {})
        from .learning import learn_submission
        try:
            counts = learn_submission(
                self.config.answer_bank_path, observed, employer=str(row.get("employer") or ""),
                title=str(row.get("title") or ""), package_id=application_id,
            )
        except (OSError, ValueError) as error:
            self.notice("jobfilter: answer bank not updated", str(error)[:200])
            return {}
        new = counts.get("learned", 0) + counts.get("updated", 0)
        if new or counts.get("pending"):
            text = f"{new} answer(s) learned"
            if counts.get("pending"):
                text += f", {counts['pending']} fact(s) to confirm on the Answer bank page"
            self.notice("jobfilter: answer bank learned", text + ".")
        return counts

    def review_store(self):
        from .answerreview import ReviewStore
        return ReviewStore(self.config.application_output_dir / "answer_review.json")

    def answer_review(self) -> dict[str, object]:
        """The answers of sent applications still to save or drop (setting answer_review)."""
        items = self.review_store().items()
        return {"items": items, "count": len(items), "on": bool(getattr(self.config, "answer_review", False))}

    def _extension_profile(self) -> dict[str, object]:
        try:
            data = json.loads((self.config.autofill_extension_dir / "data" / "data.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return dict(data.get("profile") or {}) if isinstance(data, dict) else {}

    def _review_after_sending(self, application_id: str, kept: dict[str, object]) -> dict[str, int]:
        """Sent (setting answer_review): list what was typed and what Claude answered; nothing is learned on its own."""
        from .answerreview import build_items
        row = next((item for item in _queue_rows(self.config.application_output_dir)
                    if item["application_id"] == application_id), {})
        employer, title = str(row.get("employer") or ""), str(row.get("title") or "")
        try:
            items = build_items(kept, employer=employer, title=title, profile=self._extension_profile())
            count = self.review_store().add(application_id, items, employer=employer, title=title)
        except (OSError, ValueError) as error:
            self.notice("jobfilter: answers not listed", str(error)[:200])
            return {}
        if count:
            self.notice("jobfilter: answers to check", f"{count} answer(s) from this form are on the Answer bank page: "
                        "save, edit or drop each one.")
        return {"review": count}

    def _keep_claude(self, application_id: str, items: list[dict[str, object]]) -> None:
        """Every question that went to Claude, with Claude's answer (setting answer_review). Never blocks an answer."""
        if not getattr(self.config, "answer_review", False) or not application_id or not items:
            return
        try:
            self.observations().asked(application_id, items)
        except (OSError, ValueError):
            pass

    def apply_next(self, done: str = "", outcome: str = "", *, open_next: bool = True) -> dict[str, object]:
        """Record the result of the open form, then open the next one. Never submits anything. With ``open_next``
        False (ATS Match: the person confirms the keywords first) only the next job is named, nothing opens."""
        started = time.perf_counter()
        config = self.config
        output = config.application_output_dir
        finish_done = None
        if done:
            if outcome not in {"submitted", "skipped", "later", "not_sent"}:
                raise ValueError("Unknown outcome")
            cancellation = self.letter_cancellations.get(done) if outcome != "not_sent" else None
            if cancellation:
                self.letter_cancel_outcomes[done] = outcome
                cancellation.set()
            self.processing.add(done)
            def finish_done(done=done, outcome=outcome):
                try:
                    current_status = next((str(row["submission_status"]) for row in _queue_rows(output)
                                           if row["application_id"] == done), "")
                    if outcome == "not_sent":
                        # "Next form, not sent yet" (Held-letter fix, 2026-12-11): the package stays open and goes
                        # back to the queue, its letter and "Ich bewerbe mich" stay; nothing goes to the tracker.
                        if current_status in {"approved", "opened"}:
                            done_row = next(row for row in _queue_rows(output) if row["application_id"] == done)
                            confirmed_at = self.manifest(done_row).get("confirmed_at")
                            set_application_status(output, done, "not_submitted")
                            if confirmed_at:
                                manifest = self.manifest(done_row)
                                manifest["confirmed_at"] = confirmed_at
                                self._write_manifest(done_row, manifest)
                        return
                    if outcome == "later" and current_status == "needs_hook":
                        done_row = next((row for row in _queue_rows(output) if row["application_id"] == done), None)
                        if done_row:
                            manifest = self.manifest(done_row)
                            manifest.pop("confirmed_at", None)
                            self._write_manifest(done_row, manifest)
                    else:
                        set_application_status(output, done, "not_submitted" if outcome == "later" else outcome)
                    self.record_outcome(done, outcome)
                finally:
                    self.processing.discard(done)
            if outcome == "later":
                self.deferred.add(done)
            if outcome == "not_sent":
                self.requeued = [item for item in self.requeued if item != done] + [done]
            else:
                self.confirmed.discard(done)
            if self.current == done:
                self.current = ""
            self.form_states.pop(done, None)
        rows = self.ready_rows(config)
        if outcome == "not_sent":
            rows = [row for row in rows if row["application_id"] != done]   # the next form, not this one again
        if not rows:
            self.current = ""
            if finish_done:
                self._enqueue_io("status writes + tracker sync", lambda: (finish_done(), self._sync_after(config, outcome)))
            self.notice("jobfilter: no more forms", "Every ready application is done or set aside for later.")
            elapsed = time.perf_counter() - started
            from .metrics import append_jsonl
            self._enqueue_io("apply timing record", lambda: append_jsonl(config.output_dir / "timings.jsonl", {
                "time": datetime_now(), "task": "apply", "step": "open route",
                "seconds": 0, "request_seconds": round(elapsed, 3), "items": 0,
            }))
            return {"opened": "", "left": 0, "tracker_note": ""}
        row = rows[0]
        application_id = str(row["application_id"])
        if self.needs_claude_letter(row):
            if finish_done:
                self._enqueue_io("status writes + tracker sync", lambda: (finish_done(), self._sync_after(config, outcome)))
            return {"opened": "", "waiting": application_id, "title": row["title"], "employer": row["employer"],
                    "message": self.letter_first(row), "left": len(rows), "tracker_note": ""}
        try:
            self.make_ready(application_id)      # outside the export window: build and export it first
        except ValueError as error:
            if finish_done:
                self._enqueue_io("status writes + tracker sync", lambda: (finish_done(), self._sync_after(config, outcome)))
            return {"opened": "", "next": application_id, "title": row["title"], "employer": row["employer"],
                    "error": f"{row['title']}: {error}", "left": len(rows), "tracker_note": ""}
        if not open_next:
            if finish_done:
                self._enqueue_io("status writes + tracker sync", lambda: (finish_done(), self._sync_after(config, outcome)))
            manifest = self.manifest(row)
            return {"next": application_id, "title": row["title"], "employer": row["employer"],
                    "review_keywords": not manifest.get("confirmed_at") and
                    (Path(str(row["package_dir"])) / "cv_tailoring.json").is_file(),
                    "left": len(rows) - 1, "tracker_note": ""}
        needs_letter = row["submission_status"] == "needs_hook"
        self.processing.add(application_id)
        self.current = application_id
        route_started = time.perf_counter()
        via = self.open_route(config, row)
        route_seconds = time.perf_counter() - route_started

        def after_open():
            try:
                if finish_done:
                    finish_done()
                status_started = time.perf_counter()
                if not needs_letter:
                    self._mark_opened(application_id)   # its status now, not the one read before the form opened
                from .metrics import append_jsonl
                append_jsonl(config.output_dir / "timings.jsonl", {
                    "time": datetime_now(), "task": "apply", "step": "status writes",
                    "seconds": round(time.perf_counter() - status_started, 3), "items": 1,
                })
                export_started = time.perf_counter()
                self._top_up_extension(application_id)
                append_jsonl(config.output_dir / "timings.jsonl", {
                    "time": datetime_now(), "task": "apply", "step": "export top-up",
                    "seconds": round(time.perf_counter() - export_started, 3), "items": 1,
                })
                tracker_started = time.perf_counter()
                self.sync_tracker(config)
                append_jsonl(config.output_dir / "timings.jsonl", {
                    "time": datetime_now(), "task": "apply", "step": "tracker sync",
                    "seconds": round(time.perf_counter() - tracker_started, 3), "items": 1,
                })
            finally:
                self.processing.discard(application_id)

        self._enqueue_io("apply follow-up", after_open)
        request_seconds = time.perf_counter() - started
        from .metrics import append_jsonl
        # This small record is queued behind the follow-up; no OneDrive write delays this request.
        self._enqueue_io("apply timing record", lambda: append_jsonl(config.output_dir / "timings.jsonl", {
            "time": datetime_now(), "task": "apply", "step": "open route",
            "seconds": round(route_seconds, 3), "request_seconds": round(request_seconds, 3), "items": 1,
        }))
        return {
            "opened": application_id, "title": row["title"], "employer": row["employer"], "via": via,
            "left": len(rows) - 1, "tracker_note": "",
        }

    def _sync_after(self, config, outcome: str) -> str:
        """The tracker sync after a recorded outcome; none for "Next form, not sent yet" (nothing happened)."""
        return "" if outcome == "not_sent" else self.sync_tracker(config)

    def _mark_opened(self, application_id: str) -> None:
        """This package's form is open: approved, then opened, from the status it has now. "Open form" may have done
        it already while its letter became a PDF (Held-letter fix, 2026-12-11: "Cannot change <id> from opened to
        approved" stopped the letter); a status before the letter exists or after it was sent stays."""
        output = self.config.application_output_dir
        status = next((str(row["submission_status"]) for row in _queue_rows(output)
                       if row["application_id"] == application_id), "")
        if status == "not_submitted":
            set_application_status(output, application_id, "approved")
            status = "approved"
        if status == "approved":
            set_application_status(output, application_id, "opened")

    def _ats_stamp(self) -> str:
        """What the keywords of an ad depend on besides the ad: the extraction rules and the person's facts."""
        from .keywords import EXTRACTION_VERSION
        config = self.config
        parts = [EXTRACTION_VERSION]
        for path in (config.evidence_path, config.cv_data_path, Path(config.job_documents_dir) / "ats_not_mine.yaml"):
            try:
                parts.append(str(Path(path).stat().st_mtime_ns))
            except (OSError, TypeError, ValueError):
                parts.append("-")
        return "|".join(parts)

    def _ad_text(self, row: dict[str, object]) -> str:
        """The ad as plain text, for reading it before the keywords are confirmed (Farzad, 2026-12-08)."""
        from .keywords import html_text
        try:
            manifest = self.manifest(row)
        except (OSError, ValueError):
            return ""
        return html_text(str(manifest.get("full_text") or ""))[:15000]

    def prewarm_ats(self) -> None:
        """ATS Match: the keyword rules and the person's facts are read once in the background after the start, so
        the first Keywords window opens quickly (it took up to 20 seconds on Windows)."""
        if not _ats_on(self.config):
            return
        def work() -> None:
            try:
                from . import atsreport
                rows = [row for row in _queue_rows(self.config.application_output_dir)
                        if str(row.get("submission_status")) in {"needs_hook", "not_submitted", "approved", "opened"}]
                # Every open package, one after the other: the Keywords window then opens at once, and the message
                # for the setup chat covers every family.
                for row in rows:
                    if self._ats_stamps.get(str(row["application_id"])) == self._ats_stamp():
                        continue
                    folder = Path(str(row["package_dir"]))
                    with atsreport._WRITE:
                        atsreport.reanalyse(folder, self.config)
                    self._ats_stamps[str(row["application_id"])] = self._ats_stamp()
            except Exception as error:  # noqa: BLE001 - only a head start; the window reads it when opened
                print(f"ATS prewarm: {type(error).__name__}: {error}", flush=True)
        self._start_background(work, name="jobfilter-ats-prewarm")

    def open_keyword_review(self, application_id: str) -> dict[str, object]:
        """Publish the document holds before opening the job page for keyword review."""
        row, _ = self._ats_folder(application_id)
        if row["submission_status"] not in {"needs_hook", "not_submitted", "approved", "opened"}:
            raise ValueError("This application is no longer open.")
        if self.manifest(row).get("confirmed_at"):
            raise ValueError("The keywords for this application are already confirmed.")
        if application_id not in self._top_up_extension(application_id, make_pdf=False).get("packages", []):
            raise ValueError("The form data could not be updated. Update PDFs and form data, then try again.")
        self.opener([str(row["application_url"])])
        return {"opened": application_id}

    def confirm_keywords(self, application_id: str, send: list[str]) -> dict[str, object]:
        """ATS Match (Farzad, 2026-12-08): the person saw the keywords and ticked the ones Claude may use. That is the
        decision to apply ("Ich bewerbe mich"): the CV and letter are written for the job page already open."""
        from . import atsreport, atswriter
        from .safeio import discard
        row, folder = self._ats_folder(application_id)
        if str(row["submission_status"]) not in {"needs_hook", "not_submitted", "approved", "opened"}:
            raise ValueError("This application is no longer open.")
        if application_id in self.letter_cancellations:
            raise ValueError("The CV and the letter for this job are being written already.")
        try:
            backed = {str(item["concept"]) for item in self.ats_section(application_id).get("backed") or []}
        except Exception:
            if send:
                raise
            backed = set()
        with atsreport._WRITE:
            atswriter.write_skipped(folder, backed - set(send))
        manifest = self.manifest(row)
        manifest["without_keywords"] = not send
        manifest.pop("letter_error", None)
        manifest["cv_final"] = False
        manifest["confirmed_at"] = datetime_now()
        _freeze_chance(manifest)
        # This is an internal rebuild of a prepared package. Publish the writing state with confirmation so
        # every exporter keeps the old PDFs on hold until the new letter is rendered.
        manifest["submission_status"] = "needs_hook"
        manifest["status_updated_at"] = manifest["confirmed_at"]
        if not self._write_manifest(row, manifest):
            raise OSError("The package could not be saved. Try confirming again.")
        self.cv_pending.add(application_id)
        self.current = application_id
        self.confirmed.add(application_id)
        via = self._via(row, manifest)
        for name in ("hook.json", atswriter.LETTER_FILE):   # a letter written before the keywords were confirmed
            discard(folder / name)
        row = {**row, "submission_status": "needs_hook"}
        cancel = threading.Event()
        self.letter_cancellations[application_id] = cancel
        self.letter_states[application_id] = {"state": "writing", "text": "Writing your CV and letter", "source": ""}

        def work() -> None:
            try:
                if via == "form":
                    # The tab is already open. Refresh the hold while both documents are being written.
                    self._top_up_extension(application_id)
                self._write_letter(application_id, row, via, cancel, False)
            finally:
                if application_id in self.cv_pending:
                    self.cv_pending.discard(application_id)
                    self._top_up_extension(application_id)   # the uploads are not held any longer

        self._start_background(work, name=f"jobfilter-keywords-{application_id}")
        return {"confirmed": True, "confirmed_at": manifest["confirmed_at"], "id": application_id, "writing": True,
                "send": sorted(backed & set(send))}

    def confirm_apply(self, application_id: str) -> dict[str, object]:
        """Record the user's token-spend confirmation, then prepare this application."""
        if not application_id or application_id != self.current:
            raise ValueError("This is no longer the open application. Open it again before confirming.")
        row = next((item for item in _queue_rows(self.config.application_output_dir)
                    if item["application_id"] == application_id), None)
        if row is None or row["submission_status"] not in {"needs_hook", "not_submitted", "approved", "opened"}:
            raise ValueError("This application is no longer available for confirmation.")
        if (_ats_on(self.config)
                and (Path(str(row["package_dir"])) / "cv_tailoring.json").is_file()
                and not self.manifest(row).get("confirmed_at")):
            raise ValueError('Use "Write my CV and letter" in the Keywords window to confirm this application.')
        self.confirmed.add(application_id)
        manifest = self.manifest(row)
        manifest["confirmed_at"] = datetime_now()
        _freeze_chance(manifest)
        self._write_manifest(row, manifest)
        needs_letter = row["submission_status"] == "needs_hook"
        if needs_letter:
            self._start_letter(application_id, row, self._via(row))
        else:
            self._mark_opened(application_id)
            # The letter exists already: the CV may still be reworded once (cv_rephrase), then the PDFs follow.
            self._start_background(self._rephrase_then_export, row, name=f"jobfilter-cv-{application_id}")
        return {"confirmed": True, "confirmed_at": manifest["confirmed_at"], "id": application_id, "letter_started": needs_letter}

    def _rephrase_cv(self, row: dict[str, object]) -> dict[str, object]:
        """Reword the tailored CV of the confirmed application once (cv_rephrase); never for a prefetched one."""
        config = self.config
        folder = Path(str(row["package_dir"]))
        if self.cv_states.get(str(row["application_id"]), {}).get("ats_done"):
            return {"done": False, "reason": "ATS Match wrote this CV"}
        if not getattr(config, "cv_rephrase", False) or not (folder / "cv_tailoring.json").is_file():
            return {"done": False}
        started = time.perf_counter()
        try:
            from .cvrephrase import rephrase_package
            result = rephrase_package(folder, config, runner=self.answer_runner,
                                      usage_path=config.application_output_dir.parent / "usage.jsonl")
        except Exception as error:  # noqa: BLE001 - the rule-based CV stays; the application goes on
            result = {"done": False, "reason": f"CV rewording failed, the rule-based CV stays: {error}"}
        from .metrics import append_jsonl
        append_jsonl(config.output_dir / "timings.jsonl", {
            "time": datetime_now(), "task": "cv", "step": "rephrase", "application_id": str(row["application_id"]),
            "seconds": round(time.perf_counter() - started, 3), "items": int(result.get("changed") or 0),
        })
        self.cv_states[str(row["application_id"])] = result
        return result

    def _ats_write(self, row: dict[str, object], *, letter: bool, cv: bool = True) -> dict[str, object]:
        """ATS Match (setting ats_match): one Claude Haiku request writes the CV's skills and task bullets and the
        letter's parts from the ad's backed keywords (jobfilter/atswriter.py); every line is checked. Without Claude
        Code, or with another letter writer, today's path runs instead (``done`` False)."""
        config = self.config
        folder = Path(str(row["package_dir"]))
        if getattr(config, "letter_writer", "claude") != "claude":
            return {"done": False, "reason": "the letter writer is not Claude"}
        started = time.perf_counter()
        try:
            from .atswriter import SYSTEM, write_application
            from .claude_writer import ClaudeUnavailable, ask_claude, check_plan
            usage_path = config.application_output_dir.parent / "usage.jsonl"

            def ask(text: str):
                return ask_claude(text, model=getattr(config, "letter_model", "") or getattr(config, "claude_model", "haiku"), runner=self.answer_runner,
                                  usage_path=usage_path, purpose="ats", jobs=1, fields=1, structured_output=False,
                                  return_usage=True, system_prompt=SYSTEM, effort=getattr(config, "letter_effort", ""))

            check_plan(self.answer_runner)
            result = write_application(folder, config, ask=ask, letter=letter, cv=cv)
        except ClaudeUnavailable as error:
            result = {"done": False, "reason": f"Claude is not available, today's CV and letter path runs: {error}"}
        except Exception as error:  # noqa: BLE001 - today's path runs; the application goes on
            result = {"done": False, "reason": f"ATS Match writing failed, today's path runs: {error}"}
        from .metrics import append_jsonl
        append_jsonl(config.output_dir / "timings.jsonl", {
            "time": datetime_now(), "task": "ats", "step": "write", "application_id": str(row["application_id"]),
            "seconds": round(time.perf_counter() - started, 3), "items": int(result.get("refused") or 0),
        })
        self.cv_states[str(row["application_id"])] = {**result, "ats_done": bool(result.get("done"))}
        return result

    def _ats_measure(self, row: dict[str, object]) -> None:
        """After the documents are written: the share of the ad's keywords in the CV and the letter (no tokens)."""
        if not _ats_on(self.config):
            return
        try:
            from .atswriter import measure_package
            measure_package(Path(str(row["package_dir"])), self.config)
        except Exception:  # noqa: BLE001 - the measurement never stops an application
            pass

    def _rephrase_then_export(self, row: dict[str, object]) -> None:
        application_id = str(row["application_id"])
        if _ats_on(self.config) and self._ats_write(row, letter=False).get("done"):
            self._ats_measure(row)
        self._rephrase_cv(row)
        self._enqueue_io("export confirmation", lambda: self._top_up_extension(application_id))

    def _start_letter(self, application_id: str, row: dict[str, object], via: str, *, prefetch: bool = False,
                      rewrite: str = "") -> None:
        if application_id in self.letter_cancellations:
            return
        cancel = threading.Event()
        self.letter_cancellations[application_id] = cancel
        self.letter_states[application_id] = {"state": "writing", "text": "Writing your letter", "source": ""}
        self._start_background(
            self._write_letter, application_id, row, via, cancel, prefetch, rewrite,
            name=f"jobfilter-letter-{application_id}",
        )

    def _write_letter(
        self, application_id: str, row: dict[str, object], via: str,
        cancel: threading.Event, prefetch: bool, rewrite: str = "",
    ) -> None:
        """Write, render and export one letter. ``rewrite``: "Write again" (Held-letter fix, 2026-12-11) with the
        status the package had: ATS Match writes the letter again with the ad's keywords (fix round 2026-12-12) but
        not the CV (the CV stays as it is in the form; the CV's rewording runs once per package anyway), and a package
        whose form was open is "opened" again."""
        config = self.config
        folder = Path(str(row["package_dir"]))
        started = time.perf_counter()
        source = "standard"
        reason = ""
        # Writer B runs only after "Ich bewerbe mich"; a letter written ahead (letter_prefetch) stays classic.
        if str(getattr(config, "writer", "classic")) == "agent" and not prefetch:
            if self._agent_letter(application_id, row, via, cancel, rewrite):
                self.letter_cancellations.pop(application_id, None)
                self.letter_cancel_outcomes.pop(application_id, None)
                return
        try:
            if (not prefetch and _ats_on(config)
                    and not self.manifest(row).get("without_keywords")):
                # ATS Match: one request writes the CV lines and the letter's parts (hook.json); the rewording below
                # then steps aside and write_hook_on_demand finds the letter written. "Write again": the letter only.
                self._ats_write(row, letter=True, cv=not rewrite)
            if not prefetch:
                self._rephrase_cv(row)  # before the letter: one export below carries both PDFs
            if application_id in self.cv_pending:
                manifest = self.manifest(row)
                manifest["cv_final"] = True
                self._write_manifest(row, manifest)
            self.cv_pending.discard(application_id)   # the CV is final: the export below may hand it to the form
            from .claude_writer import write_hook_on_demand
            result = write_hook_on_demand(
                config.application_output_dir, self.bank(config), application_id,
                writer=config.letter_writer, model=config.letter_model or config.claude_model,
                runner=self.answer_runner, cancelled=cancel.is_set, effort=getattr(config, "letter_effort", ""),
            )
            source, reason = str(result.get("source") or "standard"), str(result.get("reason") or "")
            if source == "standard":
                # A new standard letter needs a new choice: an earlier "Use the standard letter anyway" was for the
                # letter then (Output quality, 2026-12-10).
                fresh = self.manifest(row)
                if fresh.pop("standard_letter_ok", None):
                    self._write_manifest(row, fresh)
            write_seconds = time.perf_counter() - started
            if cancel.is_set() or result.get("discarded"):
                self._discard_letter(folder, self.letter_cancel_outcomes.get(application_id, "later"))
                self.letter_states[application_id] = {"state": "discarded", "text": "Letter discarded", "source": source}
                return
            render_started = time.perf_counter()
            from .applications import render_existing_letter, set_application_status
            profile = load_profile(config.applicant_profile_path)
            render_existing_letter(
                config.application_output_dir, config.job_documents_dir, application_id,
                applicant_status=config.applicant_status, graduation_date=config.graduation_date,
                start_date=profile.get("start_date", ""), applicant_file_stem=config.applicant_file_stem,
            )
            completed = self.manifest(row)
            if completed.pop("letter_error", None):
                self._write_manifest(row, completed)
            render_seconds = time.perf_counter() - render_started
            if not prefetch:
                self._ats_measure(row)
            if cancel.is_set():
                self._discard_letter(folder, self.letter_cancel_outcomes.get(application_id, "later"))
                self.letter_states[application_id] = {"state": "discarded", "text": "Letter discarded", "source": source}
                return
            export_started = time.perf_counter()
            export_report = self._top_up_extension(self.current or application_id)
            export_total = time.perf_counter() - export_started
            pdf_seconds = float(export_report.get("conversion_seconds") or 0)
            export_seconds = max(0.0, export_total - pdf_seconds)
            if not prefetch and (self.current == application_id or rewrite == "opened"):
                self._mark_opened(application_id)
            text = f"Letter ready: {source}"
            if reason:
                text += f" ({reason})"
            fallback = self.writer_fallback.pop(application_id, "")
            if fallback:
                text = fallback + " " + text
            held = source == "standard" and not self.manifest(row).get("standard_letter_ok")
            from . import lettercheck
            marked = lettercheck.open_marks(folder)
            if held:
                # Output quality, 2026-12-10: a standard letter is never uploaded on its own; the person chooses.
                # Fix round (2026-12-12): the standard letter comes only when Claude could not be reached or wrote
                # nothing usable, and the line says so.
                text = ("Letter needs you: Claude could not write this letter" + (f" ({reason})" if reason else "")
                        + ". Nothing is uploaded until you choose Write again or Use the standard letter anyway.")
            elif marked:
                # letter_check review: the letter waits for the person's check of each doubted sentence.
                held = True
                text = "Letter needs you: " + lettercheck.summary(folder) + "."
            self.letter_states[application_id] = {
                "state": "hold" if held else "ready", "text": text, "source": source, "reason": reason,
                "ready_at": datetime_now(),
            }
            from .metrics import append_jsonl
            self.sync_tracker(config)
            for step, seconds in (("write", write_seconds), ("render", render_seconds), ("pdf", pdf_seconds), ("export", export_seconds)):
                append_jsonl(config.output_dir / "timings.jsonl", {
                    "time": datetime_now(), "task": "letter", "step": step,
                    "application_id": application_id, "seconds": round(seconds, 3), "items": 1,
                })
            if via == "email" and not prefetch and self.current == application_id:
                address = self.route_of(row)[1]
                if address:
                    self.open_draft(config, row, address)
            if not prefetch and held and marked:
                self.notice("jobfilter: letter needs you", f"{row['title']}: {len(marked)} sentence(s) to check. "
                            "Open the letter window: True, keep or Remove.")
            elif not prefetch and held:
                self.notice("jobfilter: letter needs you", f"{row['title']}: the standard letter is held. "
                            "Choose Write again or Use the standard letter anyway in the jobfilter window.")
            elif not prefetch:
                self.notice("jobfilter: letter ready", f"{row['title']}: {source}. Check it before you submit.")
            if config.letter_prefetch and not prefetch and not _ats_on(config):
                follower = next((item for item in self.ready_rows(config)
                                 if item["application_id"] != application_id and item["submission_status"] == "needs_hook"), None)
                if follower:
                    self._start_letter(str(follower["application_id"]), follower, "prefetch", prefetch=True)
        except Exception as error:
            self.letter_states[application_id] = {
                "state": "error", "text": f"Letter could not be prepared: {error}", "source": source,
            }
            failed_manifest = self.manifest(row)
            failed_manifest["letter_error"] = str(error)
            self._write_manifest(row, failed_manifest)
            if failed_manifest.get("cv_final"):
                self.letter_states[application_id]["text"] = f"CV ready. Cover letter missing: {error}"
                self._top_up_extension(application_id)
                self.letter_states[application_id]["cv_ready_at"] = datetime_now()
            self.notice("jobfilter: letter needs you", str(error)[:300], "error")
        finally:
            self.letter_cancellations.pop(application_id, None)
            self.letter_cancel_outcomes.pop(application_id, None)

    # -- Writer B (writer: agent, 2026-12-12) ---------------------------------------------------------------------

    def _agent_letter(self, application_id: str, row: dict[str, object], via: str, cancel: threading.Event,
                      rewrite: str = "") -> bool:
        """Claude Code writes the letter and the CV changes in one session (jobfilter/agentwriter.py). True when this
        is done (a letter, or a state that asks the person something); False when Claude Code cannot be used, so
        the classic writer takes over and the window says so."""
        from . import agentwriter
        from .metrics import append_jsonl
        config = self.config
        folder = Path(str(row["package_dir"]))
        note = self.writer_notes.pop(application_id, "")
        before = self.manifest(row)
        # A letter that is already there stays until the new one is built (HQ's real run, 2026-12-12: a failed
        # "Write again" left the package without any letter).
        earlier = str(before.get("cover_letter") or "")
        has_earlier = (bool(earlier) and (folder / earlier).is_file()
                       and str(before.get("submission_status") or "") != "needs_hook")
        self.letter_states[application_id] = {"state": "writing", "source": "agent",
                                              "text": "Claude is writing your letter and CV (about one to three minutes)"
                                              + ("; your earlier letter stays until the new one is ready" if has_earlier else "")}

        def kept(reason: str) -> bool:
            text = f"The new letter could not be written ({reason}). Your earlier letter is still there."
            self.letter_states[application_id] = {"state": "kept", "text": text, "source": "agent",
                                                  "ready_at": datetime_now()}
            self.notice("jobfilter: letter not rewritten", f"{row['title']}: {text}"[:300], "error")
            return True

        try:
            result = agentwriter.write(folder, config, before, note=note, runner=self.agent_runner)
        except agentwriter.WriterProblem as problem:
            if problem.kind in {"knockout", "limit"}:
                # A requirement she does not meet (no letter), or the plan's limit (the daily run moves it on).
                manifest = self.manifest(row)
                if problem.kind == "knockout":
                    manifest["knockout"] = str(problem)
                    self._write_manifest(row, manifest)
                self.letter_states[application_id] = {"state": problem.kind, "source": "agent", "text": str(problem),
                                                      "writer_problem": problem.kind}
                return True
            if has_earlier and problem.kind != "needs_ad":
                return kept(str(problem))
            if problem.kind == "unavailable":
                self.writer_fallback[application_id] = f"Claude Code could not be used ({problem}), so the classic writer wrote this letter."
                self.letter_states[application_id] = {"state": "writing", "source": "",
                                                      "text": "Claude Code could not be used; the classic writer is writing"}
                return False
            manifest = self.manifest(row)
            manifest["letter_error"] = str(problem)
            self._write_manifest(row, manifest)
            self.letter_states[application_id] = {"state": "needs_ad" if problem.kind == "needs_ad" else "error",
                                                  "text": str(problem), "source": "agent", "writer_problem": problem.kind}
            self.notice("jobfilter: letter needs you", f"{row['title']}: {problem}"[:300], "error")
            return True
        except Exception as error:  # noqa: BLE001 - a fault of the app's own steps: show it, no standard letter
            if has_earlier:
                return kept(str(error))
            self.letter_states[application_id] = {"state": "error", "source": "agent",
                                                  "text": f"Letter could not be prepared: {error}"}
            self.notice("jobfilter: letter needs you", str(error)[:300], "error")
            return True
        if cancel.is_set():
            self._discard_letter(folder, self.letter_cancel_outcomes.get(application_id, "later"))
            self.letter_states[application_id] = {"state": "discarded", "text": "Letter discarded", "source": "agent"}
            return True
        manifest = self.manifest(row)
        manifest.update({"cover_letter": result["cover_letter"], "submission_status": "not_submitted",
                         "cv_final": True, "letter_writer": "agent", "status_updated_at": datetime_now()})
        if result.get("cv_file"):
            manifest["selected_cv"] = result["cv_file"]   # a new name when the earlier CV file stayed locked
        for key in ("letter_error", "standard_letter_ok"):
            manifest.pop(key, None)
        self._write_manifest(row, manifest)
        self.cv_pending.discard(application_id)
        self._check_written_package(folder)
        self.prepare_errors.pop(application_id, None)
        export_started = time.perf_counter()
        # This job on top of the window, whatever form is open: its PDFs are made now, then the record again with them.
        self._top_up_extension(application_id)
        self._check_written_package(folder)
        if self.current == application_id or rewrite == "opened":
            self._mark_opened(application_id)
        run = result["run"]
        usage = run.get("usage") or {}
        tokens = sum(int(usage.get(key) or 0) for key in ("input_tokens", "output_tokens", "cache_creation_input_tokens"))
        open_items = agentwriter.open_items(folder)
        text = f"Letter ready: written by Claude in {run.get('seconds')} s"
        if open_items:
            text += f". {len(open_items)} marked item(s) wait for you in the letter window; uploads wait until then"
        self.letter_states[application_id] = {"state": "hold" if open_items else "ready", "text": text,
                                              "source": "agent", "ready_at": datetime_now()}
        # One line per Claude session in writer_usage.jsonl (agentwriter.log_session); none here (HQ 2026-12-13).
        self.sync_tracker(config)
        if via == "email" and self.current == application_id:
            address = self.route_of(row)[1]
            if address:
                self.open_draft(config, row, address)
        self.notice("jobfilter: letter ready", f"{row['title']}: written by Claude. "
                    + ("Decide the marked sentences in the letter window." if open_items else "Check it before you submit."))
        return True

    def writer_section(self, application_id: str) -> dict[str, object]:
        """The letter window's Writer B part: Claude's notes and questions, the keywords, open fields, the run."""
        from . import agentwriter
        row = next((item for item in _queue_rows(self.config.application_output_dir)
                    if item["application_id"] == application_id), None)
        if row is None:
            return {}
        folder = Path(str(row["package_dir"]))
        review = agentwriter.load_review(folder)
        state = self.letter_states.get(application_id) or {}
        if not review and state.get("source") != "agent":
            return {"enabled": str(getattr(self.config, "writer", "classic")) == "agent"}
        letter = agentwriter.current_letter(folder)
        run = review.get("run") or {}
        from . import quality
        record = quality.load(folder)
        out = agentwriter.current_out(folder)
        newest = max((path.stat().st_mtime for path in (out.glob("letter*.json") if out else [])), default=0.0)
        stored = (folder / "quality.json").stat().st_mtime if (folder / "quality.json").is_file() else 0.0
        if not record or stored < newest:
            try:
                record = quality.build(folder, self.config)
            except Exception:  # noqa: BLE001 - the window opens without the record
                record = record or {}
        return {"enabled": True, "quality": record, "notes": review.get("notes") or [], "questions": review.get("questions") or [],
                "fields": review.get("fields") or [], "keywords": review.get("keywords") or [],
                "fixes": review.get("fixes") or [], "cv": review.get("cv") or {},
                "text": "\n\n".join([*map(str, letter.get("paragraphs") or []), str(letter.get("closing") or "")]) if letter else "",
                "seconds": run.get("seconds"), "usage": run.get("usage") or {},
                "needs_ad": state.get("writer_problem") == "needs_ad", "problem": state.get("text", "") if state.get("state") in {"error", "needs_ad", "kept"} else ""}

    def _writer_row(self, application_id: str) -> tuple[dict[str, object], Path]:
        row = self._open_row(application_id)
        if application_id in self.letter_cancellations:
            raise ValueError("The letter for this job is being written; wait until it is ready.")
        return row, Path(str(row["package_dir"]))

    def writer_decide(self, application_id: str, index: int, decision: str) -> dict[str, object]:
        from . import agentwriter
        row, folder = self._writer_row(application_id)
        review = agentwriter.decide(folder, self.config, index, decision, self.manifest(row))
        return self._writer_after_change(application_id, row, review.get("cover_letter"))

    def writer_save(self, application_id: str, text: str) -> dict[str, object]:
        from . import agentwriter
        row, folder = self._writer_row(application_id)
        review = agentwriter.save_edit(folder, self.config, text, self.manifest(row))
        return self._writer_after_change(application_id, row, review.get("cover_letter"))

    def _check_written_package(self, folder: Path) -> None:
        from .gate import gated_extension
        if gated_extension(self.config):
            from .quality import build
            build(folder, self.config)

    def _writer_after_change(self, application_id: str, row: dict[str, object], name: object = None) -> dict[str, object]:
        from . import agentwriter
        folder = Path(str(row["package_dir"]))
        manifest = self.manifest(row)
        if name and str(name) != str(manifest.get("cover_letter") or ""):
            manifest["cover_letter"] = str(name)     # the letter got a new name: the earlier file stayed locked
            self._write_manifest(row, manifest)
        self._check_written_package(folder)
        self._top_up_extension(application_id)
        self._check_written_package(folder)   # again with the new PDFs: the record is never older than they are
        left = agentwriter.open_items(folder)
        state = dict(self.letter_states.get(application_id) or {})
        self.letter_states[application_id] = {**state, "source": "agent", "state": "hold" if left else "ready",
                                              "text": (f"{len(left)} marked item(s) still open; uploads wait" if left
                                                       else "Letter ready: all marked sentences decided")}
        return {"open": len(left), "writer": self.writer_section(application_id)}

    def writer_again(self, application_id: str, note: str = "", ad: str = "") -> dict[str, object]:
        """"Write again" with a free note for Claude, or after pasting the ad's text: a new session for this job."""
        from . import agentwriter
        row, folder = self._writer_row(application_id)
        if ad.strip():
            agentwriter.save_pasted_ad(folder, ad)
        self.writer_notes[application_id] = note.strip()[:1500]
        return self.write_again(application_id)

    # -- Daily run (Track B, HQ 2026-12-12; jobfilter/daily.py drives these) ----------------------------------------

    def daily_status(self, ids: list[str]) -> dict[str, object]:
        """Everything the daily run needs about some packages, without the heavy window state."""
        from .autofill import letter_review
        rows = {str(row["application_id"]): row for row in _queue_rows(self.config.application_output_dir)}
        packages = {}
        for application_id in ids or list(rows):
            row = rows.get(application_id)
            if row is None:
                continue
            manifest = self.manifest(row)
            folder = Path(str(row["package_dir"]))
            way, address = self.route_of(row, manifest)
            letter = str(manifest.get("cover_letter") or "")
            packages[application_id] = {
                "title": row["title"], "employer": row["employer"], "status": row["submission_status"],
                "route": way, "address": address, "url": row["application_url"], "folder": str(folder),
                "letter": str(folder / letter) if letter and (folder / letter).is_file() else "",
                "letter_state": self.letter_states.get(application_id, {}), "form_state": self.form_states.get(application_id, {}),
                "review": letter_review(folder), "send": self.send_results.get(application_id, {}),
                "confirmed": bool(manifest.get("confirmed_at")),
                "asked": str(manifest.get("daily_asked") or ""), "answer": manifest.get("daily_answer") or {},
                "chance": (manifest.get("chance") or {}).get("score") if isinstance(manifest.get("chance"), dict) else None,
                "fit_override": bool(manifest.get("fit_override")), "knockout": str(manifest.get("knockout") or ""),
                "confirmation": str(manifest.get("send_confirmation") or ""), "manual": bool(row.get("manual")),
            }
        task = self.task.snapshot()
        return {"extension": self.extension_health(self.config).get("connected", False), "current": self.current,
                "task": {**{key: task.get(key) for key in ("running", "name", "failed")},
                         "search": next((line for line in reversed(task.get("log") or []) if "detail pages considered=" in str(line)), "")},
                "packages": packages}

    def daily_write(self, application_id: str) -> dict[str, object]:
        """The daily run is her "Ich bewerbe mich" for the jobs it takes (Farzad's decision, 2026-12-12): confirm and
        write the letter and the CV changes with writer B, without opening the form."""
        row = self._open_row(application_id)
        if application_id in self.letter_cancellations:
            return {"writing": True}
        manifest = self.manifest(row)
        if not manifest.get("confirmed_at"):
            manifest["confirmed_at"] = datetime_now()
            _freeze_chance(manifest)
            self._write_manifest(row, manifest)
        self.confirmed.add(application_id)
        if row["submission_status"] != "needs_hook":
            if self.needs_claude_letter(row):
                # A letter of the old writer is there (fix of 2026-12-17): Claude writes a new one; the old one stays
                # until then.
                self._start_letter(application_id, row, self._via(row, manifest), rewrite=str(row["submission_status"]))
                return {"writing": True}
            return {"writing": False, "letter": True}
        self._start_letter(application_id, row, self._via(row, manifest))
        return {"writing": True}

    def daily_open(self, application_id: str) -> dict[str, object]:
        """Open the form so the extension fills it (no tokens), or build the e-mail draft without showing it."""
        row = self._open_row(application_id)
        from .gate import gated_extension
        if gated_extension(self.config):
            self.make_ready(application_id)
        way, address = self.route_of(row)
        if row["submission_status"] == "needs_hook":
            try:
                self.make_ready(application_id)   # into the extension's data before the letter (fill first)
            except ValueError:
                pass
        if way == "email" and address:
            if row["submission_status"] == "needs_hook":
                return {"route": "email", "draft": "", "reason": "the letter is not written yet"}
            draft = self.open_draft(self.config, row, address, show=False)
            return {"route": "email", "draft": str(draft or ""), "reason": "" if draft else self.last_draft_reason}
        self.form_states.pop(application_id, None)
        self._mark_opened(application_id)
        self.current = application_id
        # Through the app's /go/ page (Farzad, 2026-12-18): the extension binds the tab to this job, opens it in a window
        # of its own and uploads the files there.
        base = str(getattr(self, "base_url", "") or "")
        self.opener([f"{base.rstrip('/')}/go/{application_id}" if base else str(row["application_url"])])
        return {"route": "form", "url": row["application_url"]}

    def daily_send(self, ids: list[str]) -> dict[str, object]:
        """Her yes for these forms: the extension presses Send on each, if the form is still ready, then reads the
        page's confirmation. Nothing is ticked, solved, typed or created; a form that needs any of that is refused."""
        queued, refused = [], {}
        rows = {str(row["application_id"]): row for row in _queue_rows(self.config.application_output_dir)}
        for application_id in ids:
            row = rows.get(application_id)
            state = self.form_states.get(application_id, {})
            if not getattr(self.config, "auto_send", False):
                refused[application_id] = "approved, send it yourself (auto_send is off)"   # HQ 15 Dec, item 2
            elif row is None or row["submission_status"] != "opened":
                refused[application_id] = "the form is not open in the browser"
            elif state.get("state") != "ready" or int(state.get("consent") or 0):
                refused[application_id] = "the form is not ready (" + (state.get("reason") or "no fill result") + ")"
            else:
                from .gate import gated_extension, submission_allowed
                if gated_extension(self.config):
                    allowed, why = submission_allowed(Path(str(row["package_dir"])), self.config, "send")
                    if not allowed:
                        refused[application_id] = why
                        continue
                from .gate import claim_send
                claimed, why = claim_send(Path(str(row["package_dir"])), "extension")
                if not claimed:
                    refused[application_id] = why
                    continue
                self.send_results.pop(application_id, None)
                self.send_requests[application_id] = {"id": application_id, "requestId": secrets.token_hex(6),
                                                      "at": datetime_now()}
                queued.append(application_id)
        return {"queued": queued, "refused": refused}

    def daily_one(self, application_id: str, signed_in: bool = False) -> dict[str, object]:
        """"Write and fill now" for a job of "Next": the daily run's one command as its own process (letter, then
        the form by Claude in Chrome); the Today card shows the result when it is done. ``signed_in``: she has signed
        in on the job's page (an account or login site), so the form session runs for it this once."""
        if not any(str(row["application_id"]) == application_id for row in _queue_rows(self.config.application_output_dir)):
            raise ValueError("Application ID not found.")
        environment = dict(os.environ, **({"JOBFILTER_SIGNED_IN": application_id} if signed_in else {}))
        self._child(subprocess.Popen([sys.executable, "-m", "jobfilter.daily", "one", application_id, "--config",
                                      str(self.config_path)], cwd=str(self.config_path.parent), env=environment,
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     creationflags=NO_WINDOW, **_own_group()))
        return {"started": True}

    def _child(self, process: "subprocess.Popen") -> "subprocess.Popen":
        """A daily-run process started by the app: kept awake on a Mac and listed for "Stop all"."""
        children = self.__dict__.setdefault("children", [])
        children[:] = [item for item in children if item.poll() is None]
        children.append(process)
        keep_awake(process.pid)
        return process

    def stop_all(self) -> dict[str, object]:
        """The stop switch (Farzad, 2026-12-19): ends the running step (search, prepare, letters) and every daily
        run, letter and form session the app started, with all their child processes. Finished packages stay."""
        stopped = []
        if self.task.running:
            name = self.task.name or "step"
            self.task.stop(10.0)
            stopped.append(name)
        for process in list(self.__dict__.get("children", [])):
            if end_group(process):
                stopped.append(f"run {process.pid}")
        self.__dict__["children"] = []
        for cancellation in tuple(self.letter_cancellations.values()):
            cancellation.set()
        return {"stopped": stopped}

    def daily_anyway(self, application_id: str) -> dict[str, object]:
        """"Apply anyway" for a job the check left out: it goes to "Next, when you are here" (no tokens yet)."""
        rows = {str(row["application_id"]): row for row in _queue_rows(self.config.application_output_dir)}
        row = rows.get(application_id)
        if row is None:
            raise ValueError("Application ID not found.")
        manifest = self.manifest(row)
        manifest["fit_override"] = datetime_now()
        self._write_manifest(row, manifest)
        return {"next": True}

    def daily_asked(self, ids: list[str]) -> dict[str, object]:
        """These jobs were put in her phone question: they are never put in it again (one question per job, ever)."""
        marked = []
        for row in _queue_rows(self.config.application_output_dir):
            if row["application_id"] in ids:
                manifest = self.manifest(row)
                if not manifest.get("daily_asked"):
                    manifest["daily_asked"] = datetime_now()
                    self._write_manifest(row, manifest)
                    marked.append(row["application_id"])
        return {"asked": marked}

    def daily_answer(self, application_id: str, answer: str, by: str = "phone") -> dict[str, object]:
        """Her answer for one job, stored with the package so no run asks again (Farzad's rule, 2026-12-12).
        yes: filled again, sent once, counted only with the page's confirmation. no: skipped for good ("Nicht
        beworben" in the tracker). later (or no answer): it stays with her, at the Mac, and is never asked again."""
        if answer not in {"yes", "no", "later"}:
            raise ValueError("answer must be yes, no or later")
        rows = {str(row["application_id"]): row for row in _queue_rows(self.config.application_output_dir)}
        row = rows.get(application_id)
        if row is None:
            raise ValueError("Application ID not found.")
        manifest = self.manifest(row)
        earlier = manifest.get("daily_answer") or {}
        if earlier.get("answer") in {"yes", "no"} or (earlier.get("answer") == "later" and by != "window"):
            return {"answered": earlier, "again": False}
        manifest["daily_answer"] = {"answer": answer, "at": datetime_now(), "by": by}
        manifest.setdefault("daily_asked", datetime_now())
        self._write_manifest(row, manifest)
        if answer == "no":
            if row["submission_status"] not in {"skipped", "expired", "submitted"}:
                set_application_status(self.config.application_output_dir, application_id, "skipped")
                self.record_outcome(application_id, "skipped")
            self.sync_tracker(self.config)
        elif answer == "yes" and not getattr(self.config, "auto_send", False):
            # HQ 15 Dec, item 2: sending is off; the job is approved and she sends it herself.
            manifest["daily_answer"]["result"] = "approved, send it yourself"
            self._write_manifest(row, manifest)
        elif answer == "yes" and by == "window" and str(getattr(self.config, "form_filler", "claude")) == "claude":
            # Claude in Chrome sends it: the same command as the phone answer, as its own process.
            self._child(subprocess.Popen([sys.executable, "-m", "jobfilter.daily", "send", application_id, "--config",
                                          str(self.config_path)], cwd=str(self.config_path.parent),
                                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                         creationflags=NO_WINDOW, **_own_group()))
        elif answer == "yes" and str(getattr(self.config, "form_filler", "claude")) != "claude":
            self._start_background(self._daily_yes, application_id, name=f"jobfilter-send-{application_id}")
        return {"answered": manifest["daily_answer"], "again": False}

    def _daily_yes(self, application_id: str, fill_limit: float = 150.0, send_limit: float = 150.0) -> None:
        def note(result: str) -> None:
            row = next((item for item in _queue_rows(self.config.application_output_dir)
                        if item["application_id"] == application_id), None)
            if row is not None:
                manifest = self.manifest(row)
                answer = dict(manifest.get("daily_answer") or {})
                answer["result"] = result
                manifest["daily_answer"] = answer
                self._write_manifest(row, manifest)
        try:
            self.daily_open(application_id)
        except ValueError as error:
            note(f"failed: {error}")
            return
        end = time.monotonic() + fill_limit
        while time.monotonic() < end and (self.form_states.get(application_id) or {}).get("state") != "ready":
            if self._stopping.is_set():
                return
            time.sleep(1.0)
        queued = self.daily_send([application_id])
        if application_id not in queued["queued"]:
            note("failed: " + str(queued["refused"].get(application_id) or "not sent"))
            return
        end = time.monotonic() + send_limit
        while time.monotonic() < end and application_id not in self.send_results:
            if self._stopping.is_set():
                return
            time.sleep(1.0)
        result = self.send_results.get(application_id) or {"ok": False, "reason": "no answer from the form"}
        note("sent" if result.get("ok") and result.get("confirmation") else "failed: " + str(result.get("reason") or "no confirmation on the page"))

    def form_link(self, row: dict[str, object]) -> tuple[str, str]:
        """(link, kind) for the form session (HQ 2026-12-13): the employer's own link first (external_url), then a
        career or apply link in the ad's text, and a job board page (Arbeitsagentur: a CAPTCHA) only last."""
        manifest = self.manifest(row)
        candidates = [str(manifest.get("external_url") or "")]
        folder = Path(str(row["package_dir"]))
        try:
            ad = (folder / "stellenanzeige.txt").read_text(encoding="utf-8", errors="replace")
        except OSError:
            ad = ""
        candidates += [link.rstrip(".,;:") for link in re.findall(r"https?://[^\s<>\"')\]]+", ad)
                       if CAREER.search(link)]
        for link in candidates:
            if link and not JOB_BOARD.search(urlsplit(link).netloc):
                return link, "employer"
        site = str(manifest.get("site_search") or "")
        if re.fullmatch(r"https?://[^\s\"'<>]+", site):
            # The daily run lets Claude in Chrome look for this job on the employer's own site (HQ 13 Dec night).
            return site, "employer site"
        return str(row["application_url"] or manifest.get("url") or ""), "job board"

    def go_page(self, application_id: str) -> str:
        """The page Claude in Chrome opens for a form: it names the package for the extension, then goes on."""
        row = next((item for item in _queue_rows(self.config.application_output_dir)
                    if str(item["application_id"]) == application_id), None)
        link = self.form_link(row)[0] if row is not None else ""
        if not re.fullmatch(r"https?://[^\s\"'<>]+", link or ""):
            return "<!doctype html><title>jobfilter</title><p>No form link for this job.</p>"
        safe = html.escape(link, quote=True)
        return ("<!doctype html><meta charset=utf-8><title>jobfilter: opening the form</title>"
                "<meta name=referrer content=unsafe-url>"
                f"<meta name=jf-go content={html.escape(application_id, quote=True)}>"
                f"<p>Opening the form: <a href=\"{safe}\">{safe}</a></p>"
                f"<script>setTimeout(() => location.replace({json.dumps(link)}), 1200);</script>")

    def upload_allowed(self, application_id: str) -> dict[str, object]:
        """Check the current local package before the extension uploads any files."""
        from .gate import refresh_record, submission_allowed
        row = next((item for item in _queue_rows(self.config.application_output_dir)
                    if str(item["application_id"]) == application_id), None)
        if row is None or row["submission_status"] not in {"not_submitted", "approved", "opened"}:
            return {"allowed": False, "reason": "the package is not open for uploads"}
        refresh_record(Path(str(row["package_dir"])), self.config)
        allowed, reason = submission_allowed(Path(str(row["package_dir"])), self.config, "fill")
        return {"allowed": allowed, "reason": reason}

    def upload_report(self, body: dict[str, object]) -> dict[str, object]:
        """What the extension put into the file fields of one page (extension_mode: uploads): kept per page in the
        package (upload_report.json); the daily run merges it with Claude's result."""
        application_id = str(body.get("id") or "")
        row = next((item for item in _queue_rows(self.config.application_output_dir)
                    if str(item["application_id"]) == application_id), None)
        if row is None:
            raise ValueError("Application ID not found.")
        path = Path(str(row["package_dir"])) / "upload_report.json"
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            report = {"pages": {}}
        clean = lambda value, size=200: str(value or "")[:size]  # noqa: E731
        at = datetime_now()
        uploads = [{"field": clean(item.get("field"), 80), "files": [clean(name, 120) for name in (item.get("files") or [])][:20],
                    "field_id": clean(item.get("field_id"), 80), "kind": clean(item.get("kind"), 40),
                    "required": item.get("required") is True, "filled": item.get("filled") is True,
                    "status": clean(item.get("status"), 30), "why": clean(item.get("why")), "at": at}
                   for item in (body.get("uploads") or [])[:30] if isinstance(item, dict)]
        page = clean(body.get("page"), 300)
        pages = report.setdefault("pages", {})
        # Steps may replace their controls without changing the address. Retain the earlier fields,
        # and replace the report for the same control when it is scanned again.
        key = lambda item: (item.get("field_id"), item.get("field"))  # noqa: E731
        previous = {key(item): item for item in pages.get(page, {}).get("uploads", []) if item.get("field_id")}
        previous.update((key(item), item) for item in uploads)
        pages[page] = {
            "at": at, "inventory": body.get("inventory") is True, "uploads": list(previous.values()),
            "empty": [clean(item, 80) for item in (body.get("empty") or [])][:30],
            "notes": [clean(item, 200) for item in (body.get("notes") or [])][:10]}
        from .safeio import atomic_write_json
        atomic_write_json(path, report)
        return {"stored": True}

    def form_data(self, application_id: str) -> dict[str, object]:
        """One small JSON for the form session of Claude in Chrome (form_filler: claude): her data, the files with
        their paths, the letter text and the form link. Built from the same export the extension used."""
        row = self._open_row(application_id)
        try:
            self.make_ready(application_id)
        except ValueError as error:
            raise ValueError(f"The files for the form could not be made: {error}") from error
        try:
            data = json.loads((self.config.autofill_extension_dir / "data" / "data.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise ValueError(f"The form data could not be read: {error}") from error
        package = next((item for item in data.get("packages") or [] if item.get("id") == application_id), None)
        if package is None:
            raise ValueError("This job is not in the form data yet.")
        path = lambda item: str((item or {}).get("disk_path") or "")  # noqa: E731
        categories = package.get("attachment_categories") or {}
        attachments = [path(item) for item in categories.values()] if categories else [path(item) for item in package.get("attachments") or []]
        keep = ("salutation", "academic_title", "first_name", "last_name", "email", "phone", "street", "house_number",
                "postal_code", "city", "state", "country", "birth_date", "nationality", "german_level", "english_level",
                "other_languages", "start_date", "notice_period", "salary", "salary_max", "driving_licence", "relocation",
                "travel_willingness", "work_authorisation_text", "linkedin", "highest_education")
        profile = dict(data.get("profile") or {})
        from .profilecheck import salary_confirmed
        confirmed_salary = salary_confirmed(Path(self.config.job_documents_dir))
        if not confirmed_salary:
            profile.pop("salary", None)
            profile.pop("salary_max", None)
        held = bool(package.get("letter_hold") or package.get("letter_pending"))
        link, kind = self.form_link(row)
        from .applyroute import ad_source
        source = ad_source(self.manifest(row))
        return {"id": application_id, "title": row["title"], "employer": row["employer"],
                "url": link or str((package.get("urls") or [""])[0]), "link_kind": kind,
                "person": {**{key: profile.get(key) for key in keep if str(profile.get(key) or "").strip()},
                           "source": source, **self._form_person_extra(profile)},
                "letter_text": "" if held else str(package.get("letter_text") or ""),
                "files": {"cv": path(package.get("cv")), "letter": "" if held else path(package.get("letter")),
                          "attachments": [item for item in attachments if item],
                          # The attachment index (2026-12-13): the documents file for one general field, and what
                          # is not sent (a missing or placeholder file).
                          "documents_combined": path(package.get("attachments_combined")),
                          "left_out": list(package.get("attachments_left_out") or []),
                          "all_in_one": path(package.get("combined")) if not held else "",
                          "cv_letter_combined": path(package.get("cv_letter_combined")) if not held else "",
                          "letter_cv_combined": path(package.get("letter_cv_combined")) if not held else ""},
                "letter_held": held, "letter_reason": str(package.get("letter_reason") or ""),
                # Every form question answered (HQ 14 Dec, priority C): the free texts writer B wrote for this job
                # (checked like a letter paragraph) and answers given before to the same question, with sources.
                "answers": self._form_answers(row, confirmed_salary=confirmed_salary)}

    def _form_person_extra(self, profile: dict) -> dict[str, object]:
        """HQ Monday test, item 11: a date field gets the run date when she can start at once; every language of her
        CV data (a form with more rows gets them all); a salary she has not confirmed is marked provisional."""
        extra: dict[str, object] = dict(phone_for_forms(str(profile.get("phone") or "")))
        if re.search(r"sofort|immediately|asap", str(profile.get("start_date") or ""), re.I):
            extra["start_date_iso"] = time.strftime("%Y-%m-%d")
        try:
            import yaml as _yaml_lib
            cv = _yaml_lib.safe_load(Path(self.config.cv_data_path).read_text(encoding="utf-8")) or {}
            # Her employers by name (2026-12-18, Workday: "Haben Sie bereits für an employer gearbeitet?" stopped the form).
            extra["employers"] = sorted({str(item.get("employer") or item.get("company") or "").strip()
                                         for item in cv.get("work") or [] if isinstance(item, dict)} - {""})
            # Her stations for experience rows a CV reader leaves half empty (SmartRecruiters, 2026-12-18: "Title" of the
            # first employer row stayed empty and stopped the form).
            extra["stations"] = [{"title": str(item.get("title") or ""), "employer": str(item.get("employer") or ""),
                                  "city": str(item.get("city") or ""), "country": str(item.get("country") or ""),
                                  "start": str(item.get("start") or ""), "end": str(item.get("end") or ""),
                                  "current": bool(item.get("current"))}
                                 for item in cv.get("work") or [] if isinstance(item, dict) and item.get("employer")]
            extra["education_rows"] = [{key: str(item.get(key) or "") for key in
                                        ("degree", "school", "field", "city", "country", "start", "end", "grade")}
                                       for item in cv.get("education") or [] if isinstance(item, dict)]
            extra["languages"] = [{"language": str(item.get("language") or ""), "level": str(item.get("level") or "")}
                                  for item in cv.get("languages") or [] if isinstance(item, dict) and item.get("language")]
        except Exception:  # noqa: BLE001 - the levels of the profile only
            pass
        try:
            from .enrichment import _yaml as read_yaml
            answers = read_yaml(Path(self.config.job_documents_dir) / "profile_answers.yaml").get("answers") or []
            confirmed = any(str(item.get("topic")) == "salary" and item.get("answer") == "yes" for item in answers
                            if isinstance(item, dict))
        except Exception:  # noqa: BLE001
            confirmed = False
        if profile.get("salary") and not confirmed:
            extra["salary_provisional"] = True
        # Digits for a salary field (2026-12-18, Personio: "ab 50.000 EUR brutto pro Jahr" went into
        # "Gehaltsvorstellung"); the first number of each text, "50.000" read as 50000.
        for key in ("salary", "salary_max"):
            found = re.search(r"\d{1,3}(?:[.\s]\d{3})+|\d{4,6}", str(profile.get(key) or ""))
            if found:
                extra[f"{key}_number"] = re.sub(r"\D", "", found.group(0))
        return extra

    def _form_answers(self, row, *, confirmed_salary: bool = True) -> dict[str, object]:
        from . import formquestions
        from .agentwriter import form_answers
        try:
            free = {key: value for key, value in form_answers(Path(str(row["package_dir"]))).items()}
        except Exception:  # noqa: BLE001 - no free text: such a question waits for her
            free = {}
        try:
            before = formquestions.known(self.config_path.parent)
        except Exception:  # noqa: BLE001
            before = []
        if not confirmed_salary:
            from .formquestions import kind_of
            before = [item for item in before if kind_of(item.get("question")) != "salary"
                      and not str(item.get("source") or "").startswith("person.salary")]
        from .enrichment import confirmed_station_answers
        evidence = getattr(self.config, "evidence_path", None)
        confirmed = confirmed_station_answers(Path(self.config.job_documents_dir), Path(evidence) if evidence else None)
        return {"free_text": free, "known": before, "confirmed_experience": {
            item["id"]: {"station": item["station"], "statement": item["statement"]} for item in confirmed
        }}

    def sent_seen(self, body: dict[str, object]) -> dict[str, object]:
        """The extension saw the employer's confirmation in the tab that held the job's form (Farzad, 2026-12-18: a
        sent application is recorded and its tab closed). Only the page's confirmation text marks a job as sent."""
        application_id = str(body.get("id") or "")
        confirmation = " ".join(str(body.get("confirmation") or "").split())[:250]
        rows = {str(row["application_id"]): row for row in _queue_rows(self.config.application_output_dir)}
        row = rows.get(application_id)
        if row is None or not confirmation:
            raise ValueError("Application ID or confirmation missing.")
        if row["submission_status"] in {"submitted", "skipped", "expired"}:
            return {"recorded": False, "status": row["submission_status"]}
        # Release 11 (Codex review of release 10): a thank-you sentence alone records nothing. The extension must have
        # seen this job's form with its files, a press on a send button in that tab, and then a confirmation that was
        # not on the page before; and the form must have been filled for this job. Otherwise she sets it by hand.
        folder = Path(str(row["package_dir"]))
        if body.get("evidence") != "form+press+new confirmation" or not (folder / "form_result.json").is_file():
            return {"recorded": False, "status": row["submission_status"], "why": "no proof of a send; set it by hand"}
        for status in ("approved", "opened", "submitted"):
            try:
                set_application_status(self.config.application_output_dir, application_id, status)
            except ValueError:
                continue
        manifest = self.manifest(row)
        manifest["send_confirmation"] = confirmation
        manifest["send_confirmation_page"] = str(body.get("page") or "")[:300]
        answer = dict(manifest.get("daily_answer") or {})
        answer.update({"result": "sent", "seen": datetime_now()})
        manifest["daily_answer"] = answer
        self._write_manifest(row, manifest)
        self.send_results[application_id] = {"ok": True, "reason": "", "confirmation": confirmation, "at": datetime_now()}
        self.record_outcome(application_id, "submitted")
        self.sync_tracker(self.config)
        return {"recorded": True, "confirmation": confirmation}

    def daily_sent(self, body: dict[str, object]) -> dict[str, object]:
        """The result of a send by Claude in Chrome after her yes; only a confirmation marks the job as sent."""
        application_id = str(body.get("id") or "")
        rows = {str(row["application_id"]): row for row in _queue_rows(self.config.application_output_dir)}
        row = rows.get(application_id)
        if row is None:
            raise ValueError("Application ID not found.")
        manifest = self.manifest(row)
        if (manifest.get("daily_answer") or {}).get("answer") != "yes":
            raise ValueError("She did not say yes to this job.")
        result = {"ok": bool(body.get("ok")), "reason": str(body.get("reason") or "")[:300],
                  "confirmation": str(body.get("confirmation") or "")[:300], "at": datetime_now()}
        self.send_results[application_id] = result
        answer = dict(manifest.get("daily_answer") or {})
        if result["ok"] and result["confirmation"]:
            if row["submission_status"] in {"not_submitted", "approved"}:
                self._mark_opened(application_id)
            manifest = set_application_status(self.config.application_output_dir, application_id, "submitted")
            manifest["send_confirmation"] = result["confirmation"]
            answer["result"] = "sent"
            self.record_outcome(application_id, "submitted")
        else:
            answer["result"] = "failed: " + (result["reason"] or "no confirmation on the page")
        manifest["daily_answer"] = answer
        self._write_manifest(row, manifest)
        self.sync_tracker(self.config)
        return {"recorded": True, **result}

    def send_result(self, body: dict[str, object]) -> dict[str, object]:
        """What the extension saw after pressing Send. Only a confirmation on the page marks the job as sent."""
        application_id = str(body.get("id") or "")
        request = self.send_requests.get(application_id)
        if not request or str(body.get("requestId") or "") != request["requestId"]:
            return {"recorded": False}
        self.send_requests.pop(application_id, None)
        result = {"ok": bool(body.get("ok")), "reason": str(body.get("reason") or "")[:300],
                  "confirmation": str(body.get("confirmation") or "")[:300], "at": datetime_now()}
        self.send_results[application_id] = result
        if result["ok"] and result["confirmation"]:
            output = self.config.application_output_dir
            manifest = set_application_status(output, application_id, "submitted")
            manifest["send_confirmation"] = result["confirmation"]
            row = next(item for item in _queue_rows(output) if item["application_id"] == application_id)
            self._write_manifest(row, manifest)
            self.record_outcome(application_id, "submitted")
            self.sync_tracker(self.config)
        return {"recorded": True, **result}

    def _open_row(self, application_id: str) -> dict[str, object]:
        """The package of a letter choice: open, that is anything before it was sent, skipped or expired."""
        row = next((item for item in _queue_rows(self.config.application_output_dir)
                    if item["application_id"] == application_id), None)
        if row is None:
            raise ValueError("Application ID not found.")
        if row["legacy"] or row["submission_status"] not in {"needs_hook", "not_submitted", "approved", "opened"}:
            raise ValueError("This application is no longer open: its letter stays as it is.")
        return row

    def release_standard_letter(self, application_id: str) -> dict[str, object]:
        """"Use the standard letter anyway" (Output quality, 2026-12-10), in every state before submission and from
        the package row or the keyword window too (Held-letter fix, 2026-12-11): the held letter is exported for the
        form, an old letter error no longer shows, and the next Fill attaches it without reopening the form."""
        config = self.config
        row = self._open_row(application_id)
        folder = Path(str(row["package_dir"]))
        from .autofill import letter_review
        if _hook_source(folder) == "agent":
            raise ValueError("Claude wrote this letter: decide the marked sentences in the letter window.")
        review = letter_review(folder)
        if review.get("letter_marks"):
            raise ValueError("This letter is Claude's: check its marked sentences (True, keep or Remove).")
        if not review.get("letter_reason"):
            raise ValueError("This letter is not the standard letter.")
        if application_id in self.letter_cancellations:
            raise ValueError("The letter for this job is being written; choose when it is ready.")
        manifest = self.manifest(row)
        manifest["standard_letter_ok"] = datetime_now()
        manifest.pop("letter_error", None)
        self._write_manifest(row, manifest)
        if row["submission_status"] == "needs_hook":
            # The standard letter was chosen, but an error stopped it before it was made: make it now.
            from .applications import render_existing_letter
            profile = load_profile(config.applicant_profile_path)
            render_existing_letter(
                config.application_output_dir, config.job_documents_dir, application_id,
                applicant_status=config.applicant_status, graduation_date=config.graduation_date,
                start_date=profile.get("start_date", ""), applicant_file_stem=config.applicant_file_stem,
            )
            if self.current == application_id:
                self._mark_opened(application_id)
        self._top_up_extension(self.current or application_id)
        state = dict(self.letter_states.get(application_id) or {})
        self.letter_states[application_id] = {**state, "state": "ready", "source": "standard",
                                              "text": "Letter ready: standard (you chose the standard letter)",
                                              "ready_at": datetime_now()}
        return {"released": True}

    def check_mark(self, application_id: str, mark_id: str, action: str) -> dict[str, object]:
        """"True, keep" or "Remove" for one sentence the fact check doubts (letter_check review, fix round
        2026-12-12). keep: the person confirms it; it is stored and not asked again. remove: the sentence leaves the
        letter and the text closes over it; a doubted CV line or proof paragraph goes back to the person's wording.
        The letter and CV are uploaded when no marked sentence is left."""
        from . import lettercheck
        from .safeio import atomic_write_json
        config = self.config
        row = self._open_row(application_id)
        folder = Path(str(row["package_dir"]))
        mark = next((item for item in lettercheck.open_marks(folder) if item.get("id") == mark_id), None)
        if mark is None:
            raise ValueError("This sentence is not marked any more.")
        if action == "keep":
            if not lettercheck.keep(str(mark["sentence"]), employer=str(row.get("employer") or "")):
                raise ValueError("The confirmed sentence could not be stored (no answer bank folder).")
            lettercheck.set_status(folder, mark_id, "kept")
        elif action == "remove":
            part = str(mark.get("part") or "")
            if part in {"intro", "company_paragraph"}:
                hook_path = folder / "hook.json"
                hook = json.loads(hook_path.read_text(encoding="utf-8"))
                source = hook.get("source")
                hook[part] = lettercheck.remove_sentence(str(hook.get(part) or ""), str(mark["sentence"]))
                from .letter_editor import save_package
                lettercheck.set_status(folder, mark_id, "removed")
                save_package(config, application_id, str(hook.get("intro") or ""), str(hook.get("company_paragraph") or ""))
                saved = json.loads(hook_path.read_text(encoding="utf-8"))
                saved["source"] = source   # still Claude's letter, without the sentence
                hook_path.write_text(json.dumps(saved, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            elif part.startswith("proof:"):
                from . import atswriter
                data = json.loads((folder / atswriter.LETTER_FILE).read_text(encoding="utf-8"))
                data["proofs"] = [str(mark.get("original") or text) if " ".join(text.split()) == mark["sentence"] else text
                                  for text in data.get("proofs") or []]
                atomic_write_json(folder / atswriter.LETTER_FILE, data)
                lettercheck.set_status(folder, mark_id, "removed")
                self._render_letter(row)
            elif part.startswith("cv:"):
                from .cvbuild import package_context, rebuild_package_cv
                context = package_context(folder, config)
                record = dict(context["record"])
                record["changes"] = [change for change in record.get("changes") or []
                                     if change.get("id") != f"ats-bullet:{part[3:]}" and change.get("id") != f"ats-skills:{part[3:]}"]
                built = rebuild_package_cv(context, record)
                if not built.get("ok"):
                    raise ValueError(f"The CV could not be built without this line: {built.get('reason')}")
                lettercheck.set_status(folder, mark_id, "removed")
            else:
                raise ValueError("Unknown marked part.")
        else:
            raise ValueError("Choose keep or remove.")
        left = lettercheck.open_marks(folder)
        if not left:
            state = dict(self.letter_states.get(application_id) or {})
            self.letter_states[application_id] = {**state, "state": "ready", "text": "Letter ready: every marked "
                                                  "sentence is checked", "ready_at": datetime_now()}
        self._top_up_extension(self.current or application_id)
        return {"left": len(left), "ready": not left}

    def _render_letter(self, row: dict[str, object]) -> None:
        from .applications import render_existing_letter
        config = self.config
        profile = load_profile(config.applicant_profile_path)
        render_existing_letter(
            config.application_output_dir, config.job_documents_dir, str(row["application_id"]),
            applicant_status=config.applicant_status, graduation_date=config.graduation_date,
            start_date=profile.get("start_date", ""), applicant_file_stem=config.applicant_file_stem,
        )

    def write_again(self, application_id: str) -> dict[str, object]:
        """"Write again" after a letter error (/api/letter-retry), in every state before submission, also with the
        form open (Held-letter fix, 2026-12-11): the failed letter is set aside and the letter writer writes a new one.
        Only the letter: ATS Match does not write the CV again. A package whose form was open is "opened" again when
        the letter is ready; the next Fill or the notice "letter-ready" attaches it. Pressing it is the decision to
        apply, like "Ich bewerbe mich". (A held standard letter is written again in the letter window: one draft, then
        Save.)"""
        row = self._open_row(application_id)
        if application_id in self.letter_cancellations:
            raise ValueError("The letter for this job is being written already.")
        previous = str(row["submission_status"])
        folder = Path(str(row["package_dir"]))
        manifest = self.manifest(row)
        if not manifest.get("confirmed_at"):
            manifest["confirmed_at"] = datetime_now()
            _freeze_chance(manifest)
        if str(getattr(self.config, "writer", "classic")) == "agent":
            # Writer B: nothing is removed first. The earlier letter and its PDFs stay in force until the new letter
            # is built; a failed run leaves them as they are (HQ's real run, 2026-12-12).
            manifest.pop("letter_error", None)
            self._write_manifest(row, manifest)
            self.confirmed.add(application_id)
            self._start_letter(application_id, row, self._via(row, manifest), rewrite=previous)
            return {"writing": True}
        for name in [str(manifest.get("cover_letter") or ""), "hook.json",
                     *(path.name for path in folder.glob("Anschreiben_*.pdf"))]:
            if name and (folder / name).is_file():
                try:
                    (folder / name).unlink()
                except OSError:
                    pass
        manifest["cover_letter"] = ""
        manifest.pop("standard_letter_ok", None)
        manifest.pop("letter_error", None)
        # An internal rebuild of a prepared package, as after the keywords (confirm_keywords): the form data hold the
        # letter's slot until the new letter is rendered.
        manifest["submission_status"] = "needs_hook"
        manifest["status_updated_at"] = datetime_now()
        if not self._write_manifest(row, manifest):
            raise OSError("The package could not be saved. Try again.")
        self.confirmed.add(application_id)
        via = self._via(row, manifest)
        self._start_letter(application_id, {**row, "submission_status": "needs_hook"}, via, rewrite=previous)
        return {"writing": True}

    def paste_ad(self, application_id: str, text: str) -> dict[str, object]:
        """"Paste the ad text" (fix round, 2026-12-12) for an ad the app could not read (a stub, or only page code):
        the text is stored with the package; the keywords, the chance and the CV are made again from it at once, and
        the letter is written from it. A package already confirmed gets its CV lines and letter written again."""
        from . import adtext, atsreport
        row = self._open_row(application_id)
        folder = Path(str(row["package_dir"]))
        result = adtext.paste(folder, text, self.config)
        cv = ""
        if (folder / "cv_tailoring.json").is_file():
            try:
                atsreport.rebuild_cv(folder, self.config)
                cv = "rebuilt"
            except Exception as error:  # noqa: BLE001 - the pasted text is stored; the CV stays as it was
                cv = f"not rebuilt: {error}"
        else:
            atsreport.reanalyse(folder, self.config)
        manifest = self.manifest(row)
        confirmed = bool(manifest.get("confirmed_at")) or application_id in self.confirmed
        writing = False
        if confirmed and application_id not in self.letter_cancellations:
            if getattr(self.config, "ats_match", False):
                self._ats_write(row, letter=False)
            self.write_again(application_id)
            writing = True
        else:
            self._enqueue_io("export after paste", lambda: self._top_up_extension(application_id))
        from . import queueorder
        return {"pasted": True, "words": result["words"], "cv": cv, "writing": writing,
                "chance": queueorder.brief(self.manifest(row))}

    @staticmethod
    def _discard_letter(folder: Path, outcome: str = "later") -> None:
        try:
            manifest = json.loads((folder / "application.json").read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            manifest = {}
        names = [str(manifest.get("cover_letter") or ""), "hook.json"]
        names.extend(path.name for path in folder.glob("Anschreiben_*.pdf"))
        for name in names:
            path = folder / name
            if name and path.is_file():
                try: path.unlink()
                except OSError: pass
        manifest_path = folder / "application.json"
        if manifest:
            manifest["cover_letter"] = ""
            manifest["submission_status"] = "skipped" if outcome == "skipped" else "needs_hook"
            manifest["status_updated_at"] = datetime_now()
            try:
                from .safeio import atomic_write_json
                atomic_write_json(manifest_path, manifest)
            except OSError: pass

    def _top_up_extension(self, current_id: str, *, make_pdf: bool = True) -> dict[str, object]:
        """Publish the first six packages of the queue plus the current one, without blocking the opened form."""
        try:
            return self._export(current_id, make_pdf=make_pdf)
        except Exception:
            # The already opened form remains usable. The next explicit Prepare reports export errors.
            return {}

    def kept_for_forms(self, current_id: str = "") -> list[str]:
        """The jobs made ready for a form in the last FORM_KEEP_SECONDS, newest first, at most FORM_KEEP_MAX."""
        now = time.monotonic()
        for key in [key for key, at in self.form_ready.items() if now - at > FORM_KEEP_SECONDS]:
            self.form_ready.pop(key, None)
        ids = sorted(self.form_ready, key=lambda key: -self.form_ready[key])
        return [key for key in ids if key != current_id][:FORM_KEEP_MAX]

    def _export(self, current_id: str, *, make_pdf: bool = True) -> dict[str, object]:
        """The extension's data: the first six packages of the queue's order and ``current_id`` on top; errors raise."""
        config = self.config
        from .autofill import export_autofill
        with self._export_lock:
            return export_autofill(
                config.application_output_dir, config.applicant_profile_path, config.autofill_extension_dir,
                current_id=current_id, keep_ids=self.kept_for_forms(current_id), make_pdf=make_pdf,
                attachment_order=config.application_attachment_allowlist,
                attachment_names=config.application_attachment_allowlist,
                residence_attachment_names=config.application_residence_attachment_names,
                attachments_dir=config.job_documents_dir / "Attachements",
                applicant_file_stem=config.applicant_file_stem,
                workbook_path=config.application_workbook,
                database_path=config.database_path,
                answer_bank_path=config.answer_bank_path,
                salary_docs=config.job_documents_dir,
                backfill_descriptions=False,
                cv_data_path=config.cv_data_path if config.extended_form_filling else None,
                form_agent=bool(getattr(config, "form_agent", False)),
                gate_config=config,
                extension_mode=str(getattr(config, "extension_mode", "full") or "full"),
                attachment_index=config.attachment_index_path if getattr(config, "attachment_index", False) else None,
                cv_pending_ids=set(self.cv_pending),
                ats_match=bool(_ats_on(config)),
                converter=self.converter,
            )

    @staticmethod
    def blocked_reason(row: dict[str, object], manifest: dict[str, object]) -> str:
        """Why a package cannot be made ready on a click, in words the person can act on ("" = it can)."""
        if row.get("legacy"):
            return "Package from an older version: run Prepare to rebuild it."
        if not str(row.get("application_url") or ""):
            return "No link to the application form in this package."
        cv = str(manifest.get("selected_cv") or "")
        family = str(manifest.get("primary_cv_family") or "").strip()
        if not cv:
            return (f"No CV for the family {family}: add one in Job App Docs, then run Prepare." if family
                    else "No CV was chosen for this job: add a CV in Job App Docs, then run Prepare.")
        if not (Path(str(row["package_dir"])) / cv).is_file():
            return f"The CV file {cv} is missing in the package folder: run Prepare to rebuild the package."
        return ""

    # -- Claude's letter before the form (fix of 2026-12-17): the form opens only with a quality record, and only
    #    Claude's letter (writer: agent) gets one; so a job without it is written first, never just refused.

    def needs_claude_letter(self, row: dict[str, object]) -> bool:
        from .gate import gated_extension
        if str(getattr(self.config, "writer", "classic")) != "agent" or not gated_extension(self.config):
            return False
        folder = Path(str(row["package_dir"]))
        if _hook_source(folder) != "agent":
            return True
        # The app was closed while Claude's letter was being built (2026-12-17): no finished run and no record. Written
        # again, instead of blocked for good with "no quality record".
        from .agentwriter import current_letter
        return not (folder / "quality.json").is_file() and not current_letter(folder)

    def letter_first(self, row: dict[str, object]) -> str:
        """Start Claude's letter and CV for this job, or say why they are not there yet."""
        application_id = str(row["application_id"])
        state = dict(self.letter_states.get(application_id) or {})
        if application_id in self.letter_cancellations:
            return f"{row['title']}: Claude is still writing the letter and the CV."
        if state.get("state") in {"error", "limit", "knockout", "needs_ad", "kept"}:
            return (f"{row['title']}: Claude could not write this letter ({state.get('text') or 'no reason given'}). "
                    "Press Write again on this job, or Skip it.")
        self.daily_write(application_id)
        return (f"{row['title']}: Claude is now writing the letter and the CV for this job (one to three minutes). "
                "When the notice \u201cletter ready\u201d appears, read them and open the form.")

    def write_letters_agent(self) -> dict[str, object]:
        """"Write letters now" with writer: agent: every open job without Claude's letter, one after the other."""
        rows = [row for row in _queue_rows(self.config.application_output_dir)
                if not row["legacy"] and row["submission_status"] in {"needs_hook", "not_submitted", "approved"}
                and self.needs_claude_letter(row) and str(row["application_id"]) not in self.letter_cancellations]
        if not rows:
            raise ValueError("Every open job has Claude's letter already, or it is being written.")
        if self._writing_all:
            raise ValueError("Claude is already writing the letters, one job after the other.")
        self._writing_all = True

        def work() -> None:
            try:
                for row in rows:
                    application_id = str(row["application_id"])
                    try:
                        self.daily_write(application_id)
                    except ValueError:
                        continue   # skipped or sent meanwhile
                    while application_id in self.letter_cancellations and not self._stopping.is_set():
                        time.sleep(0.5)
                    if self._stopping.is_set() or (self.letter_states.get(application_id) or {}).get("state") == "limit":
                        break
            finally:
                self._writing_all = False
        self._start_background(work, name="jobfilter-letters-agent")
        return {"started": "letters", "count": len(rows)}

    def _pdf_outdated(self, folder: Path) -> bool:
        """A CV or letter changed after its PDF was made: the form data hold the old PDF."""
        return any(max((path.stat().st_mtime for path in folder.glob(f"{kind}*.docx")), default=0.0)
                   > max((path.stat().st_mtime for path in folder.glob(f"{kind}*.pdf")), default=0.0)
                   for kind in ("Lebenslauf", "Anschreiben"))

    def make_ready(self, application_id: str, *, wait: float = 15.0) -> dict[str, object]:
        """Make one open package ready for its form: build its CV PDF if it is missing and export it to the extension
        in addition to the window, then wait until its files are there. Nothing happens for a package already there."""
        config = self.config
        row = next((item for item in _queue_rows(config.application_output_dir)
                    if item["application_id"] == application_id), None)
        if row is None or row["submission_status"] not in {"needs_hook", "not_submitted", "approved", "opened"}:
            raise ValueError("This application is no longer open.")
        from .gate import gated_extension, refresh_record, submission_allowed
        package = Path(str(row["package_dir"]))
        if gated_extension(config):
            if self.needs_claude_letter(row):
                raise ValueError("Claude has not written the letter and the CV for this job yet.")
            refresh_record(package, config)
            allowed, reason = submission_allowed(package, config, "fill")
            if not allowed:
                if reason.startswith("critical failure"):
                    reason += ". Open Letter to read what the check found, then press Write again with a note."
                self.prepare_errors[application_id] = reason
                raise ValueError(reason)
        if application_id in self.exported(config) and not self.attachments_changed(config) \
                and not self._pdf_outdated(package):
            self.form_ready[application_id] = time.monotonic()
            self.prepare_errors.pop(application_id, None)
            return {"id": application_id, "prepared": False}
        reason = self.blocked_reason(row, self.manifest(row))
        if reason:
            raise ValueError(reason)
        self.preparing.add(application_id)
        self.form_ready[application_id] = time.monotonic()
        try:
            try:
                result = self._export(application_id, make_pdf=True)
            except Exception as error:
                raise ValueError(f"The CV PDF or the form data could not be made: {str(error)[:300]}") from error
            end = time.monotonic() + max(0.0, wait)
            while application_id not in self.exported(config):
                if time.monotonic() >= end:
                    missing = self._missing_files(config, application_id)
                    raise ValueError("The package was not added to the form data"
                                     + (f" ({missing})" if missing else "") + ". Try again; if it stays, run Prepare.")
                time.sleep(0.2)
        except ValueError as error:
            self.prepare_errors[application_id] = str(error)
            raise
        finally:
            self.preparing.discard(application_id)
        if gated_extension(config):
            refresh_record(package, config)   # the PDFs just made are newer than the record
        self.prepare_errors.pop(application_id, None)
        return {"id": application_id, "prepared": True, "packages": list(result.get("packages") or [])}

    @staticmethod
    def _missing_files(config: Config, application_id: str) -> str:
        try:
            data = json.loads((config.autofill_extension_dir / "data" / "data.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return "the form data file is missing"
        item = next((entry for entry in data.get("packages") or [] if entry.get("id") == application_id), None)
        if item is None:
            return "it is not in the form data"
        gone = [kind.upper() if kind == "cv" else kind for kind in ("cv", "letter") if kind in item
                and not (config.autofill_extension_dir / str(item[kind].get("path") or "")).is_file()]
        return ("missing: " + ", ".join(gone) + " PDF") if gone else ""

    def window_ids(self, config: Config, rows: list[dict[str, object]] | None = None) -> tuple[str, ...]:
        """The first six open packages of the queue's order that can be exported: the export window."""
        rows = _queue_rows(config.application_output_dir) if rows is None else rows
        found = []
        for row in rows:
            if row["legacy"] or row["submission_status"] not in {"needs_hook", "not_submitted", "approved", "opened"}:
                continue
            if not (Path(str(row["package_dir"])) / str(row.get("selected_cv") or "")).is_file() or not row.get("selected_cv"):
                continue
            found.append(str(row["application_id"]))
        return tuple(found[:6])

    def _refresh_window(self, config: Config, rows: list[dict[str, object]], exported: set[str]) -> bool:
        """The queue's order changed (Prepare, a status, queue_order): export the first six again, in the background,
        once per new window. Nothing is written while the window is already in the extension."""
        wanted = self.window_ids(config, rows)
        if not wanted or set(wanted) <= exported or wanted == self._window_tried or self.task.running:
            return False
        self._window_tried = wanted
        return self._start_background(self._top_up_extension, self.current, name="jobfilter-export-window") is not None

    def open_route(self, config: Config, row: dict[str, object]) -> str:
        """Open the form, or the e-mail draft when the job is applied for by e-mail: one route, never both."""
        way, address = self.route_of(row)
        if way == "email" and address:
            if str(row.get("submission_status")) == "needs_hook":
                self.notice("E-mail application waiting", f"{row['title']}: the draft follows when the letter is ready.")
                return "email"
            self.open_draft(config, row, address)
            return "email"
        self.opener([str(row["application_url"])])  # the extension fills it, or asks for the CAPTCHA once
        return "form"

    def draft_blocker(self, config: Config, row: dict[str, object], manifest: dict[str, object] | None = None) -> str:
        """Why the e-mail draft is not offered yet, in plain words, or "" (Forms fix, HQ 2026-12-12: a draft always
        carries the CV, the letter and the attachments, so it waits for the letter)."""
        from .autofill import letter_review
        manifest = manifest if manifest is not None else self.manifest(row)
        folder = Path(str(row["package_dir"]))
        if str(manifest.get("submission_status") or row.get("submission_status") or "") == "needs_hook":
            return "the letter is not written yet; the draft follows when it is ready"
        if getattr(config, "ats_match", False) and not manifest.get("confirmed_at"):
            return "your keywords are not confirmed yet; the draft follows with the final CV and letter"
        if letter_review(folder).get("letter_hold"):
            return "the letter is held; choose Write again or Use the standard letter anyway first"
        stem = (str(getattr(config, "applicant_file_stem", "") or "").strip() or "_".join(
            str(load_profile(config.applicant_profile_path).get(key) or "") for key in ("first_name", "last_name"))
        ).replace(" ", "_")
        letter = folder / f"Anschreiben_{stem}.pdf"
        source = folder / str(manifest.get("cover_letter") or "")
        if not letter.is_file() or not (folder / f"Lebenslauf_{stem}.pdf").is_file():
            return 'the PDFs are not made yet; click "Update PDFs and form data" first'
        if source.is_file() and source.stat().st_mtime > letter.stat().st_mtime + 1:
            return 'the letter PDF is older than the letter; click "Update PDFs and form data" first'
        return ""

    @staticmethod
    def _restricted_for_mail(row: dict, uploads) -> list[Path]:
        """The restricted Aufenthaltstitel_Ausweis file goes into an e-mail draft only when the ad asks for it
        (Farzad, 2026-12-13); never otherwise."""
        from .attachtypes import ad_asks_for_id
        if uploads is None or not uploads.restricted:
            return []
        try:
            ad = (Path(str(row["package_dir"])) / "stellenanzeige.txt").read_text(encoding="utf-8")
        except OSError:
            return []
        return [path for kind, path in uploads.restricted if kind == "residence"] if ad_asks_for_id(ad) else []

    def open_draft(self, config: Config, row: dict[str, object], address: str, *, show: bool = True) -> Path | None:
        from .autofill import indexed_uploads
        manifest = self.manifest(row)
        blocker = self.draft_blocker(config, row, manifest)
        from .gate import gated_extension, provisional_salary, refresh_record, submission_allowed
        if not blocker and gated_extension(config):
            package = Path(str(row["package_dir"]))
            refresh_record(package, config)
            allowed, reason = submission_allowed(package, config, "fill")
            blocker = provisional_salary(package, config) if allowed else reason
        if blocker:
            self.notice("E-mail draft not offered yet", f"{row['title']}: {blocker}.", "needs")
            self.last_draft_reason = blocker
            return None
        self.last_draft_reason = ""
        uploads = indexed_uploads(config, str(manifest.get("applicant_status") or ""))
        # The letter as the e-mail's text when the ad asks for that (HQ 13 Dec late, 1c); else it is attached.
        from .maildraft import letter_in_body
        folder = Path(str(row["package_dir"]))
        letter_body = ""
        try:
            ad_text = (folder / "stellenanzeige.txt").read_text(encoding="utf-8", errors="replace")
        except OSError:
            ad_text = ""
        from .agentwriter import current_letter
        letter = current_letter(folder)
        if letter_in_body(ad_text):
            profile = load_profile(config.applicant_profile_path)
            name = " ".join(str(profile.get(key) or "") for key in ("first_name", "last_name")).strip()
            parts = [str(letter.get("greeting") or "Sehr geehrte Damen und Herren,"),
                     *[str(item) for item in letter.get("paragraphs") or []], str(letter.get("closing") or ""),
                     str(letter.get("signoff") or "Mit freundlichen Grüßen") + "\n" + name]
            letter_body = "\n\n".join(part for part in parts if part.strip()) if letter.get("paragraphs") else ""
        draft, left_out = build_draft(
            Path(str(row["package_dir"])), manifest, load_profile(config.applicant_profile_path), address,
            attachments_dir=config.job_documents_dir / "Attachements", order=config.application_attachment_allowlist,
            attachment_names=config.application_attachment_allowlist,
            # Attachment index: the combined attachments file, or one file per category when it is too big.
            attachment_files=None if uploads is None else [*([uploads.combined] if uploads.combined else []),
                                                           *self._restricted_for_mail(row, uploads)],
            fallback_files=() if uploads is None else list(uploads.categories.values()),
            file_stem=str(getattr(config, "applicant_file_stem", "") or ""),
            letter_body=letter_body, greeting=str(letter.get("greeting") or ""), ad_text=ad_text,
        )
        if not show:   # the daily run builds the draft only; the person opens it from the list
            return draft
        self.mail_opener(draft)
        from .maildraft import attached_names
        extra = f" Attached: {', '.join(attached_names(draft))}."
        extra += f" Left out for size: {', '.join(left_out)}." if left_out else ""
        if sys.platform == "darwin":
            # Apple Mail opens a saved e-mail as a received message: "Send Again" turns it into an editable new one.
            self.notice("E-mail draft ready", f"{row['title']}: in Apple Mail choose Message > Send Again (Shift+Cmd+D), "
                                              f"check it and press Send (Outlook for Mac opens it ready to send); then "
                                              f"click Submitted.{extra}")
        else:
            self.notice("E-mail draft ready in Outlook", f"{row['title']}: check the draft and press Send, then click Submitted.{extra}")
        return draft

    def contact(self, application_id: str, email: str = "", link: str = "") -> dict[str, object]:
        """The extension found how to apply after the CAPTCHA: remember it, so the CAPTCHA is never needed again."""
        config = self.config
        row = next(item for item in _queue_rows(config.application_output_dir) if item["application_id"] == application_id)
        path = Path(str(row["package_dir"])) / "application.json"
        manifest = json.loads(path.read_text(encoding="utf-8-sig"))
        address = clean_address(email)
        target = link if urlsplit(link).scheme in {"http", "https"} and not urlsplit(link).netloc.endswith("arbeitsagentur.de") else ""
        # One route per job (Letters, 2026-12-11): with the employer's own form found, the form is the route; the
        # address is kept only when there is no form to go on to, and no e-mail draft opens beside a form.
        if target:
            address = ""
        if address:
            manifest["apply_email"] = address
        if target and not manifest.get("external_url"):
            manifest["external_url"] = target
        if not (address or target):
            raise ValueError("Neither an e-mail address nor a link to the employer was found.")
        from .safeio import atomic_write_json
        atomic_write_json(path, manifest)
        opened = self.open_draft(config, row, address) if address else None
        draft = str(opened) if opened else ""
        if target and not address:
            self.notice("Employer form found", f"{row['title']}: the employer's own form opens now and is filled there.")
        return {"saved": True, "email": address, "link": target, "draft": draft,
                **({"draft_reason": self.last_draft_reason} if address and not draft else {})}

    def state(self, with_task: bool = True) -> dict[str, object]:
        config = self.config
        output = config.application_output_dir
        rows = _queue_rows(output) if output.is_dir() else []
        exported = self.exported(config)
        packages = []
        for row in rows:
            status = str(row["submission_status"])
            if row["legacy"] or status in {"expired", "skipped"}:
                continue
            folder = Path(str(row["package_dir"]))
            manifest = json.loads((folder / "application.json").read_text(encoding="utf-8"))
            packages.append({
                "id": row["application_id"], "title": row["title"], "employer": row["employer"],
                "location": manifest.get("location", ""), "status": status, "score": row["score"],
                "sheet": row["source_sheet"], "posted": row["posted"], "url": row["application_url"],
                "source_url": row["url"], "external_url": row["external_url"],
                "cv": row["selected_cv"], "family": manifest.get("primary_cv_family", ""),
                "language": manifest.get("language_flags", ""),
                "manual": bool(row.get("manual")),
                "confirmed": bool(manifest.get("confirmed_at")) or row["application_id"] in self.confirmed,
                "confirmed_at": str(manifest.get("confirmed_at") or ""),
                "letter_error": manifest.get("letter_error", ""),
                # Held-letter fix (2026-12-11): "Write again" runs for this package (the row says so).
                "letter_writing": str(self.letter_states.get(row["application_id"], {}).get("state") or "") == "writing",
                "has_hook": (folder / "hook.json").exists(),
                "cv_version": str(manifest.get("cv_version") or ""), "cv_changes": int(manifest.get("cv_changes") or 0),
                "cv_tailored": (folder / "cv_tailoring.json").is_file(),
                "cv_approved": str(manifest.get("cv_approved_at") or ""),
                "ats": _ats_brief(folder) if _ats_on(config) else None,
                # Shown to the person only (queue list, "now" section, package window), never to an employer.
                "chance": row.get("chance"),
                # Filter quality (2026-12-11): a staffing agency's ad is marked in the queue.
                "staffing_agency": bool(manifest.get("staffing_agency")),
                "hook_source": _hook_source(folder),
                "form_waiting": _form_waiting(folder) if str(row["submission_status"]) in
                                {"not_submitted", "approved", "opened"} else "",
                "needs_claude": str(row["submission_status"]) in {"needs_hook", "not_submitted", "approved", "opened"}
                                and self.needs_claude_letter(row),
                **letter_review(folder),
                # Fix round (2026-12-12): an ad the app could not read shows "Paste the ad text".
                "ad_unreadable": _ad_unreadable(folder),
                "ready": row["application_id"] in exported,
                # Winnability 3: every open package can be opened; only a real blocker disables the button.
                "ready_reason": "" if row["application_id"] in exported else self.blocked_reason(row, manifest),
                "preparing": row["application_id"] in self.preparing,
                "prepare_error": self.prepare_errors.get(str(row["application_id"]), ""),
            })
        if with_task:
            self._refresh_window(config, rows, exported)
        package_urls = {
            _url_key(url): package
            for package in packages
            for url in (package.get("url"), package.get("source_url"), package.get("external_url"))
            if _url_key(url)
        }
        manual_results = []
        for item in reversed(load_manual_results(self.manual_paths()[4])):
            package = package_urls.get(_url_key(item.get("url")))
            manual_results.append({
                **item,
                "package_id": package.get("id", "") if package else "",
                "package_status": package.get("status", "") if package else "",
                "package_ready": bool(package and package.get("ready")),
                "package_eligible": bool(item.get("url")),
            })
        profile_problem, missing, start_date_passed, profile = "", [], False, {}
        try:
            profile = load_profile(config.applicant_profile_path)
            missing = [key for key in PROFILE_OPTIONAL if not profile[key]]
            start_date_passed = _past_start_date(profile.get("start_date", ""))
        except RuntimeError as error:
            profile_problem = str(error)
        ensure_bank, _, unresolved_from_log = answer_bank_functions()
        cv_texts = []
        try:
            exported = json.loads((config.autofill_extension_dir / "data" / "data.json").read_text(encoding="utf-8"))
            cv_texts = [item.get("cv_text", "") for item in exported.get("packages", []) if isinstance(item, dict)]
        except (OSError, ValueError):
            pass
        bank = ensure_bank(config.answer_bank_path, profile, cv_texts)
        employers = {str(item.get("id") or ""): str(item.get("employer") or "") for item in packages}
        answer_bank = {
            "path": str(config.answer_bank_path), "facts": bank["facts"], "tools": bank["tools"],
            "not_used": bank["not_used"], "ratings": bank["ratings"], "saved": bank["saved"],
            "learned": bank.get("learned", []), "pending": bank.get("pending", []),
            "missing": unresolved_from_log(config.application_output_dir / "form_log.jsonl", bank, profile, employers),
        }
        return {
            "packages": packages,
            "waiting": [p["id"] for p in packages if p["status"] == "needs_hook" and not p["has_hook"]],
            "profile_problem": profile_problem, "profile_missing": missing,
            "start_date_passed": start_date_passed,
            "profile_path": str(config.applicant_profile_path),
            "extension_dir": str(config.autofill_extension_dir),
            "tracker": str(config.application_archive_dir / TRACKER_NAME),
            "tracker_exists": (config.application_archive_dir / TRACKER_NAME).exists(),
            "writer": config.letter_writer, **self.claude_found(),
            "writer_mode": str(getattr(config, "writer", "classic")),
            "form_filler": str(getattr(config, "form_filler", "")),
            "ats_match": bool(_ats_on(config)),
            "queue_order": str(getattr(config, "queue_order", "lists")),
            "notices": self.notices[-5:],
            "current": self.current,
            "letter_state": self.letter_states.get(self.current, {}),
            "startup_reset": self.startup_reset, "startup_gated": self.startup_gated,
            "title_gated": self.title_gated_rows(),
            "prepare_notes": self.prepare_notes(),
            "form_state": self.form_states.get(self.current, {}),
            "send_requests": list(self.send_requests.values()),
            "manual_pending": load_pending(self.manual_paths()[2]),
            "manual_drafts": load_manual_drafts(self.manual_paths()[3]),
            "manual_results": manual_results,
            "task": self.task.snapshot() if with_task else {},
            "storage": self.storage_summary,
            "usage": __import__("jobfilter.metrics", fromlist=["usage_summary"]).usage_summary(config.output_dir / "usage.jsonl"),
            "forms_logged": _form_log_summary(config.application_output_dir / "form_log.jsonl"),
            "answer_bank": answer_bank,
            "answer_review": self.answer_review(),
            "extension": self.extension_health(config),
        }

    def extension_health(self, config: Config) -> dict[str, object]:
        try:
            expected = str(json.loads((config.autofill_extension_dir / "manifest.json").read_text(encoding="utf-8"))["version"])
        except (OSError, ValueError, KeyError):
            expected = ""
        connected = bool(self.extension_seen and time.monotonic() - self.extension_seen < 45)
        return {"connected": connected, "version": self.extension_version, "expected": expected,
                "reload": connected and bool(expected) and expected != self.extension_version}

    def claude_found(self) -> dict[str, object]:
        """Where Claude Code is (a quick file check; the sign-in is checked on request)."""
        path = find_claude() or ""
        return {
            "claude_installed": bool(path), "claude_path": path,
            "claude_login": login_command(path) if path else DEFAULT_LOGIN, "claude_install": INSTALL_COMMAND,
            "terminal": "PowerShell" if os.name == "nt" else "Terminal",
            "nightly": os.name == "nt",
        }

    def package(self, application_id: str) -> dict[str, object]:
        config = self.config
        for row in _queue_rows(config.application_output_dir):
            if row["application_id"] != application_id:
                continue
            folder = Path(str(row["package_dir"]))
            manifest = json.loads((folder / "application.json").read_text(encoding="utf-8"))
            letter = folder / str(row["cover_letter"]) if row["cover_letter"] else None
            editable = {}
            if letter and letter.is_file():
                from .letter_editor import read_letter
                try:
                    editable = read_letter(letter)
                except (OSError, ValueError):
                    editable = {}
            return {
                "id": application_id, "title": row["title"], "employer": row["employer"],
                "letter": letter_text(letter) if letter and letter.is_file() else "",
                "family": manifest.get("primary_cv_family", ""), "second": manifest.get("secondary_cv_family", ""),
                "hits": manifest.get("family_hits", ""), "cv": row["selected_cv"],
                "projects": [item.get("title", "") for item in manifest.get("cv_github_projects", [])],
                "folder": str(folder),
                **letter_review(folder), "ad_unreadable": _ad_unreadable(folder),
                "letter_path": str(letter) if letter else "", **editable,
                "writer": self.writer_section(application_id),
            }
        raise FileNotFoundError(f"Application ID not found: {application_id}")

    # -- CV Tailoring: preview, undo and approve -------------------------------------------------------

    # -- ATS Match section (setting ats_match) ---------------------------------------------------------------

    def _ats_folder(self, application_id: str) -> tuple[dict[str, object], Path]:
        if not _ats_on(self.config):
            raise ValueError("ATS Match is off (ats_match: false in config.yaml).")
        return self._cv_folder(application_id)

    def ats_section(self, application_id: str) -> dict[str, object]:
        """The job's ATS Match section: estimate, measured shares, keywords without facts, refused keywords."""
        from . import atsreport
        row, folder = self._ats_folder(application_id)
        manifest = json.loads((folder / "application.json").read_text(encoding="utf-8"))
        confirmed = bool(manifest.get("confirmed_at")) or application_id in self.confirmed
        data = atsreport.section(folder, self.config, confirmed=confirmed)
        return {**data, "id": application_id, "status": str(row["submission_status"]),
                "ad_unreadable": _ad_unreadable(folder),
                "frozen": str(row["submission_status"]) == "submitted"}

    def ats_fact(self, body: dict) -> dict[str, object]:
        """"I have this": one confirmed fact on the person's word, checked like every ledger entry."""
        from . import atsreport
        row, folder = self._ats_folder(str(body.get("id") or ""))
        result = atsreport.add_fact(folder, self.config, concept=str(body.get("concept") or ""),
                                    level=str(body.get("level") or ""), station=str(body.get("station") or ""),
                                    sentence=str(body.get("sentence") or ""))
        return {**self.ats_section(str(row["application_id"])), "saved": result["saved"]}

    def ats_rebuild(self, application_id: str) -> dict[str, object]:
        """This job's CV again with the person's current facts (no tokens); after "Ich bewerbe mich" also the CV
        lines and the letter through one request, in the background."""
        from . import atsreport
        row, folder = self._ats_folder(application_id)
        result = atsreport.rebuild_cv(folder, self.config)
        manifest = json.loads((folder / "application.json").read_text(encoding="utf-8"))
        confirmed = bool(manifest.get("confirmed_at")) or application_id in self.confirmed
        started = False
        if confirmed and str(row["submission_status"]) != "submitted":
            def again() -> None:
                letter = (folder / "hook.json").exists()
                if letter:
                    (folder / "hook.json").unlink()
                done = self._ats_write(row, letter=letter).get("done")
                if letter:
                    from .applications import render_existing_letter
                    profile = load_profile(self.config.applicant_profile_path)
                    if not (folder / "hook.json").exists():
                        # The keyword letter did not pass: the usual Claude letter writer writes it (2026-12-08).
                        try:
                            from .claude_writer import write_hook_on_demand
                            write_hook_on_demand(self.config.application_output_dir, self.bank(self.config),
                                                 application_id, writer=self.config.letter_writer,
                                                 model=self.config.letter_model or self.config.claude_model,
                                                 runner=self.answer_runner,
                                                 effort=getattr(self.config, "letter_effort", ""))
                        except Exception as error:  # noqa: BLE001 - the standard text below still gives a letter
                            print(f"usual letter after a refused keyword letter failed: {error}", flush=True)
                    if not (folder / "hook.json").exists():
                        from .claude_writer import standard_hook
                        hook = {**standard_hook(str(row["title"]), str(row["employer"])), "source": "standard"}
                        (folder / "hook.json").write_text(json.dumps(hook, ensure_ascii=False, indent=2) + "\n",
                                                          encoding="utf-8")
                    render_existing_letter(
                        self.config.application_output_dir, self.config.job_documents_dir, application_id,
                        applicant_status=self.config.applicant_status, graduation_date=self.config.graduation_date,
                        start_date=profile.get("start_date", ""), applicant_file_stem=self.config.applicant_file_stem)
                if done:
                    self._ats_measure(row)
                self._enqueue_io("export after rebuild", lambda: self._top_up_extension(application_id))
            self._start_background(again, name=f"jobfilter-ats-{application_id}")
            started = True
        return {**self.ats_section(application_id), "rebuilt": result, "writing": started}

    def _cv_folder(self, application_id: str) -> tuple[dict[str, object], Path]:
        row = next((item for item in _queue_rows(self.config.application_output_dir)
                    if item["application_id"] == application_id), None)
        if row is None:
            raise FileNotFoundError(f"Application ID not found: {application_id}")
        folder = Path(str(row["package_dir"]))
        if not (folder / "cv_tailoring.json").is_file():
            raise ValueError("This package uses the family CV as it is; nothing was adapted.")
        return row, folder

    def cv_preview(self, application_id: str) -> dict[str, object]:
        """The family CV and the adapted CV line by line, every change with its reason and state."""
        from . import evidence, tailoring
        from .cvbuild import content_lines, cv_content, package_context, validate_selection
        row, folder = self._cv_folder(application_id)
        context = package_context(folder, self.config)
        record, cv_data, profile = context["record"], context["cv_data"], context["profile"]
        changes = tailoring.changes_of(record)
        selection = validate_selection(tailoring.apply(record["base"], record["plan"], changes), cv_data)
        family_lines = content_lines(cv_content(cv_data, record["base"], profile))
        lines = content_lines(cv_content(cv_data, selection, profile))
        coverage = dict(record.get("coverage") or {})
        if evidence.ready():
            facts = evidence.configured()
            tier2 = [str(item) for item in (facts.get("bank") or {}).get("tier2_skills") or []]
            coverage["now"] = tailoring.rescore(cv_data, record, selection, profile, ad=context["ad"], title=context["title"],
                                                employer=context["employer"], ledger=facts["ledger"], tier2=tier2)
        after = coverage.get("after") or {}
        return {
            "id": application_id, "title": row["title"], "employer": row["employer"], "family": record.get("family", ""),
            "cv_version": record.get("cv_version", ""), "approved": record.get("approved", ""),
            "rephrased": record.get("rephrased", ""), "family_lines": family_lines, "lines": lines,
            "changed": [index for index, line in enumerate(lines) if line not in family_lines],
            "changes": [{key: change.as_dict()[key] for key in ("id", "kind", "reason", "terms", "before", "after", "active")}
                        for change in changes],
            "coverage": coverage, "pages": record.get("pages") or {},
            "confirm": after.get("confirm", []), "basic": after.get("basic", []), "gaps": after.get("gaps", []),
            "rejected": (record.get("rephrase") or {}).get("rejected", []),
            "frozen": row["submission_status"] == "submitted",
        }

    def _cv_rebuild(self, application_id: str, update) -> dict[str, object]:
        from .cvbuild import package_context, rebuild_package_cv
        row, folder = self._cv_folder(application_id)
        if row["submission_status"] == "submitted":
            raise ValueError("This application is submitted: its CV stays as it was sent.")
        if _hook_source(folder) == "agent":
            # Fix of 2026-12-17: this list belongs to the CV before Claude wrote the job's own one; "Undo all" would
            # silently replace Claude's CV.
            raise ValueError("Claude wrote this CV together with the letter. To change it, open Letter and press Write "
                             "again with a note, for example \u201ckeep the line about the market launch\u201d.")
        context = package_context(folder, self.config)
        record = dict(context["record"])
        update(record)
        built = rebuild_package_cv(context, record)
        if not built["ok"]:
            raise ValueError(f"The CV with this choice does not pass the evidence check: {built['reason']}")
        # The extension gets the new PDF: the export rebuilds a PDF whose DOCX is newer.
        self._enqueue_io("CV export", lambda: (self._top_up_extension(self.current or application_id), self.sync_tracker(self.config)))
        return self.cv_preview(application_id)

    def cv_change(self, application_id: str, change_id: str, active: bool) -> dict[str, object]:
        """Undo or restore one change of the adapted CV."""
        def update(record: dict) -> None:
            found = [item for item in record.get("changes") or [] if item.get("id") == change_id]
            if not found:
                raise ValueError(f"No such change: {change_id}")
            for item in found:
                item["active"] = bool(active)
            record["approved"] = ""
        return self._cv_rebuild(application_id, update)

    def cv_all(self, application_id: str, action: str) -> dict[str, object]:
        """approve (keep the CV as shown), undo (the family CV) or redo (every change again)."""
        if action not in {"approve", "undo", "redo"}:
            raise ValueError("Unknown action")

        def update(record: dict) -> None:
            if action == "approve":
                record["approved"] = datetime_now()
                return
            for item in record.get("changes") or []:
                item["active"] = action == "redo"
            record["approved"] = ""
        return self._cv_rebuild(application_id, update)

    def sync_tracker(self, config: Config) -> str:
        """Update the tracker after a status change; a tracker open in Excel must not block the change."""
        try:
            from .archive import ArchiveBusy, sync_archive
            sync_archive(config.application_output_dir, config.application_archive_dir,
                         texts=bool(getattr(config, "tracker_texts", False)),
                         ats=bool(_ats_on(config)),
                         chance=getattr(config, "queue_order", "lists") == "chance")
        except ArchiveBusy as error:
            return str(error)
        return ""

    def letters_chain(self) -> list[list[str]]:
        return [["prepare-applications", "--existing-only"], ["export-autofill"]]

    def write_chain(self, standard: bool = False) -> list[list[str]]:
        return [["write-hooks", *(["--standard"] if standard else [])], *self.letters_chain()]

    def post(self, path: str, body: dict[str, object]) -> dict[str, object]:
        config = self.config
        output = config.application_output_dir
        if path == "/api/task":
            name = str(body.get("name"))
            after = None
            if name == "auto":
                ads = max(0, int(body.get("max_ads") or 0))
                limit = max(1, min(50, int(body.get("limit") or 10)))
                commands = prepare_chain(ads, limit)
                after = self.apply_next
            elif name == "search":
                ads = max(0, int(body.get("max_ads") or 0))
                limit = max(1, min(50, int(body.get("limit") or 10)))
                commands = prepare_chain(ads, limit, export=False)
            elif name == "prepare":
                ads = max(0, int(body.get("max_ads") or 0))
                limit = max(1, min(50, int(body.get("limit") or 10)))
                commands = prepare_chain(ads, limit)
            elif name == "letters" and not body.get("standard") and str(getattr(config, "writer", "classic")) == "agent":
                return self.write_letters_agent()
            elif name == "letters":
                commands = self.write_chain(standard=bool(body.get("standard")))
            elif name == "pdf":
                # Builds missing or outdated PDFs only (a CV or letter changed in Word is newer than its PDF).
                commands = [["export-autofill"]]
            else:
                raise ValueError("Unknown task")
            if not self.task.start(name, commands, after):
                raise ValueError("Another step is still running.")
            return {"started": name}
        if path == "/api/schedule-prepare":
            if os.name != "nt":
                # Task Scheduler exists on Windows only: on a Mac the nightly run is skipped with one line, no error.
                return {"skipped": True, "message": "Nightly Prepare uses the Windows Task Scheduler; on this computer it "
                                                    "is skipped. Press Prepare yourself when you want new packages."}
            create_prepare_schedule(self.config_path)
            return {"scheduled": "03:00", "name": "jobfilter Prepare"}
        if path == "/api/add-links":
            if self.task.running:
                raise ValueError("Another step is still running.")
            count = append_links(self.manual_paths()[0], str(body.get("text") or ""))
            if not count:
                raise ValueError("Paste at least one job link.")
            if not self.task.start("links", [["add-links"]]):
                raise ValueError("Another step is still running.")
            return {"started": count}
        if path == "/api/retry-links":
            if self.task.running:
                raise ValueError("Another step is still running.")
            if not self.task.start("links", [["add-links", "--retry-errors"]]):
                raise ValueError("Another step is still running.")
            return {"started": "retry"}
        if path == "/api/letter-save":
            from .letter_editor import save_package
            return save_package(
                config, str(body["id"]), str(body.get("intro") or ""),
                str(body.get("company_paragraph") or ""),
            )
        if path == "/api/letter-open":
            package = self.package(str(body["id"]))
            open_file(Path(str(package["letter_path"])))
            return {"opened": package["letter_path"]}
        if path == "/api/daily-write":
            return self.daily_write(str(body["id"]))
        if path == "/api/daily-open":
            return self.daily_open(str(body["id"]))
        if path == "/api/daily-asked":
            return self.daily_asked([str(item) for item in list(body.get("ids") or [])[:50]])
        if path == "/api/daily-answer":
            return self.daily_answer(str(body.get("id") or ""), str(body.get("answer") or ""), str(body.get("by") or "phone"))
        if path == "/api/my-search":
            from . import mysearch
            saved = mysearch.save(self.config, self.config_path, body)
            if body.get("attachments_confirm") or body.get("attachments_other"):
                refreshed = self.refresh_attachments()
                saved["extension"] = ("refreshed: " + ", ".join(map(str, refreshed.get("packages") or []))
                                      if "error" not in refreshed else f"not refreshed: {refreshed['error']}")
            return saved
        if path == "/api/profile-answer":
            # Her answer to one profile question (HQ 14 Dec, enrichment): stored as she gave it.
            from . import enrichment
            return enrichment.answer(self.config_path.parent, str(body.get("id") or ""), str(body.get("answer") or ""),
                                     str(body.get("station") or ""), str(body.get("statement") or ""),
                                     docs=Path(self.config.job_documents_dir),
                                     profile_path=Path(self.config.applicant_profile_path),
                                     bank_path=Path(self.config.answer_bank_path))
        if path == "/api/library-review":
            # HQ review P2.9: her yes or no to one proposed item of the experience library.
            from . import library
            return library.review(self.config_path.parent, str(body.get("id") or ""), str(body.get("answer") or ""),
                                  str(body.get("statement") or ""), str(body.get("station") or ""),
                                  docs=Path(self.config.job_documents_dir))
        if path == "/api/form-data":
            return self.form_data(str(body.get("id") or ""))
        if path == "/api/daily-sent":
            return self.daily_sent(body)
        if path == "/api/daily-one":
            return self.daily_one(str(body.get("id") or ""), bool(body.get("signed_in")))
        if path == "/api/daily-anyway":
            return self.daily_anyway(str(body.get("id") or ""))
        if path == "/api/daily-send":
            return self.daily_send([str(item) for item in list(body.get("ids") or [])[:50]])
        if path == "/api/send-result":
            return self.send_result(body)
        if path == "/api/writer-decide":
            return self.writer_decide(str(body["id"]), int(body.get("index", -1)), str(body.get("decision") or ""))
        if path == "/api/writer-save":
            return self.writer_save(str(body["id"]), str(body.get("text") or ""))
        if path == "/api/writer-again":
            return self.writer_again(str(body["id"]), str(body.get("note") or ""), str(body.get("ad") or ""))
        if path == "/api/letter-mark":
            # letter_check review (fix round, 2026-12-12): "True, keep" or "Remove" for one marked sentence.
            return self.check_mark(str(body["id"]), str(body.get("mark") or ""), str(body.get("action") or ""))
        if path == "/api/paste-ad":
            # Fix round (2026-12-12): the ad text the person pasted for an ad the app could not read.
            return self.paste_ad(str(body["id"]), str(body.get("text") or ""))
        if path == "/api/letter-standard-ok":
            return self.release_standard_letter(str(body["id"]))
        if path == "/api/letter-retry":
            # "Write again" after a letter error, in every state before submission (Held-letter fix, 2026-12-11).
            # A held standard letter is written again in the letter window ("Write again" there, then Save).
            return self.write_again(str(body["id"]))
        if path == "/api/letter-rewrite":
            if config.letter_writer != "claude":
                raise ValueError("Rewrite with Claude is available only when letter_writer is claude.")
            from .claude_writer import rewrite_hook
            return rewrite_hook(
                output, self.bank(config), str(body["id"]), model=config.letter_model or config.claude_model,
                runner=self.answer_runner, effort=getattr(config, "letter_effort", ""),
            )
        if path == "/api/manual-text":
            if self.task.running:
                raise ValueError("Another step is still running.")
            pending_id = str(body.get("id") or "")
            text = str(body.get("text") or "")
            if len(text.strip()) < 80:
                raise ValueError("Paste the complete advertisement text.")
            save_manual_draft(self.manual_paths()[3], pending_id, text, str(body.get("employer") or ""))
            if not self.task.start("manual-text", [["complete-link", "--id", pending_id]]):
                raise ValueError("Another step is still running. Your pasted text was saved; try again when it finishes.")
            return {"started": pending_id, "saved": True}
        if path == "/api/prepare-manual":
            if self.task.running:
                raise ValueError("Another step is still running.")
            url = str(body.get("url") or "")
            item = next((row for row in load_manual_results(self.manual_paths()[4]) if _url_key(row.get("url")) == _url_key(url)), None)
            if item is None:
                raise FileNotFoundError("Manual job result not found")
            if not self.task.start("prepare-manual", [["prepare-applications", "--job-url", url, "--limit", "1"]]):
                raise ValueError("Another step is still running.")
            return {"started": url}
        if path == "/api/manual-remove":
            if self.task.running:
                raise ValueError("Another step is still running.")
            url = str(body.get("url") or "")
            if not _url_key(url):
                raise ValueError("This manual job has no valid URL.")
            item = next(
                (row for row in load_manual_results(self.manual_paths()[4]) if _url_key(row.get("url")) == _url_key(url)),
                None,
            )
            if item is None:
                raise FileNotFoundError("Manual job result not found")
            package_matches = [row for row in _queue_rows(output) if any(
                _url_key(row.get(key)) == _url_key(url) for key in ("url", "external_url", "application_url")
            )]
            package_row = next(
                (row for row in package_matches if str(self.manifest(row).get("board") or "").casefold() == "manual"),
                package_matches[0] if package_matches else None,
            )
            decision = "Nicht beworben"
            if package_row is not None:
                application_id = str(package_row["application_id"])
                status = str(package_row["submission_status"])
                item = {**item, "application_id": application_id}
                note = self.sync_tracker(config)  # save the current letter text before any status change
                if note:
                    raise ValueError(note)
                if status == "submitted":
                    decision = "Beworben"
                else:
                    if status not in {"skipped", "expired"}:
                        set_application_status(output, application_id, "skipped")
                        self.record_outcome(application_id, "skipped")
                    note = self.sync_tracker(config)
                    if note:
                        raise ValueError(note)
            if decision == "Nicht beworben":
                from .archive import record_manual_not_applied
                record_manual_not_applied(config.application_archive_dir, item)
            from .manual_links import remove_manual_result
            remove_manual_result(self.manual_paths()[4], url)
            return {"removed": True, "decision": decision, "tracker": str(config.application_archive_dir / TRACKER_NAME)}
        if path == "/api/manual-open":
            url = str(body.get("url") or "")
            if urlsplit(url).scheme not in {"http", "https"}:
                raise ValueError("Invalid job link")
            self.opener([url])
            return {"opened": url}
        if path == "/api/form-state":
            application_id = str(body.get("id") or "")
            state = str(body.get("state") or "")
            if state not in {"needs", "ready"}:
                raise ValueError("Unknown form state")
            self.form_states[application_id] = {
                "id": application_id, "state": state,
                "reason": str(body.get("reason") or "")[:500],
                "filled": max(0, int(body.get("filled") or 0)),
                "attached": max(0, int(body.get("attached") or 0)),
                "open": max(0, int(body.get("open") or 0)),
                "consent": max(0, int(body.get("consent") or 0)),
                "manual_uploads": max(0, int(body.get("manual_uploads") or 0)),
                "upload_warning": str(body.get("upload_warning") or "")[:800],
                "uploads": list(body.get("uploads") or [])[:30],
                "upload_lines": [_upload_line(line) for line in list(body.get("upload_lines") or [])[:30] if isinstance(line, dict)],
                "no_field": [str(value)[:200] for value in list(body.get("no_field") or [])[:20]],
                "open_labels": [str(value)[:300] for value in list(body.get("open_labels") or [])[:30]],
                "answers_inserted": int(self.form_states.get(application_id, {}).get("answers_inserted") or 0),
            }
            return self.form_states[application_id]
        if path == "/api/answers-inserted":
            application_id = str(body.get("id") or "")
            state = self.form_states.setdefault(application_id, {"id": application_id, "state": "needs"})
            state["answers_inserted"] = max(0, int(body.get("inserted") or 0))
            changed = [str(value)[:300] for value in list(body.get("page_changed") or [])[:30]]
            state["answer_page_changed"] = changed
            if changed:
                state["state"] = "needs"
                state["reason"] = "page changed before Claude's answer; review these fields again"
            return state
        if path == "/api/form-answer-result":
            application_id = str(body.get("id") or "")
            state = self.form_states.setdefault(application_id, {"id": application_id, "state": "needs"})
            rows = []
            changed = {str(value) for value in list(body.get("page_changed") or [])}
            for item in list(body.get("answers") or []):
                if isinstance(item, dict):
                    rows.append({"label": str(item.get("label") or "")[:300], "value": str(item.get("value") or "")[:600],
                                 "reason": str(item.get("source") or "")[:40],
                                 "status": "page changed" if str(item.get("label") or "") in changed else "inserted"})
            for item in list(body.get("suggestions") or []):
                if isinstance(item, dict):
                    rows.append({"label": str(item.get("label") or "")[:300], "value": str(item.get("value") or "")[:600],
                                 "reason": str(item.get("reason") or "")[:200], "status": "suggested"})
            for label, problems in dict(body.get("rejected") or {}).items():
                rows.append({"label": str(label)[:300], "value": "", "reason": "; ".join(map(str, problems))[:600], "status": "rejected"})
            for item in list(body.get("needs_bank") or []):
                if isinstance(item, dict):
                    rows.append({"label": str(item.get("label") or "")[:300], "value": "",
                                 "reason": "add to answer bank", "status": "answer bank"})
            state["answer_rows"] = rows[:30]
            return state
        if path == "/api/extension-pong":
            self.extension_version = str(body.get("version") or "")[:30]
            self.extension_seen = time.monotonic()
            return {"connected": True, "version": self.extension_version}
        if path == "/api/ats-fact":
            return self.ats_fact(body)
        if path == "/api/ats-not-mine":
            from . import atsreport
            row, folder = self._ats_folder(str(body.get("id") or ""))
            atsreport.not_mine(folder, self.config, concept=str(body.get("concept") or ""))
            return self.ats_section(str(row["application_id"]))
        if path == "/api/ats-send":
            from . import atswriter
            row, folder = self._ats_folder(str(body.get("id") or ""))
            from .atsreport import _WRITE
            with _WRITE:
                atswriter.set_skipped(folder, str(body.get("concept") or ""), bool(body.get("send")))
            return self.ats_section(str(row["application_id"]))
        if path == "/api/ats-rebuild":
            return self.ats_rebuild(str(body.get("id") or ""))
        if path == "/api/ats-resetup-all":
            from . import atsreport
            return atsreport.resetup_all(self.config)
        if path == "/api/ats-resetup":
            from . import atsreport
            if body.get("family"):
                atsreport.resetup_apply(self.config, str(body["family"]), [str(item) for item in body.get("items") or []])
            return atsreport.resetup_plan(self.config)
        if path == "/api/cv-change":
            return self.cv_change(str(body.get("id") or ""), str(body.get("change") or ""), bool(body.get("active")))
        if path == "/api/cv-all":
            return self.cv_all(str(body.get("id") or ""), str(body.get("action") or ""))
        if path == "/api/apply-next":
            if self.task.running:
                raise ValueError("Another step is still running.")
            return self.apply_next(str(body.get("done") or ""), str(body.get("outcome") or ""),
                                   open_next=body.get("open", True) is not False)
        if path == "/api/confirm-keywords":
            return self.confirm_keywords(str(body.get("id") or ""), [str(item) for item in body.get("send") or []])
        if path == "/api/open-keyword-review":
            return self.open_keyword_review(str(body.get("id") or ""))
        if path == "/api/confirm-apply":
            return self.confirm_apply(str(body.get("id") or ""))
        if path == "/api/requeue-open":
            # Forms marked open from before (for example by the old "Open all"): back into the queue.
            moved = [
                str(row["application_id"]) for row in _queue_rows(output)
                if row["submission_status"] == "opened" and not row["legacy"]
            ]
            for application_id in moved:
                set_application_status(output, application_id, "not_submitted")
                self.confirmed.discard(application_id)
                self.form_states.pop(application_id, None)
            if self.current in moved:
                self.current = ""
            return {"moved": moved, "tracker_note": self.sync_tracker(config) if moved else ""}
        if path == "/api/restore-title-gated":
            return self.restore_title_gated(str(body.get("id") or ""))
        if path == "/api/prepare-anyway":
            return self.prepare_anyway(str(body.get("url") or ""))
        if path == "/api/contact":
            return self.contact(str(body["id"]), str(body.get("email") or ""), str(body.get("link") or ""))
        if path == "/api/answer-bank-save":
            _, save_entry, _ = answer_bank_functions()
            bank = save_entry(config.answer_bank_path, body)
            from .answerbank import load_bank
            reread = load_bank(config.answer_bank_path)
            if str(body.get("kind") or "saved") == "fact":
                key = str(body.get("key") or "")
                if reread.get("facts", {}).get(key) != bank.get("facts", {}).get(key):
                    raise OSError("The answer bank was written but could not be verified. Close Excel or OneDrive preview and try again.")
            return {"saved": True, "message": "Saved", "facts": reread["facts"], "tools": reread["tools"],
                    "ratings": reread["ratings"], "saved_answers": reread["saved"], "ignore": reread.get("ignore", [])}
        if path == "/api/answer-bank-draft":
            from .claude_writer import ClaudeUnavailable
            from .formanswers import chat_answer
            if config.letter_writer != "claude":
                return {"error": "Claude is switched off (letter_writer is standard in config.yaml)."}
            try:
                return chat_answer(
                    config.autofill_extension_dir / "data" / "data.json", str(body.get("id") or ""),
                    str(body.get("label") or ""), (), model=config.claude_model, runner=self.answer_runner,
                    usage_path=config.output_dir / "usage.jsonl", answer_language=config.answer_language,
                    bank_path=config.answer_bank_path,
                )
            except (ClaudeUnavailable, RuntimeError, ValueError) as error:
                return {"error": str(error), "kind": getattr(error, "kind", "error")}
        if path == "/api/answer":
            from .claude_writer import ClaudeUnavailable
            try:
                requested_mode = str(body.get("mode") or "answer")
                if requested_mode not in {"answer", "suggest", "resolve"}:
                    requested_mode = "answer"
                if config.letter_writer != "claude" and requested_mode == "answer":
                    requested_mode = "resolve"
                application_id = str(body["id"])
                confirmed = application_id in self.confirmed
                if requested_mode in {"answer", "suggest"} and not confirmed:
                    if str(body.get("source") or "") == "panel":
                        return {"answers": [], "suggestions": [], "rejected": {}, "yours": [],
                                "reason": "Press Ich bewerbe mich before asking Claude.", "kind": "confirmation"}
                    requested_mode = "resolve"  # profile, bank and learned answers use no tokens
                result = answer_fields(
                    config.autofill_extension_dir / "data" / "data.json", application_id,
                    list(body.get("fields") or []), output / "form_answers.json",
                    model=config.claude_model, runner=self.answer_runner,
                    user_instruction=str(body.get("instruction") or "")[:1200],
                    force=bool(body.get("force")),
                    mode=requested_mode,
                    bank_path=config.answer_bank_path,
                    answer_language=config.answer_language,
                    allow_optional=bool(body.get("allow_optional")),
                    experience_bank_path=config.experience_bank_path if getattr(config, "experience_bank", False) else None,
                )
                self.observations().produced(str(body["id"]), list(result.get("answers") or []))
                kinds = {str(field.get("label") or ""): str(field.get("kind") or "") for field in list(body.get("fields") or [])
                         if isinstance(field, dict)}
                asked = [{"question": item.get("label"), "answer": item.get("value"), "status": "inserted",
                          "kind": kinds.get(str(item.get("label") or ""), "")}
                         for item in result.get("answers") or [] if item.get("source") == "Claude"]
                asked += [{"question": label, "answer": dict(result.get("rejected_values") or {}).get(label, ""),
                           "status": "rejected", "reasons": list(problems or []), "kind": kinds.get(label, "")}
                          for label, problems in dict(result.get("rejected") or {}).items()]
                if requested_mode == "suggest":
                    asked += [{"question": item.get("label"), "answer": item.get("value"), "status": "suggested",
                               "kind": kinds.get(str(item.get("label") or ""), "select")}
                              for item in result.get("suggestions") or [] if item.get("source") != "learned"]
                self._keep_claude(application_id, asked)
                return result
            except (ClaudeUnavailable, RuntimeError) as error:
                return {"answers": [], "rejected": {}, "yours": [], "reason": str(error), "kind": getattr(error, "kind", "error")}
        if path == "/api/form-map":
            # Form agent (setting form_agent): a model request only for a confirmed application.
            from .formagent import answer_map_request
            return answer_map_request(config, body, confirmed=str(body.get("id") or "") in self.confirmed,
                                      runner=self.answer_runner)
        if path == "/api/form-map-correct":
            from .formagent import answer_correction
            return answer_correction(config, body)
        if path == "/api/chat":
            from .claude_writer import ClaudeUnavailable
            from .formanswers import chat_answer
            if config.letter_writer != "claude":
                return {"error": "Claude is switched off (letter_writer is standard in config.yaml)."}
            application_id = str(body.get("id") or "")
            if application_id and application_id not in self.confirmed:
                return {"error": "Press Ich bewerbe mich before asking Claude.", "kind": "confirmation"}
            try:
                history = [item for item in list(body.get("history") or [])[-6:] if isinstance(item, dict)]
                reply = chat_answer(
                    config.autofill_extension_dir / "data" / "data.json", application_id,
                    str(body.get("message") or ""), history, model=config.claude_model, runner=self.answer_runner,
                    usage_path=config.output_dir / "usage.jsonl",
                    answer_language=config.answer_language,
                    bank_path=config.answer_bank_path,
                )
            except (ClaudeUnavailable, RuntimeError, ValueError) as error:
                return {"error": str(error), "kind": getattr(error, "kind", "error")}
            self._keep_claude(application_id, [
                {"question": item.get("question"), "answer": item.get("answer"), "status": "chat",
                 "reasons": list(item.get("warnings") or []), "kind": "textarea"}
                for item in reply.get("answers") or []])
            return reply
        if path == "/api/observe":
            try:
                records = body.get("fields") if isinstance(body.get("fields"), list) else [body]
                store = self.observations()
                kept = sum(1 for record in records[:50] if isinstance(record, dict)
                           and store.observe(str(body.get("id") or ""), {**record, "page": body.get("page") or record.get("page")}))
                return {"observed": kept}
            except PermissionError:
                # OneDrive locks are queued by safeio. This guard keeps observation relay
                # traffic non-blocking even if a third-party write raises unexpectedly.
                return {"observed": 0, "queued": True}
        if path == "/api/answer-review-save":
            result = self.review_store().save(
                config.answer_bank_path, str(body.get("application") or ""), str(body.get("item") or ""),
                answer=None if body.get("answer") is None else str(body.get("answer")),
                scope=str(body.get("scope") or "") or None,
            )
            return {**result, **self.answer_review()}
        if path == "/api/answer-review-drop":
            self.review_store().drop(str(body.get("application") or ""), str(body.get("item") or ""))
            return self.answer_review()
        if path == "/api/answer-review-save-all":
            # "Save all as they are" for one application; Claude's rejected answers stay for the person to decide.
            store, saved = self.review_store(), 0
            for item in [item for item in store.items() if item.get("application") == str(body.get("application") or "")]:
                if item.get("claude_status") == "rejected" and item.get("source") == "Claude, rejected by the check":
                    continue
                store.save(config.answer_bank_path, str(item["application"]), str(item["id"]))
                saved += 1
            return {"saved_count": saved, **self.answer_review()}
        if path == "/api/learned-edit":
            from .learning import edit_learned
            bank = edit_learned(
                config.answer_bank_path, str(body.get("key") or ""), str(body.get("group") or "text"),
                answer=body.get("answer"), scope=body.get("scope"), delete=bool(body.get("delete")),
                language=str(body.get("language") or ""),
            )
            return {"saved": True, "learned": bank["learned"]}
        if path == "/api/pending-resolve":
            from .learning import resolve_pending
            bank = resolve_pending(config.answer_bank_path, int(body.get("index", -1)), bool(body.get("keep")))
            return {"saved": True, "pending": bank["pending"], "facts": bank["facts"]}
        if path == "/api/form-log":
            record = {
                "time": datetime_now(), "host": str(body.get("host") or "")[:253],
                "path": str(body.get("path") or "")[:1000], "id": str(body.get("id") or "")[:100],
                "fields": [
                    {
                        **{key: field.get(key) for key in ("label", "kind", "key", "status", "required")},
                        **({"files": [str(name)[:260] for name in list(field.get("files") or [])[:10]]}
                           if field.get("kind") == "file" else {}),
                    }
                    for field in list(body.get("fields") or []) if isinstance(field, dict)
                ],
                **({"uploads": [_upload_line(line) for line in list(body.get("uploads") or [])[:30] if isinstance(line, dict)]}
                   if body.get("uploads") else {}),
            }
            append_form_log(output / "form_log.jsonl", record)
            return {"logged": True}
        if path == "/api/claude-check":
            return claude_status()
        if path == "/api/doctor":
            from .doctor import doctor_checks
            checks = doctor_checks(config, self.config_path)
            return {"ok": all(ok for _, ok, _ in checks), "lines": [
                {"status": "OK" if ok else "MISSING", "name": name, "detail": detail}
                for name, ok, detail in checks
            ]}
        if path == "/api/ping":
            self.last_ping, self.bye_at = time.monotonic(), 0.0
            return {"ok": True}
        if path == "/api/letter-wait":
            return self.wait_for_letter(str(body.get("id") or ""), float(body.get("seconds") or 0))
        if path == "/api/bye":
            self.bye_at = time.monotonic()
            return {"ok": True}
        if path == "/api/stop-all":
            return self.stop_all()
        if path == "/api/quit":
            # "Quit jobfilter" in the window, or a new start of the same folder (Track B, HQ 2026-12-12): the app stops
            # without Task Manager. Work in progress is cancelled as when the window closes.
            # Quit stops what is running first (Farzad, 2026-12-19: Quit refused while the search ran, and nothing
            # could stop the search).
            self.stop_all()
            self.quit_requested.set()
            return {"stopping": True}
        if path == "/api/status":
            application_id = str(body["id"])
            status = str(body["status"])
            if application_id in self.letter_cancellations and status in {"skipped", "not_submitted"}:
                self.letter_cancel_outcomes[application_id] = "skipped" if status == "skipped" else "later"
                self.letter_cancellations[application_id].set()
            if status == "submitted":
                # A form Claude filled was never marked "opened": the person sent it in Chrome (2026-12-17).
                waiting = next((row for row in _queue_rows(output) if row["application_id"] == application_id), None)
                if waiting and waiting["submission_status"] == "not_submitted" and _form_waiting(Path(str(waiting["package_dir"]))):
                    self._mark_opened(application_id)
            manifest = set_application_status(output, application_id, status)
            if status in {"skipped", "not_submitted"}:
                self.confirmed.discard(application_id)
            if status == "not_submitted":   # her word that nothing was sent: the next send attempt is allowed again
                from .gate import release_send
                for item in _queue_rows(output):
                    if item["application_id"] == application_id:
                        release_send(Path(str(item["package_dir"])))
            self.record_outcome(application_id, status)
            return {"status": manifest["submission_status"], "tracker_note": self.sync_tracker(config)}
        if path == "/api/prepare-open":
            return self.make_ready(str(body.get("id") or ""))
        if path == "/api/open":
            application_id = str(body["id"])
            row = next(item for item in _queue_rows(output) if item["application_id"] == application_id)
            if row["submission_status"] != "opened":
                # The page asks /api/prepare-open first and stops on a failure; here it is best effort, so a form
                # opens as before even when its package cannot be exported (the extension then fills the profile).
                try:
                    self.make_ready(application_id)   # a no-op when the package is in the extension already
                except ValueError:
                    # Release 11 (Codex review of release 10): an automatic caller (the daily run's "open for her")
                    # gets the failure; nothing opens for a package that is not ready. A click in the app still
                    # opens the form best effort, as before.
                    if body.get("strict"):
                        raise
            if row["submission_status"] == "needs_hook":
                self.current = application_id
                via = self.open_route(self.config, row)
                self._start_background(
                    self._top_up_extension, application_id, name=f"jobfilter-export-{application_id}",
                )
                return {"url": row["application_url"]}
            self._mark_opened(application_id)
            self.current = application_id
            self.open_route(self.config, row)
            return {"url": row["application_url"]}
        if path == "/api/tracker":
            from .osutil import open_path
            note = self.sync_tracker(config)
            tracker = config.application_archive_dir / TRACKER_NAME
            open_path(tracker)
            return {"opened": str(tracker), "tracker_note": note}
        if path == "/api/folder":
            from .osutil import open_path
            folder = self.package(str(body["id"]))["folder"]
            open_path(folder)
            return {"opened": folder}
        raise FileNotFoundError(path)

    def wait_for_letter(self, application_id: str, seconds: float, step: float = 0.25) -> dict[str, object]:
        """Answer once the letter of this application is no longer being written, or after ``seconds`` (at most 50).

        The app page keeps one such request open while a letter is written. A browser slows the timers of a page in a
        background tab (to once a minute after a few minutes), but not the answer to a request, so the page hears at
        once that the letter is ready and tells the extension, which attaches it to the open form.
        """
        end = time.monotonic() + max(0.0, min(seconds, 50.0))
        while True:
            state = str(self.letter_states.get(application_id, {}).get("state") or "")
            if state != "writing" or time.monotonic() >= end:
                return {"id": application_id, "state": state}
            time.sleep(step)

    def should_stop(self, now: float) -> bool:
        """True once the app window was closed (or went silent) and nothing is running."""
        if self.task.running or not self.last_ping:
            return False
        try:
            # HQ 14 Dec (her PC): the app stopped under a daily run once its window had been silent for 15 minutes,
            # and the run lost its letters' last step and its forms. A run that is going keeps the app open.
            from .daily import run_going
            if run_going(Path(self.config_path).resolve().parent):
                return False
        except Exception:  # noqa: BLE001 - the window's own rule still applies
            pass
        if getattr(self.config, "daily_start_requests", False):
            return False   # HQ 14 Dec 23:20: the app waits for start requests ("Quit jobfilter" still ends it)
        if self.bye_at and now - self.bye_at > 8 and self.last_ping <= self.bye_at:
            return True
        return now - self.last_ping > IDLE_SECONDS

    def get(self, path: str, query: dict[str, list[str]]) -> dict[str, object]:
        if path == "/api/state":
            return self.state()
        if path == "/api/cv":
            return self.cv_preview(query.get("id", [""])[0])
        if path == "/api/skills-prompt":
            from . import atsreport
            return {"text": atsreport.skills_prompt(self.config)}
        if path == "/api/ats":
            application_id = query.get("id", [""])[0]
            if query.get("fresh", [""])[0] == "1":
                from . import atsreport
                row, folder = self._ats_folder(application_id)
                stamp = self._ats_stamp()
                if self._ats_stamps.get(application_id) != stamp:
                    with atsreport._WRITE:
                        atsreport.reanalyse(folder, self.config)
                    self._ats_stamps[application_id] = stamp
                section = self.ats_section(application_id)
                section["ad_text"] = self._ad_text(row)
                return section
            return self.ats_section(application_id)
        if path == "/api/ats-resetup":
            from . import atsreport
            return atsreport.resetup_plan(self.config)
        if path == "/api/package":
            return self.package(query.get("id", [""])[0])
        if path == "/api/my-search":
            from . import mysearch
            return mysearch.current(self.config)
        if path == "/api/daily-status":
            return self.daily_status([item for item in query.get("ids", [""])[0].split(",") if item])
        if path == "/api/daily-summary":
            from .daily import latest_summary
            return latest_summary(self.config)
        if path == "/api/answer-review":
            return self.answer_review()
        raise FileNotFoundError(path)


def _ats_brief(folder: Path) -> dict[str, object] | None:
    """The queue's line for ATS Match: the estimate, and the measured shares once the documents are written."""
    try:
        record = json.loads((folder / "ats_match.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"estimate": None, "after": None}
    after = record.get("after") or {}
    return {"estimate": record.get("estimate"),
            "after": {key: after.get(key) for key in ("cv_percent", "letter_percent", "both_percent")} if after else None}


def _upload_line(line: dict) -> dict[str, object]:
    """One upload field after a fill: the files that went in, or why none (file names only, never contents)."""
    return {"label": str(line.get("label") or "")[:120], "files": [str(name)[:200] for name in list(line.get("files") or [])[:10]],
            "why": str(line.get("why") or "")[:300]}


def _ats_on(config) -> bool:
    """ATS Match's own keyword window and CV writing. With Writer B (writer: agent) Claude reads the ad, writes the
    letter and the CV changes in one session and lists the keywords in the letter window: one click, no keyword step."""
    return bool(getattr(config, "ats_match", False)) and str(getattr(config, "writer", "classic")) != "agent"


def _form_waiting(folder: Path) -> str:
    """What is left on a form Claude filled and left open in Chrome, in one line, or "" (2026-12-17)."""
    from .formfill import plain
    try:
        result = json.loads((folder / "form_result.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(result, dict) or result.get("sent") or not result.get("fields_filled") \
            or result.get("stopped_at") not in {"send", "consent", "captcha", "login", "account", "question", "cookie",
                                                "attachment_size"}:
        return ""
    return plain(result)


def _hook_source(folder: Path) -> str:
    try:
        return str(json.loads((folder / "hook.json").read_text(encoding="utf-8")).get("source", ""))
    except (OSError, ValueError, AttributeError):
        return ""


def datetime_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def append_form_log(path: str | Path, record: dict[str, object], *, limit: int = FORM_LOG_LIMIT) -> None:
    """Append one value-free JSON line; app startup performs the bounded trim."""
    from .safeio import append_jsonl as safe_append
    safe_append(path, record, compact=True)


def edge_path() -> str | None:
    """Configured Chromium browser; retained as a compatibility alias."""
    from .osutil import browser_path
    return browser_path("auto")


def open_urls(urls: list[str]) -> None:
    """Open pages as tabs of the normal Edge window (the default browser when Edge is missing)."""
    edge = edge_path()
    if edge:
        from .osutil import is_mac
        bundle = edge.split(".app/", 1)[0] + ".app" if is_mac() and ".app/" in edge else ""
        # macOS (2026-12-11): "open -a" hands the pages to the running browser and brings its window to the front.
        command = ["open", "-a", bundle, *urls] if bundle else [edge, *urls]
        subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return
    for url in urls:
        webbrowser.open(url)


def open_file(path: Path) -> None:
    """Open a file with the operating system's associated program."""
    from .osutil import open_path
    open_path(path)


def app_icon_ico() -> bytes:
    """Wrap the extension's PNG in an ICO container without duplicating the artwork."""
    png = APP_ICON.read_bytes()
    header = struct.pack("<HHH", 0, 1, 1)
    entry = struct.pack("<BBBBHHII", 128, 128, 0, 0, 1, 32, len(png), 22)
    return header + entry + png


def ensure_app_shortcut(edge: str, url: str, *, runner=subprocess.run) -> Path | None:
    """Create the Edge app shortcut whose icon Windows uses for the taskbar button."""
    if os.name != "nt" or not os.environ.get("LOCALAPPDATA"):
        return None
    folder = Path(os.environ["LOCALAPPDATA"]) / "jobfilter"
    folder.mkdir(parents=True, exist_ok=True)
    icon = folder / "jobfilter.ico"
    wanted = app_icon_ico()
    if not icon.exists() or icon.read_bytes() != wanted:
        temporary = icon.with_suffix(".tmp")
        temporary.write_bytes(wanted)
        temporary.replace(icon)
    shortcut = folder / "jobfilter.lnk"
    script = (
        "$w=New-Object -ComObject WScript.Shell;"
        "$s=$w.CreateShortcut($env:JF_SHORTCUT);"
        "$s.TargetPath=$env:JF_EDGE;$s.Arguments=$env:JF_ARGUMENTS;"
        "$s.WorkingDirectory=$env:JF_WORKDIR;$s.IconLocation=$env:JF_ICON;"
        "$s.Description='jobfilter';$s.Save()"
    )
    environment = dict(
        os.environ, JF_SHORTCUT=str(shortcut), JF_EDGE=edge,
        JF_ARGUMENTS=f'--app="{url}" --window-size=1120,920',
        JF_WORKDIR=str(Path(edge).parent), JF_ICON=f"{icon},0",
    )
    done = runner(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", script],
        stdin=subprocess.DEVNULL, capture_output=True, creationflags=NO_WINDOW, env=environment,
    )
    return shortcut if getattr(done, "returncode", 1) == 0 and shortcut.is_file() else None


def open_window(url: str) -> None:
    """The app in a window of its own: no tabs, no address bar."""
    edge = edge_path()
    if edge:
        shortcut = ensure_app_shortcut(edge, url)
        if shortcut:
            from .osutil import open_path
            open_path(shortcut)
            return
        subprocess.Popen([edge, f"--app={url}", "--window-size=1120,920"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        webbrowser.open(url)


def running_version(url: str) -> str | None:
    """Code fingerprint of a jobfilter app already answering at ``url`` ("" for an older app), else None."""
    try:
        with urllib.request.urlopen(url + "api/hello", timeout=2) as response:  # noqa: S310 - fixed local address
            hello = json.loads(response.read())
    except (OSError, ValueError):
        return None
    if not isinstance(hello, dict) or hello.get("app") != "jobfilter":
        return None
    return str(hello.get("version") or "")


def make_handler(app: App) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: object) -> None:  # keep the console quiet
            return

        def _send(self, status: int, payload: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(payload)

        def _json(self, status: int, data: object) -> None:
            self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def _local(self) -> bool:
            host = (self.headers.get("Host") or "").split(":")[0]
            return host in {"127.0.0.1", "localhost"}

        def _guarded(self, action) -> None:
            try:
                self._json(HTTPStatus.OK, action())
            except (FileNotFoundError, StopIteration) as error:
                self._json(HTTPStatus.NOT_FOUND, {"error": str(error) or "not found"})
            except (ValueError, KeyError, RuntimeError, OSError) as error:
                print(f"BAD_REQUEST {self.path}: {type(error).__name__}: {error}", flush=True)
                self._json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
            except Exception as error:  # noqa: BLE001 - never drop the connection without an answer
                import traceback
                print(f"ERROR {self.path}: {type(error).__name__}: {error}\n{traceback.format_exc()}", flush=True)
                try:
                    self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"{type(error).__name__}: {error}"})
                except OSError:
                    pass

        def do_GET(self) -> None:  # noqa: N802
            if not self._local():
                self._json(HTTPStatus.FORBIDDEN, {"error": "local use only"})
                return
            parts = urlsplit(self.path)
            if parts.path == "/api/hello":
                self._json(HTTPStatus.OK, {"app": "jobfilter", "version": APP_VERSION,
                                           "folder": folder_id(app.config_path), "pid": os.getpid()})
                return
            if parts.path in {"/favicon.ico", "/app-icon.ico"}:
                self._send(HTTPStatus.OK, app_icon_ico(), "image/x-icon")
                return
            if parts.path == "/app-icon.png":
                self._send(HTTPStatus.OK, APP_ICON.read_bytes(), "image/png")
                return
            if parts.path == "/manifest.webmanifest":
                self._json(HTTPStatus.OK, {
                    "name": "jobfilter", "short_name": "jobfilter", "start_url": "/", "display": "standalone",
                    "background_color": "#1a1f26", "theme_color": "#1a1f26",
                    "icons": [{"src": "/app-icon.png", "sizes": "128x128", "type": "image/png"}],
                })
                return
            if parts.path.startswith("/go/"):
                # Claude in Chrome opens each form here (extension_mode: uploads): the extension binds the tab to the
                # package, then the page goes on to the employer's form. No token: it only names a form link.
                self._send(HTTPStatus.OK, app.go_page(parts.path[4:].strip("/")).encode("utf-8"), "text/html; charset=utf-8")
                return
            if parts.path == "/":
                page = PAGE.read_text(encoding="utf-8").replace("__TOKEN__", app.token)
                self._send(HTTPStatus.OK, page.encode("utf-8"), "text/html; charset=utf-8")
                return
            if self.headers.get("X-JF-Token") != app.token:
                self._json(HTTPStatus.FORBIDDEN, {"error": "missing token"})
                return
            self._guarded(lambda: app.get(parts.path, parse_qs(parts.query)))

        def do_POST(self) -> None:  # noqa: N802
            parts = urlsplit(self.path)
            if parts.path == "/ext/upload-report":
                # From the extension's background worker only: the custom header makes a web page's request need a
                # preflight this server never grants.
                if not self._local() or self.headers.get("X-JF-Ext") != "1":
                    self._json(HTTPStatus.FORBIDDEN, {"error": "extension only"})
                    return
                length = min(int(self.headers.get("Content-Length") or 0), 200_000)
                try:
                    body = json.loads(self.rfile.read(length) or b"{}")
                except ValueError:
                    self._json(HTTPStatus.BAD_REQUEST, {"error": "invalid JSON"})
                    return
                body = body if isinstance(body, dict) else {}
                if body.get("check") is True:
                    self._guarded(lambda: app.upload_allowed(str(body.get("id") or "")))
                elif body.get("sent_seen") is True:
                    self._guarded(lambda: app.sent_seen(body))
                else:
                    self._guarded(lambda: app.upload_report(body))
                return
            token = self.headers.get("X-JF-Token")
            if parts.path == "/api/bye":  # sent while the window closes, where no header can be set
                token = parse_qs(parts.query).get("t", [""])[0]
            if not self._local() or token != app.token:
                self._json(HTTPStatus.FORBIDDEN, {"error": "missing token"})
                return
            length = min(int(self.headers.get("Content-Length") or 0), 2_000_000)
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                self._json(HTTPStatus.BAD_REQUEST, {"error": "invalid JSON"})
                return
            self._guarded(lambda: app.post(parts.path, body if isinstance(body, dict) else {}))

    return Handler


def folder_id(config_path: str | Path) -> str:
    """Which project folder an app serves: two copies of the app (Track A, Track B) never replace each other."""
    return hashlib.sha256(str(Path(config_path).resolve().parent).casefold().encode("utf-8")).hexdigest()[:12]


SESSION_FILE = "app_session.json"   # in out/: the running app's token, so a new start of the same folder can stop it


def hello_of(url: str) -> dict[str, object] | None:
    try:
        with urllib.request.urlopen(url + "api/hello", timeout=2) as response:  # noqa: S310 - fixed local address
            hello = json.loads(response.read())
    except (OSError, ValueError):
        return None
    return hello if isinstance(hello, dict) and hello.get("app") == "jobfilter" else None


def quit_running(url: str, session: Path) -> bool:
    """Ask the app at ``url`` to quit, with the token it left in ``session`` (same folder only)."""
    try:
        token = str(json.loads(session.read_text(encoding="utf-8")).get("token") or "")
        request = urllib.request.Request(url + "api/quit", data=b"{}", method="POST",
                                         headers={"X-JF-Token": token, "Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310 - fixed local address
            return bool(json.loads(response.read()).get("stopping"))
    except (OSError, ValueError):
        return False


def take_over(port: int, config_path: str | Path, *, ask=None, wait: float = 20.0) -> str:
    """The port of this app is taken. Returns "replaced" (the running jobfilter of this folder, or an older one that
    cannot say its folder, was stopped after one question), "show" (the person keeps the running one), or "other"
    (another program or another folder's jobfilter: this one uses a free port)."""
    from .osutil import ask as ask_window, end_process, listening_pid
    ask = ask or ask_window
    url = f"http://127.0.0.1:{port}/"
    hello = hello_of(url)
    if hello is None:
        return "other"
    folder = str(hello.get("folder") or "")
    if folder and folder != folder_id(config_path):
        return "other"
    question = ("jobfilter is already running for this folder. Restart it now with the current version? "
                "Work in progress is stopped.\n\nNo: show the running jobfilter.") if folder else (
                "An older jobfilter is running on this computer and cannot be asked which folder it serves. "
                "Stop it and start this one?\n\nNo: show the running jobfilter.")
    if not ask("jobfilter", question):
        return "show"
    session = Path(config_path).resolve().parent / "out" / SESSION_FILE
    asked = folder and quit_running(url, session)
    if not asked:
        pid = int(hello.get("pid") or 0) or listening_pid(port)
        if pid and pid != os.getpid():
            end_process(pid)
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if hello_of(url) is None:
            return "replaced"
        time.sleep(0.5)
    return "other"


def serve(config_path: str | Path, *, port: int = 8791, open_browser: bool = True) -> None:
    app = App(config_path)
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(app))
    except OSError:
        running = f"http://127.0.0.1:{port}/"
        outcome = take_over(port, config_path)
        if outcome == "show":
            print(f"jobfilter is already running: {running}")
            if open_browser:
                open_window(running)
            app.stop()
            return
        server = None
        if outcome == "replaced":
            for _ in range(10):
                try:
                    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(app))
                    break
                except OSError:
                    time.sleep(0.5)
        # The port is taken by something else, or by another folder's app: use a free port.
        server = server or ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    app.base_url = url   # forms open through /go/<id>, so the extension binds the tab and gives the job its own window
    session = Path(app.config_path).parent / "out" / SESSION_FILE
    try:
        session.parent.mkdir(parents=True, exist_ok=True)
        session.write_text(json.dumps({"token": app.token, "pid": os.getpid(), "url": url}), encoding="utf-8")
    except OSError:
        pass
    print(f"jobfilter app: {url}")
    print("Close the jobfilter window or press Quit jobfilter to stop the app.")
    if open_browser:
        open_window(url)

    def watch() -> None:
        last = 0.0
        while not app.quit_requested.is_set() and not (open_browser and app.should_stop(time.monotonic())):
            if getattr(app.config, "daily_start_requests", False) and time.monotonic() - last >= 10:
                last = time.monotonic()
                try:   # HQ 14 Dec 23:20: one run per start request, no click on the screen
                    from .startrequest import handle
                    handle(Path(app.config_path).resolve().parent, Path(app.config_path).resolve())
                except Exception:  # noqa: BLE001 - the next look tries again
                    pass
            time.sleep(1)
        server.shutdown()

    threading.Thread(target=watch, daemon=True).start()
    app.prewarm_ats()   # the first Keywords window opens quickly
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        app.stop()
        try:
            if json.loads(session.read_text(encoding="utf-8")).get("token") == app.token:
                session.unlink()
        except (OSError, ValueError):
            pass
