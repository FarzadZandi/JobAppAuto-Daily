"""Writer B (2026-12-12): Claude Code writes the letter and the CV changes as a session.

On "Ich bewerbe mich" (and "Write again") the app puts the job's inputs into ``<package>/writer_in/`` and starts the
person's own Claude Code (model ``writer_model``, thinking on, ``--effort writer_effort``, signed in with the plan,
no key) in the package folder. The instructions are the skill ``.claude/skills/jobappauto-write/SKILL.md`` (a copy
goes into writer_in/, because the session can read nothing outside the package folder and Job App Docs). Claude
writes ``writer_out/letter.json``, ``cv_changes.json``, ``keywords.json`` and ``notes.json``.

The app checks only form and hard stops (one greeting, the right employer and title, one page, no text about the
task), builds the DOCX files with the existing builders and shows the letter with Claude's notes. There is no fact
gate and no standard letter because of a check: the person decides every marked sentence ("True, keep" or
"Remove"). Uploads wait only while a marked sentence or a field such as "[Gehaltsvorstellung]" is open.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from datetime import date
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import yaml

SKILL_FILE = Path(__file__).resolve().parents[1] / ".claude" / "skills" / "jobappauto-write" / "SKILL.md"
IN = "writer_in"          # only the ad text the person pasted
RUNS = "writer_runs"      # one new folder per session: input.md and Claude's four files (never deleted while in use)
OUT = "writer_out"        # the single output folder of builds before 2026-12-12 16:00 (still read, never removed)
DONE = "done.json"        # written last: the run whose letter was built is the current one
OUTPUT_FILES = ("letter.json", "cv_changes.json", "keywords.json", "notes.json", "answers.json")


FIXED_DIR = "writer_fixed"   # in out/: the part of every session that is the same for all her jobs


def prompt(fixed: Path) -> str:
    """The same words for every job (the job's own data is in job.md of the working folder), so Claude Code can
    read the start of each session, and the fixed file, from its cache (HQ, 2026-12-12: least tokens)."""
    return (f"Lies zuerst die Datei {Path(fixed).as_posix()} ganz (Anweisungen, ihre Fakten und Lebenslaufdaten), "
            "dann job.md in deinem Arbeitsordner (diese Stelle). Befolge die Anweisungen genau. Lies keine andere "
            "Datei. Schreibe die fünf Dateien in einem Schritt in deinen Arbeitsordner und antworte zum Schluss mit "
            "einer Zeile.")


# ------------------------------------------------------------------------------------------------------ files
# A package lies in OneDrive: OneDrive, the virus scanner, Word or an open Explorer window can hold a file or a folder
# for a moment (HQ's real run, 2026-12-12: "[WinError 5] Access is denied: ...\\writer_out"). Nothing here deletes a
# folder in use; every write retries for a few seconds and then goes on under a new name instead of failing.

LOCK_WAIT = 5.0   # seconds a locked file or folder is tried again before a new name is used


def _io(action: Callable[[], Any], seconds: float | None = None) -> Any:
    deadline = time.monotonic() + (LOCK_WAIT if seconds is None else seconds)
    while True:
        try:
            return action()
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.4)


def _free_name(target: Path) -> Path:
    for number in range(2, 100):
        candidate = target.with_name(f"{target.stem}_{number}{target.suffix}")
        if not candidate.exists():
            return candidate
    return target.with_name(f"{target.stem}_{int(time.time())}{target.suffix}")


def place(temporary: Path, target: Path) -> Path:
    """Move a finished file into place. When the old file stays locked, the new one keeps a new name (the caller
    records it); the old file is left alone."""
    try:
        _io(lambda: os.replace(temporary, target))
        return target
    except PermissionError:
        other = _free_name(target)
        _io(lambda: os.replace(temporary, other))
        return other


def write_text(path: Path, text: str) -> Path:
    """Write a file whole (temporary file, then into place); a locked file is kept and a new name is used."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    _io(lambda: temporary.write_text(text, encoding="utf-8"))
    return place(temporary, path)


def _json_file(path: Path) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def write_json(path: Path, value: Any) -> Path:
    return write_text(path, json.dumps(value, ensure_ascii=False, indent=1))


def new_run(folder: Path) -> Path:
    """A new folder for one session (writer_runs/run_<time>)."""
    base = Path(folder) / RUNS
    for attempt in range(20):
        name = time.strftime("run_%Y%m%d-%H%M%S") + (f"-{attempt}" if attempt else "")
        path = base / name
        if path.exists():
            continue
        try:
            _io(lambda: path.mkdir(parents=True))
            return path
        except (FileExistsError, PermissionError):
            continue
    raise WriterProblem("failed", f"No new folder could be made in {base} (the folder is locked).")


def current_out(folder: Path) -> Path | None:
    """The folder of the current letter: the newest finished run, else the output folder of an older build."""
    runs = Path(folder) / RUNS
    try:
        finished = sorted((path for path in runs.iterdir() if (path / DONE).is_file()), key=lambda path: path.name)
    except OSError:
        finished = []
    if finished:
        return finished[-1]
    legacy = Path(folder) / OUT
    return legacy if (legacy / "letter.json").is_file() else None


def cleanup_runs(folder: Path, keep: int = 3) -> list[str]:
    """Remove old run folders, best effort: a folder that stays locked is left for the next time."""
    current = current_out(folder)
    runs = Path(folder) / RUNS
    try:
        folders = sorted((path for path in runs.iterdir() if path.is_dir()), key=lambda path: path.name)
    except OSError:
        return []
    left = []
    for path in folders[:-keep] if keep else folders:
        if path == current:
            continue
        try:
            shutil.rmtree(path)
        except OSError:
            left.append(path.name)
    return left
# Every flag the session needs; checked against the installed Claude Code's own --help before the first run.
FLAGS = ("--model", "--effort", "--tools", "--allowedTools", "--permission-mode", "--permission-prompts",
         "--restricted", "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence",
         "--output-format")
TOOLS = "Read,Glob,Grep,Write"
# Used when this Claude Code lists them (HQ 2026-12-13, the cache): fixed.md in the system prompt, so every session
# reads it from the shared cache, and the per-session context out of the system prompt.
CACHE_FLAGS = ("--append-system-prompt-file", "--exclude-dynamic-system-prompt-sections")
# HQ's run of 2026-12-13: her --help did not list them, so none was sent. Both are in the official CLI reference, so
# they are tried; an option this Claude Code refuses ends the start before any token, and it is left out from then on
# (remembered in refused_options.json in the writer's folder).
_refused: set[str] = set()
_version_cache: dict[str, str] = {}


def claude_version(executable: str, runner: Callable[..., Any] = subprocess.run) -> str:
    if runner is not subprocess.run:     # a stand-in in tests: no version to read
        return ""
    if executable not in _version_cache:
        try:
            done = runner([executable, "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=30, stdin=subprocess.DEVNULL)
            _version_cache[executable] = str(getattr(done, "stdout", "") or "").strip()[:60]
        except (OSError, subprocess.SubprocessError):
            _version_cache[executable] = ""
    return _version_cache[executable]


def _refused_options(work: Path) -> set[str]:
    try:
        return _refused | set(json.loads((work / "refused_options.json").read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return set(_refused)


def _refuse(work: Path, flag: str) -> None:
    _refused.add(flag)
    try:
        (work / "refused_options.json").write_text(json.dumps(sorted(_refused_options(work) | {flag})), encoding="utf-8")
    except OSError:
        pass
def allowed() -> tuple[str, ...]:
    return ("Read", "Glob", "Grep", "Write(./**)", "Edit(./**)")  # the working folder only; Edit rules govern writing
FIELD = re.compile(r"\[(Gehaltsvorstellung|[A-ZÄÖÜ][^\]\n]{2,40})\]")
GREETING = re.compile(r"\b(Sehr geehrte[rn]?|Liebe[rs]?|Hallo|Guten Tag)\b")
META = re.compile(r"(\bJSON\b|writer_(?:in|out|runs)|run_\d{8}|SKILL\.md|\bals (?:KI|Sprachmodell)\b|\bHier (?:ist|sind) (?:das|der|die|ein)\b|"
                  r"\bIch habe (?:das|den|die) (?:Anschreiben|Brief|Dateien)\b|\bdiese[sm]? Anschreiben\b.{0,20}\bgeschrieben\b|"
                  r"\bAnweisung(?:en)?\b|\bPrompt\b)", re.IGNORECASE)
MAX_WORDS = 260   # paragraphs + closing; about one page in the template (Calibri 11, A4)
_help_cache: dict[str, str] = {}


class WriterProblem(Exception):
    """``kind``: needs_ad (no employer text: ask the person to paste the ad), unavailable (Claude Code missing, signed
    out or lacking a needed option: the classic writer takes over), failed (the session ended without usable files),
    form (a hard stop after one retry)."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind


# ------------------------------------------------------------------------------------------------------ the ad text

_BA_CHROME = [
    r"Jobsuche der BA", r"Zur Jobsuche", r"Startseite", r"Vormerken", r"Notiz / Status", r"Notiz hinzufügen",
    r"Bitte anmelden, um diese Funktion zu nutzen\.", r"Bewerbungsstatus hinzufügen", r"\bTeilen\b",
    r"Vollständige Stellenbeschreibung bei unserem Kooperationspartner einsehen:?", r"Externe Seite öffnen",
    r"Stelle betreut durch (?:Arbeitgeber|Agentur für Arbeit)", r"Veröffentlichungsdatum:\s*Vor \d+ Tagen? veröffentlicht",
    r"Zur Bewerbung", r"Jetzt bewerben", r"Merken", r"Drucken",
]
_FOOTER = re.compile(r"(Fußbereich|Verstoß melden|Quelle:\s|Cookie-?Einstellungen|Datenschutzerklärung\s+Impressum)")
_CSS = re.compile(r"(/\*.*?\*/|@(?:font-face|keyframes|media|import)[^{]*\{(?:[^{}]|\{[^{}]*\})*\}|"
                  r"[#.:\w\-\[\]=\"' >,*()]+\{[^{}]{0,2000}\})", re.S)


def clean_ad(text: str) -> str:
    """The employer's text without the job board's menus, footer and page code (one real run's saved text began with the
    Arbeitsagentur's menu; another was 31,000 characters of CSS)."""
    value = str(text or "").replace("\r", "")
    for _ in range(3):
        value = _CSS.sub(" ", value)
    # The Arbeitsagentur page of a partner's ad (XING, yourfirm): its footer ("Quelle: XING ... Verstoß melden") stands
    # BEFORE the employer's full text (real run 2026-12-18: an employer, an employer and an employer were cut to the menu and the
    # letter was refused as "needs_ad"). Then the text after the footer is the ad.
    after = re.search(r"Verstoß melden(?:\s+null)?\s", value)
    if after and len(re.findall(r"\b[A-Za-zÄÖÜäöüß][a-zäöüß]{2,}\b", value[after.end():])) >= 80:
        head = value[:after.start()]
        facts = re.findall(r"(Arbeitsort\s+[^|]{2,60}?|Anstellungsart\s+\w+|Beginn\s+[\w. ]{2,20}?|Befristung\s+\w+)"
                           r"(?=\s+(?:Angebotsart|Anstellungsart|Befristung|Beginn|Berufsbezeichnung|Vormerken|$))", head)
        value = (" · ".join(" ".join(item.split()) for item in facts) + "\n\n" if facts else "") + value[after.end():]
        footer = _FOOTER.search(value)
        if footer and footer.start() > 200:
            value = value[:footer.start()]
    else:
        footer = _FOOTER.search(value)
        if footer and footer.start() > 200:
            value = value[:footer.start()]
    marker = re.search(r"Stellenbeschreibung\s", value)
    if marker and len(value) - marker.end() > 400:
        head = value[:marker.start()]
        facts = re.findall(r"(Arbeitsort\s+[^|]{2,60}?|Anstellungsart\s+\w+|Beginn\s+[\w. ]{2,20}?|Befristung\s+\w+)"
                           r"(?=\s+(?:Angebotsart|Anstellungsart|Befristung|Beginn|Berufsbezeichnung|Vormerken|$))", head)
        value = (" · ".join(" ".join(item.split()) for item in facts) + "\n\n" if facts else "") + value[marker.end():]
    for pattern in _BA_CHROME:
        value = re.sub(pattern, " ", value)
    value = re.sub(r"[ \t]+", " ", value)
    value = re.sub(r"\n\s*\n\s*(\n\s*)+", "\n\n", value)
    return value.strip()


def employer_words(text: str) -> int:
    """Words of real text: words of letters, not code or numbers."""
    return len(re.findall(r"\b[A-Za-zÄÖÜäöüß][a-zäöüß]{2,}\b", text))


def ad_text(folder: Path) -> tuple[str, str]:
    """(cleaned text, source). A pasted ad wins; then the brief's full text, its sections, the saved ad."""
    pasted = sorted((folder / IN).glob("ad_pasted*.txt"), key=lambda path: path.stat().st_mtime) if (folder / IN).is_dir() else []
    if pasted and pasted[-1].read_text(encoding="utf-8").strip():
        return clean_ad(pasted[-1].read_text(encoding="utf-8")), "pasted"
    try:
        brief = json.loads((folder / "letter_brief.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        brief = {}
    candidates = [("brief_full", str(brief.get("ad_text_full") or "")), ("brief", str(brief.get("ad_text") or ""))]
    saved = folder / "stellenanzeige.txt"
    if saved.is_file():
        candidates.append(("saved", saved.read_text(encoding="utf-8", errors="replace")))
    best = ("", "")
    for source, raw in candidates:
        cleaned = clean_ad(raw)
        if employer_words(cleaned) > employer_words(best[0]):
            best = (cleaned, source)
    return best


# ------------------------------------------------------------------------------------------------------ the inputs


def _yaml(path: Path) -> Any:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        return {}



def anlagen_names(config, ad_text: str = "") -> list[str]:
    """The documents of the letter's "Anlagen:" line after "Lebenslauf", from the one attachment index: with the typed
    index (Farzad, 2026-12-13) the labels of the person's confirmed files (the restricted one only when the ad asks
    for it); with the older page index its categories."""
    from . import attachtypes
    try:
        index = _yaml(Path(config.attachment_index_path))
    except Exception:  # noqa: BLE001 - no index: no documents in the line
        return []
    if attachtypes.typed(index):
        return attachtypes.labels(index, ad_text)
    kinds = {"certificates": "Zeugnisse", "references": "Arbeitszeugnisse"}
    return sorted({kinds[item.get("category")] for item in index.get("documents") or [] if item.get("category") in kinds})

def prepare(folder: Path, config, note: str = "", run: Path | None = None) -> dict[str, Any]:
    """Write <run>/input.md for one package and return the brief. Raises WriterProblem("needs_ad") without ad text."""
    from . import letterhead
    folder = Path(folder)
    manifest = json.loads((folder / "application.json").read_text(encoding="utf-8-sig"))
    text, source = ad_text(folder)
    if employer_words(text) < 60:
        raise WriterProblem("needs_ad", "The ad's text could not be read (only the job board's page was saved). "
                                        "Open the ad, copy its text and paste it here; then the letter is written.")
    work = run or new_run(folder)
    docs = Path(config.job_documents_dir).resolve()
    profile = _yaml(Path(config.applicant_profile_path))
    from .profilecheck import salary_confirmed
    if not salary_confirmed(docs):
        profile.pop("salary", None)
    family = str(manifest.get("primary_cv_family") or "")[:3] or "B01"
    selection = Path(config.cv_selection_dir) / f"{family}.yaml"
    example = docs.parent / "workspace" / "letters" / "out" / f"Anschreiben_Vorlage_{family}.md"
    if example.is_file():
        example_text = example.read_text(encoding="utf-8")
    else:
        bank = _yaml(docs / "anschreiben_bausteine.yaml")
        example_text = "\n\n".join(str(item) for item in bank.get(family) or [])
    person = letterhead.contact(text)
    postal = letterhead.address(text)
    keep = ("salutation", "academic_title", "first_name", "last_name", "email", "phone", "street", "house_number",
            "postal_code", "city", "country", "german_level", "english_level", "language_statement_de", "start_date",
            "salary", "relocation", "travel_willingness", "driving_licence", "work_authorisation_text")
    attachments = anlagen_names(config, text)
    brief = {
        "job": {"title": str(manifest.get("title") or ""), "employer": str(manifest.get("employer") or ""),
                "location": str(manifest.get("location") or ""), "url": str(manifest.get("url") or ""),
                "contact_in_ad": person.line() if person else "", "address_in_ad": list(postal) if postal else [],
                "ad_source": source},
        "profile": {key: profile.get(key, "") for key in keep if str(profile.get(key, "") or "").strip()},
        "family": {"code": family, "name": str(manifest.get("primary_cv_family") or "")},
        "documents_for_anlagen": attachments,
        "note_from_person": note.strip(),
        # She chose this job herself (Manual job links, or "Prepare anyway"): never a knock-out stop (item 6).
        "chosen_by_person": str(manifest.get("board") or "").casefold() == "manual" or bool(manifest.get("fit_override")),
        # A staffing agency placing her with a client (HQ 14 Dec): the work is "bei Ihrem Kunden", never "bei Ihnen".
        "staffing_agency": bool(manifest.get("staffing_agency")),
        "today": date.today().strftime("%d.%m.%Y"),
        # HQ 14 Dec 14:30 (item 6): the app computes years and whether a degree is finished; the writer never does.
        **time_facts(_yaml(Path(config.cv_data_path)), date.today()),
    }
    facts = _read(Path(config.evidence_path) if getattr(config, "evidence_path", None) else docs / "nachweise.yaml")
    try:   # HQ review P2.9: the writer picks only documented, confirmed and transferable library items
        from .library import writer_items
        library = [f"- {item['station']}: {item['text']} ({item['state']}" + (f", {item['scope']}" if item.get('scope') else "")
                   + ")" for item in writer_items(docs) if item["state"] in {"confirmed", "transferable"}][:40]
    except Exception:  # noqa: BLE001 - without the library the files alone
        library = []
    brief["fixed_file"] = str(write_fixed(fixed_dir(config), facts, _read(Path(config.cv_data_path)),
                                          not_hers(docs / "profile_answers.yaml"), library))
    # The requirement table (HQ 14 Dec, priority B): every term of the ad and whether her files back it, made before
    # writing; it goes to the writer (job.md section 7) and becomes keywords.json.
    from . import reqtable
    table = reqtable.build(folder, config)
    from .enrichment import relevant_station_answers
    confirmed = relevant_station_answers(config, table)
    if confirmed:
        from .cvdata import stations
        known = stations(_yaml(Path(config.cv_data_path)))
        brief["confirmed_experience"] = [
            {"id": item["id"], "station": item["station"], "employer": known[item["station"]].get("employer", ""),
             "statement": item["statement"]} for item in confirmed if item["station"] in known
        ]
    write_json(work / "table.json", table)
    write_job(work, brief, text, _read(selection), example_text, reqtable.section(table))
    return brief


def _month_of(value: object) -> tuple[int, int] | None:
    found = re.search(r"(?:(\d{1,2})[./-])?(\d{4})", str(value or ""))
    if not found:
        return None
    return int(found.group(2)), int(found.group(1) or 1)


def time_facts(cv: Mapping[str, Any], today: date) -> dict[str, Any]:
    """Her experience (jobfilter.experience: every calendar month once, rounded down to half years; HQ 15 Dec, item 9)
    and each degree finished or not by today."""
    from .experience import experience
    now = (today.year, today.month)
    found = experience(cv.get("work") or [], today)
    degrees = []
    for item in cv.get("education") or []:
        if not isinstance(item, Mapping):
            continue
        end = _month_of(item.get("end"))
        finished = bool(end) and end <= now and not item.get("current")
        status = "abgeschlossen" if finished else "laufend" if item.get("current") or end else "unbekannt"
        degrees.append({"degree": f"{item.get('degree') or ''} {item.get('field') or ''}".strip(),
                        "status": status,
                        "end": str(item.get("end") or "")})
    return {"experience_years": {"total": found["total"], "stations": [
                {key: item[key] for key in ("station", "employer", "years")} for item in found["stations"]],
                                 "note": found["note"], "warnings": found["warnings"]}, "degrees": degrees}


def _read(path: Path) -> str:
    try:
        return Path(path).read_text(encoding="utf-8")
    except OSError:
        return ""


def fixed_dir(config) -> Path:
    return Path(config.job_documents_dir).resolve().parent / "out" / FIXED_DIR


def not_hers(path: Path) -> list[str]:
    """Topics she answered "no" to in the profile interview (tools/profile_questions.py)."""
    answers = _yaml(Path(path)).get("answers") or []
    return sorted({term for item in answers if item.get("answer") == "no" for term in item.get("terms") or [item.get("topic")]
                   if term})


def write_fixed(folder: Path, facts: str, cv_data: str, no: Sequence[str] = (), library: Sequence[str] = ()) -> Path:
    """The part of every session that is the same for all her jobs: the instructions, her facts, her CV data. Its
    name carries its content's fingerprint, so it is written once and a changed fact gives a new file."""
    import hashlib
    skill = re.sub(r"\A---.*?---\s*", "", _read(SKILL_FILE), flags=re.S)   # the frontmatter is for the skill list only
    text = "\n\n".join([
        skill.strip(),
        "# Feste Eingaben (gleich f\u00fcr alle Stellen)",
        "## 1. Fakten (nachweise.yaml)\n\n```yaml\n" + facts.strip() + "\n```",
        "## 2. Lebenslauf-Daten (lebenslauf_daten.yaml)\n\n```yaml\n" + cv_data.strip() + "\n```",
        *(["## Nicht ihre Erfahrung (ihre Antwort im Profilinterview: nein; nur als etwas, das sie lernen will)\n\n"
           + "\n".join(f"- {term}" for term in no)] if no else []),
        *(["## Erfahrungsbibliothek (zusätzlich nur diese Einträge: bestätigt mit ihrem Umfang, oder übertragbar "
           "als übertragbare Erfahrung)\n\n" + "\n".join(library)] if library else []),
    ]) + "\n"
    path = Path(folder) / f"fixed_{hashlib.sha256(text.encode('utf-8')).hexdigest()[:12]}.md"
    if not path.is_file():
        write_text(path, text)
    return path


def _job_brief(work: Path) -> str:
    """The brief of job.md (its JSON block), as text."""
    text = _read(Path(work) / "job.md")
    match = re.search(r"## 3\. Brief\n\n```json\n(.*?)\n```", text, re.S)
    return match.group(1) if match else "{}"


def write_job(work: Path, brief: Mapping[str, Any], ad: str, cv_family: str, example: str, table: str = "") -> Path:
    """This job's own data, read after the fixed file."""
    sections = [
        "# Diese Stelle",
        "## 3. Brief\n\n```json\n" + json.dumps(brief, ensure_ascii=False, indent=1) + "\n```",
        "## 4. Stellenanzeige\n\n" + ad.strip(),
        "## 5. Lebenslauf dieser Familie (cv_family.yaml)\n\n```yaml\n" + cv_family.strip() + "\n```",
        "## 6. Beispielbrief\n\n" + (example.strip() or "(keiner)"),
    ]
    if table:
        sections.append(table)
    return write_text(work / "job.md", "\n\n".join(sections) + "\n")


OPEN_POINTS = "Open points.md"
_QUESTIONS_HEADING = "## Questions from Claude's letters"


def add_open_points(root: Path, manifest: Mapping[str, Any], questions: Sequence[str]) -> int:
    """Claude's questions go into "Open points.md" in the person's folder, one line each, so her setup chat can pick
    them up (HQ, 2026-12-12). A question already listed is not added again. Returns the number of new lines."""
    path = Path(root) / OPEN_POINTS
    text = _read(path)
    known = text.casefold()
    job = f"{manifest.get('employer') or ''}, {manifest.get('title') or ''}".strip(", ")
    today = date.today().isoformat()
    lines = [f"- {today} ({job}): {' '.join(str(item).split())}" for item in questions
             if str(item).strip() and " ".join(str(item).split()).casefold() not in known]
    if not lines:
        return 0
    if _QUESTIONS_HEADING not in text:
        text = text.rstrip() + ("\n\n" if text.strip() else "") + _QUESTIONS_HEADING + "\n\n"
    _io(lambda: path.write_text(text.rstrip("\n") + "\n" + "\n".join(lines) + "\n", encoding="utf-8"))
    return len(lines)


# ------------------------------------------------------------------------------------------------------ the session


def help_text(executable: str, runner: Callable[..., Any] = subprocess.run) -> str:
    if executable not in _help_cache:
        from .claude_writer import NO_WINDOW
        try:
            done = runner([executable, "--help"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=60, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
            _help_cache[executable] = str(getattr(done, "stdout", "") or "") + str(getattr(done, "stderr", "") or "")
        except (OSError, subprocess.SubprocessError):
            _help_cache[executable] = ""
    return _help_cache[executable]


def missing_flags(executable: str, runner: Callable[..., Any] = subprocess.run) -> list[str]:
    """The options of FLAGS that this Claude Code's --help does not list (an older version)."""
    text = help_text(executable, runner)
    return [flag for flag in FLAGS if not re.search(rf"(?<![\w-]){re.escape(flag)}(?![\w-])", text)]


def command(executable: str, fixed: Path | None = None, *, model: str = "sonnet", effort: str = "medium",
            reply: bool = False) -> list[str]:
    """The session runs in the job's working folder (writer_runs/run_<time>): only Read, Glob, Grep and Write; it
    writes only there; it reads only there and in the fixed folder (--restricted confines the file tools to the
    working directories and removes the tools that run code or fetch the web); no MCP servers, skills, settings
    files or saved session; anything else is denied without a prompt (--permission-mode dontAsk,
    --permission-prompts none). Thinking stays on (no --thinking flag)."""
    extra = ["--add-dir", str(Path(fixed).resolve().parent)] if fixed else []
    # reply: no tool at all (--tools ""); the four files come back in the answer's text (HQ 14 Dec, one request).
    tools = ["--tools", ""] if reply else ["--tools", TOOLS, "--allowedTools", *allowed()]
    return [executable, "-p", "--model", model, "--effort", effort, *tools,
            "--permission-mode", "dontAsk", "--permission-prompts", "none", "--restricted", *extra,
            "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence", "--output-format", "json"]


def ready(runner: Callable[..., Any] = subprocess.run) -> str:
    """The claude executable when Writer B can run: installed, signed in with the plan (no key), and new enough to
    know every option of the session. Token-free. Raises WriterProblem("unavailable")."""
    from .claude_writer import TERMINAL, check_plan, find_claude, ClaudeUnavailable
    executable = find_claude()
    if not executable:
        raise WriterProblem("unavailable", "Claude Code is not installed on this computer.")
    try:
        check_plan(runner)
    except ClaudeUnavailable as error:
        raise WriterProblem("unavailable", str(error)) from error
    missing = missing_flags(executable, runner)
    if missing:
        raise WriterProblem("unavailable", "This Claude Code is too old for Writer B (missing " + ", ".join(missing)
                            + f"). Update it: in {TERMINAL} run: claude update")
    return executable


def workdir(config) -> Path:
    """The one working folder of every writer session (HQ, 2026-12-12: the cache did not hold while each job had its
    own folder). Outside OneDrive and outside any git folder, so Claude Code starts every session alike."""
    chosen = str(getattr(config, "writer_workdir", "") or "").strip()
    if chosen:
        return Path(chosen).expanduser()
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "JobAppAuto" / "writer_work"


class _WorkLock:
    """One writer session at a time in the shared working folder."""

    def __init__(self, folder: Path, wait: float, stale: float) -> None:
        self.path, self.wait, self.stale = folder / ".session.lock", wait, stale

    def __enter__(self):
        deadline = time.monotonic() + self.wait
        while True:
            try:
                handle = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(handle, str(os.getpid()).encode())
                os.close(handle)
                return self
            except FileExistsError:
                try:
                    if time.time() - self.path.stat().st_mtime > self.stale:
                        self.path.unlink()
                        continue
                except OSError:
                    pass
                if time.monotonic() > deadline:
                    raise WriterProblem("failed", "Another letter is being written; this one waited too long.")
                time.sleep(1.0)

    def __exit__(self, *args):
        try:
            self.path.unlink()
        except OSError:
            pass


CACHED_PROMPT = ("Deine Anweisungen, ihre Fakten und Lebenslaufdaten stehen oben in deinen Anweisungen (fixed.md). "
                 "Diese Stelle (job.md) steht unten. Lies keine Datei. Schreibe die fünf Dateien in einem Schritt in "
                 "deinen Arbeitsordner und antworte zum Schluss mit einer Zeile.\n\n# job.md\n\n")
# HQ 14 Dec (tokens): the four files come back in the one reply, with no tools. With Write calls every session made a
# second request that re-read the whole context and stored the first answer again (about 20,000 cache reads and 6,000
# new tokens per session); one reply is one request.
REPLY_PROMPT = ("Deine Anweisungen, ihre Fakten und Lebenslaufdaten stehen oben in deinen Anweisungen (fixed.md). "
                "Diese Stelle (job.md) steht unten. Du hast keine Werkzeuge: gib die fünf Dateien in deiner einen Antwort "
                "aus, jede als Zeile \"=== <name> ===\" und darunter ihr JSON (letter.json, cv_changes.json, "
                "keywords.json, notes.json, answers.json), sonst nichts. Bei einem Abbruch antworte nur mit \"stopped: <Grund>\"."
                "\n\n# job.md\n\n")
REPLY_OPTION = "reply"   # remembered in refused_options.json when this Claude Code cannot answer without tools
WORK_PROMPT = ("Lies zuerst fixed.md in deinem Arbeitsordner ganz (Anweisungen, ihre Fakten und Lebenslaufdaten), dann "
               "job.md (diese Stelle). Befolge die Anweisungen genau. Lies keine andere Datei. Schreibe die fünf Dateien "
               "in einem Schritt in deinen Arbeitsordner und antworte zum Schluss mit einer Zeile.")


def _her_folder(config) -> Path:
    return Path(config.job_documents_dir).resolve().parent


def log_session(config, folder: Path, record: Mapping[str, Any], *, attempt: int, ok: bool, error: str = "") -> None:
    """Every Claude session of a letter, also a failed or second one (HQ's real run: they were missing)."""
    try:
        application_id = str(json.loads((Path(folder) / "application.json").read_text(encoding="utf-8-sig")).get("application_id") or "")
    except (OSError, ValueError):
        application_id = Path(folder).name.split("_")[0]
    usage = record.get("usage") or {}
    line = {"kind": "session", "time": time.strftime("%Y-%m-%dT%H:%M:%S"), "application_id": application_id,
            "attempt": attempt, "ok": ok, "error": error[:200], "seconds": record.get("seconds"), "usage": usage,
            "tokens": sum(int(usage.get(key) or 0) for key in ("input_tokens", "output_tokens", "cache_creation_input_tokens")),
            "cache_writes": int(usage.get("cache_creation_input_tokens") or 0),
            "cache_reads": int(usage.get("cache_read_input_tokens") or 0), "cost_usd": record.get("cost_usd"),
            "turns": record.get("turns"), "model": record.get("model"), "effort": record.get("effort"),
            "cached_prompt": record.get("cached_prompt"), "fixed_sha": record.get("fixed_sha"),
            "help_offers": record.get("help_offers"), "sent_options": record.get("sent_options"),
            "refused_options": record.get("refused_options"), "claude_version": record.get("claude_version"),
            "prompt_head": str(record.get("prompt_head") or "")[:300]}
    try:
        from .safeio import append_jsonl
        append_jsonl(_her_folder(config) / "out" / "writer_usage.jsonl", line)
    except Exception:  # noqa: BLE001 - the log never stops a letter
        pass


# HQ 14 Dec 14:30 (item 8): every writer call goes through run_session; the provider is a setting. Claude Code (the
# person's own sign-in) is the only provider; there is no API key code.
PROVIDERS = ("claude-code",)


def run_session(folder: Path, config, runner: Callable[..., Any] = subprocess.run, executable: str = "",
                run: Path | None = None, attempt: int = 1, extra: str = "",
                record_name: str = "run.json", answer_json: bool = False) -> dict[str, Any]:
    """One writer session with the configured provider (``writer_provider``, default claude-code)."""
    provider = str(getattr(config, "writer_provider", "claude-code") or "claude-code")
    if provider not in PROVIDERS:
        raise WriterProblem("unavailable", f"Writer provider {provider!r} is not available; the only one is claude-code.")
    return _claude_code_session(folder, config, runner, executable, run, attempt, extra, record_name, answer_json)


def _claude_code_session(folder: Path, config, runner: Callable[..., Any] = subprocess.run, executable: str = "",
                run: Path | None = None, attempt: int = 1, extra: str = "",
                record_name: str = "run.json", answer_json: bool = False) -> dict[str, Any]:
    """One Claude Code session in the shared working folder; its four files are then copied into the job's run
    folder ``run``. Returns {seconds, usage, ...}."""
    from .claude_writer import NO_WINDOW, TERMINAL, _plan_env
    executable = executable or ready(runner)
    out = run or new_run(folder)
    try:
        fixed = Path(json.loads(_job_brief(out))["fixed_file"])
    except (KeyError, TypeError, ValueError):
        fixed = None
    work = workdir(config)
    work.mkdir(parents=True, exist_ok=True)
    have = help_text(executable, runner)
    offered = {flag: bool(re.search(rf"(?<![\w-]){re.escape(flag)}(?![\w-])", have)) for flag in CACHE_FLAGS}
    refused = _refused_options(work)
    sent = [flag for flag in CACHE_FLAGS if flag not in refused]
    cached = "--append-system-prompt-file" in sent
    reply = bool(cached and (answer_json or getattr(config, "writer_reply", True)) and REPLY_OPTION not in refused)
    argv = command(executable, None, model=str(getattr(config, "writer_model", "sonnet")),
                   effort=str(getattr(config, "writer_effort", "medium")), reply=reply)
    if cached:
        argv += ["--append-system-prompt-file", str(work / "fixed.md")]
    if "--exclude-dynamic-system-prompt-sections" in sent:
        argv += ["--exclude-dynamic-system-prompt-sections"]
    timeout = int(getattr(config, "writer_timeout", 600))
    record: dict[str, Any] = {"seconds": 0, "usage": {}, "model": getattr(config, "writer_model", "sonnet"),
                              "effort": getattr(config, "writer_effort", "medium"), "command": argv[1:],
                              "help_offers": offered, "sent_options": sent, "refused_options": sorted(refused),
                              "claude_version": claude_version(executable, runner)}
    with _WorkLock(work, wait=timeout * 2, stale=timeout + 120):
        for name in (*OUTPUT_FILES, "job.md"):
            try:
                (work / name).unlink()
            except OSError:
                pass
        fixed_text = _read(fixed) if fixed else ""
        if _read(work / "fixed.md") != fixed_text:
            write_text(work / "fixed.md", fixed_text)
        job_text = _read(out / "job.md")
        write_text(work / "job.md", job_text)
        head = REPLY_PROMPT if reply and not answer_json else CACHED_PROMPT
        if answer_json and cached:
            # The repair pass (HQ 14 Dec, measured): job.md is not read from the cache in a longer message, so it is
            # not sent again; the request carries the findings in the ad's words and the parts to change.
            prompt_text = REPAIR_HEAD + extra
        else:
            prompt_text = (head + job_text if cached else WORK_PROMPT) + extra
        record.update({"cached_prompt": cached, "reply": reply, "prompt_head": prompt_text[:300],
                       "fixed_sha": hashlib.sha256(fixed_text.encode("utf-8")).hexdigest()[:12]})
        started = time.perf_counter()
        try:
            done = runner(argv, input=prompt_text, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          cwd=str(work), env=_plan_env(thinking_off=False), timeout=timeout, creationflags=NO_WINDOW)
        except subprocess.TimeoutExpired as error:
            log_session(config, folder, record, attempt=attempt, ok=False, error="timeout")
            raise WriterProblem("failed", f"Claude did not finish within {timeout} seconds.") from error
        except OSError as error:
            raise WriterProblem("unavailable", f"Claude Code could not be started: {error}") from error
        for name in OUTPUT_FILES:
            if (work / name).is_file():
                write_text(out / name, _read(work / name))
    seconds = round(time.perf_counter() - started, 1)
    complaint = f"{getattr(done, 'stdout', '') or ''} {getattr(done, 'stderr', '') or ''}"
    if getattr(done, "returncode", 0):
        unknown = [flag for flag in sent if re.search(rf"unknown option[^\n]*{re.escape(flag)}", complaint, re.I)]
        if unknown:                      # refused before any request: no tokens; once more without it
            for flag in unknown:
                _refuse(work, flag)
            return run_session(folder, config, runner, executable, out, attempt, extra, record_name)
    raw = str(getattr(done, "stdout", "") or "").strip()
    try:
        answer = json.loads(raw)
    except ValueError:
        answer = {"is_error": True, "result": raw or str(getattr(done, "stderr", "") or "")}
    if not isinstance(answer, dict):
        answer = {"is_error": True, "result": raw}
    result = str(answer.get("result") or "")
    if answer_json:
        # The repair pass: the changed parts as one JSON object in the answer (merged by merge_repair).
        record["answer_text"] = result
    elif reply and not answer.get("is_error") and not getattr(done, "returncode", 0):
        found = files_from_reply(result)
        for name, text in found.items():
            write_text(out / name, text)
        record["reply_files"] = sorted(found)
        if found:
            result = "written"
        elif not result.strip().casefold().startswith("stopped"):
            # This Claude Code gave no files without tools: once more with the Write tool, and from then on.
            _refuse(work, REPLY_OPTION)
            record.update({"seconds": seconds, "usage": answer.get("usage") or {}, "turns": answer.get("num_turns"),
                           "result": result[:300]})
            log_session(config, folder, record, attempt=attempt, ok=False, error="no files in the reply")
            return run_session(folder, config, runner, executable, out, attempt, extra, record_name)
    record.update({"seconds": seconds, "usage": answer.get("usage") or {}, "cost_usd": answer.get("total_cost_usd"),
                   "turns": answer.get("num_turns"), "result": result[:300]})
    write_json(out / record_name, record)
    lowered = result.casefold()
    failed = bool(answer.get("is_error") or getattr(done, "returncode", 0))
    log_session(config, folder, record, attempt=attempt, ok=not failed and not lowered.startswith("stopped"),
                error=result[:200] if failed or lowered.startswith("stopped") else "")
    if failed:
        if any(word in lowered for word in ("log in", "login", "sign in", "authentication", "oauth")):
            raise WriterProblem("unavailable", f"Claude Code is signed out ({result[:120]}). In {TERMINAL} run: claude auth login")
        if "limit" in lowered:
            raise WriterProblem("limit", f"Your Claude plan's usage limit is reached: {result[:200]}")
        raise WriterProblem("failed", f"Claude Code stopped with an error: {result[:300] or 'no details'}")
    if lowered.startswith("stopped: knock-out") or lowered.startswith("stopped: knockout"):
        raise WriterProblem("knockout", result.split(":", 2)[-1].strip()[:300] or "the ad requires something she does not have")
    if lowered.startswith("stopped"):
        raise WriterProblem("needs_ad", f"Claude could not use the ad: {result[:200]}. Paste the ad's text.")
    return record


# ------------------------------------------------------------------------------------------------------ the outputs


_REPLY_HEAD = re.compile(r"^\s*(?:#+\s*)?={2,}\s*`?(letter|cv_changes|keywords|notes|answers)\.json`?\s*={2,}\s*$", re.M)


def files_from_reply(text: str) -> dict[str, str]:
    """The four files of an answer without tools: "=== letter.json ===" and its JSON, each (a ```json fence is
    allowed). A block that is not JSON is left out; letter.json missing means no files."""
    parts = _REPLY_HEAD.split(str(text or ""))
    found: dict[str, str] = {}
    for name, body in zip(parts[1::2], parts[2::2]):
        body = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", body.strip())
        try:
            value = json.loads(body)
        except ValueError:
            continue
        found[f"{name}.json"] = json.dumps(value, ensure_ascii=False, indent=1)
    return found if "letter.json" in found else {}


def read_outputs(out: Path) -> dict[str, Any]:
    out = Path(out)
    data: dict[str, Any] = {}
    for name in OUTPUT_FILES:
        path = out / name
        try:
            data[name[:-5]] = clean_text(json.loads(path.read_text(encoding="utf-8-sig")))
        except (OSError, ValueError) as error:
            if name == "letter.json":
                raise WriterProblem("failed", f"Claude did not write a readable {name} ({error}).") from error
            data[name[:-5]] = {}
    return data


def _words(value: str) -> set[str]:
    return {word for word in re.findall(r"[a-zäöüß0-9]{3,}", value.casefold()) if word not in {"gmbh", "und", "der", "die", "das", "mbh", "co"}}


def _title_core(title: str) -> str:
    from .claude_writer import GENDER_TAG
    return GENDER_TAG.sub("", str(title or "")).strip()


_TITLE_NOISE = [
    r"\bwir suchen\b(?:\s+(?:dich|sie|ab sofort|zum n(?:ä|ae)chstm(?:ö|oe)glichen zeitpunkt))*",
    r"\b\w+/(?:n|r|in|e)\b", r"\b\w+\*(?:n|r|in|e)\b", r"\b(?:eine?n?|einen/eine)\b",
    r"\b(?:motivierte?n?|engagierte?n?|erfahrene?n?|kommunikative?n?|talentierte?n?|qualifizierte?n?)\b",
    r"\bab sofort\b", r"\bin (?:voll|teil)zeit\b", r"\(\s*[mwdfx](?:\s*/\s*[mwdfx])+\s*\)", r"\(\s*all genders?\s*\)",
    r"\bzur verst(?:ä|ae)rkung unseres teams\b", r"\bals\b", r"\bf(?:ü|ue)r\b\s*$",
]


def clean_title(title: str) -> str:
    """The job as a title: "Wir suchen eine/n motivierte/n Marketing Manager (m/w/d)" becomes "Marketing Manager"
    (HQ's real run, 2026-12-12)."""
    text = _title_core(str(title or ""))
    for pattern in _TITLE_NOISE:
        text = re.sub(pattern, " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+", " ", text).strip(" -,:;|/")
    return text or _title_core(str(title or "")).strip()

_ABBREVIATIONS = ("M.Sc.", "B.Sc.", "M.A.", "B.A.", "Dipl.", "z. B.", "z.B.", "u. a.", "u.a.", "d. h.", "d.h.", "bzw.", "ca.", "Nr.", "Dr.", "Prof.", "inkl.",
                  "etc.", "evtl.", "ggf.", "Str.", "usw.", "vgl.", "o. Ä.", "St.", "Co.", "Hr.", "Fr.", "Mio.", "Tsd.")


def sentences(text: str) -> list[str]:
    """German sentences of one paragraph; abbreviations, ordinal numbers and dates do not end a sentence."""
    value = str(text or "")
    for number, short in enumerate(_ABBREVIATIONS):
        value = value.replace(short, f"\x00{number}\x00")
    value = re.sub(r"(\d)\.(?=\s*\d|\s+[a-zäöüß]|\s+(?:Januar|Februar|März|April|Mai|Juni|Juli|August|September|"
                   r"Oktober|November|Dezember)\b)", "\\1\x01", value)     # 1. Januar, 01.01.2027
    parts = [part.strip() for part in re.split(r"(?<=[.!?])\s+(?=[A-ZÄÖÜ\[„\"])", value) if part.strip()]
    return [_restore(part) for part in parts]


def _restore(text: str) -> str:
    """The markers of sentences() back to the text (HQ 2026-12-13: a \\x01 reached the DOCX build)."""
    text = re.sub(r"\x00(\d+)\x00", lambda match: _ABBREVIATIONS[int(match.group(1))], text)
    return text.replace("\x01", ".")


_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffe\uffff]")


def clean_text(value: Any) -> Any:
    """Every string of a letter or CV change without control characters (a DOCX takes only XML characters)."""
    if isinstance(value, str):
        return _CONTROL.sub("", value)
    if isinstance(value, list):
        return [clean_text(item) for item in value]
    if isinstance(value, dict):
        return {key: clean_text(item) for key, item in value.items()}
    return value


def letter_words(letter: Mapping[str, Any]) -> int:
    return len(" ".join([*map(str, letter.get("paragraphs") or []), str(letter.get("closing") or "")]).split())


def normalise(letter: dict[str, Any]) -> list[str]:
    """Small fixes of form, each listed: an em dash becomes a comma (project rule), spaces are tidied."""
    fixes = []
    def fix(text: str) -> str:
        new = re.sub("\\s*\u2014\\s*", ", ", str(text or ""))
        new = re.sub(r"[ \t]+", " ", new).strip()
        if new != str(text or "").strip():
            fixes.append(text)
        return new
    letter["paragraphs"] = [fix(item) for item in letter.get("paragraphs") or [] if str(item or "").strip()]
    for key in ("subject", "greeting", "closing", "signoff"):
        letter[key] = fix(letter.get(key, ""))
    return fixes


ANSWER_KEYS = {"warum": "Warum möchten Sie bei uns arbeiten?", "qualifikation": "Was qualifiziert Sie für diese Stelle?"}


def check_answers(answers: Mapping[str, Any] | None, missing: Sequence[str] = ()) -> dict[str, Any]:
    """The form's free-text answers (HQ 14 Dec, C.9), checked like a letter paragraph: 60 to 120 words, no em dash, no
    word about the task, no placeholder, no term she lacks as experience. Returns {"answers": the ones that pass,
    "problems": [...]}; an answer that fails is not used (the question waits for her)."""
    from .quality import LEARN, overlap
    passed, problems = {}, []
    for key, question in ANSWER_KEYS.items():
        text = re.sub("\\s*\u2014\\s*", ", ", " ".join(str((answers or {}).get(key) or "").split()))
        if not text:
            continue
        count = len(text.split())
        why = []
        if not 60 <= count <= 120:
            why.append(f"{count} words, not 60 to 120")
        if META.search(text) or FIELD.search(text):
            why.append("a word about the task or a placeholder")
        claimed = [term for term in missing if any(overlap(term, sentence) >= 0.6 and not LEARN.search(sentence)
                                                   for sentence in sentences(text))]
        if claimed:
            why.append("names as experience what she lacks: " + ", ".join(claimed[:3]))
        if why:
            problems.append(f"{question}: {'; '.join(why)}")
        else:
            passed[key] = {"question": question, "answer": text, "source": "writer B from her files and the ad"}
    return {"answers": passed, "problems": problems}


def form_answers(folder: Path) -> dict[str, Any]:
    """The checked free-text answers of the package's current letter run, for the form session."""
    out = current_out(Path(folder))
    data = _json_file(out / "answers_checked.json") if out else None
    return dict((data or {}).get("answers") or {})


DEPARTMENTS = (r"Vertriebsinnendienst|Innendienst|Au(?:ß|ss)endienst|Customer Service|Kundenservice|Kundendienst|Vertrieb|"
               r"Einkauf|Logistik|Marketing|Buchhaltung|Personalwesen|Backoffice|Disposition")


def _applied_for(text: str) -> bool:
    """The sentence names the job she applies for (only there is "als <department>" wrong)."""
    return bool(re.search(r"\bbewerbe\b|\bBewerbung\b|\bStelle\b|\bPosition\b", text))


# After "Sehr geehrte ...," the letter goes on in lower case unless its first word is a noun (HQ, 2026-12-13: all five
# letters began with "Ich"). Only words that are never nouns are lowered; "Sie" and "Ihr..." (the polite form) stay.
NOT_NOUNS = frozenset("""
ich mit als seit da durch in im mein meine meinen meiner meinem nach bei gerne gern hiermit über auf für wie was
während nachdem vor von vom zum zur am an aus sehr besonders schon bereits gerade mehr viele die der das den dem des ein
eine einen einem einer zwei drei vier fünf sechs sieben acht neun zehn unter dank nun heute wenn weil dass ob um auch
so mich mir wir uns unser unsere zu als nicht nur bisher zuletzt derzeit aktuell momentan zurzeit damit dadurch
""".split())
CONTACT = re.compile(r"^(?:(Frau|Herrn?)\s+)?((?:(?:Dr\.|Prof\.)\s*)*)([A-ZÄÖÜ][\w-]+\s+)*?([A-ZÄÖÜ][\w'-]+)$")
GENERIC = re.compile(r"damen und herren|guten tag,|hallo", re.I)
NOT_A_NAME = frozenset("""team personal personalabteilung abteilung recruiting human resources bewerbermanagement service
hr talent acquisition gmbh personalwesen karriere jobs bewerbung bewerbungen kontakt""".split())


def greeting_for(contact: str) -> tuple[str, bool]:
    """(greeting, by_name_only) for a named contact person; ("", False) when the line names no person."""
    text = re.sub(r"\s+", " ", str(contact or "")).strip().rstrip(",")
    match = CONTACT.match(text)
    if not text or not match or len(text.split()) < 2 and not match.group(1):
        return "", False
    names = [word for word in text.split() if word not in {"Frau", "Herr", "Herrn"} and not word.endswith(".")]
    if not names or any(not re.fullmatch(r"[A-ZÄÖÜ][a-zäöüß']+(?:-[A-ZÄÖÜ][a-zäöüß']+)*", word) or word.casefold() in NOT_A_NAME for word in names):
        return "", False   # a company ("AB SE"), a department ("Personalabteilung"), or a line that is no person
    titles = re.sub(r"\s+", " ", match.group(2) or "").strip()
    surname = match.group(4)
    if match.group(1):
        title = f"{titles} " if titles else ""
        return (f"Sehr geehrte Frau {title}{surname}," if match.group(1) == "Frau"
                else f"Sehr geehrter Herr {title}{surname},"), False
    return f"Guten Tag {text},", True


def repair(letter: dict[str, Any], manifest: Mapping[str, Any]) -> list[str]:
    """Wording faults repaired in the text, each listed as an info note; none of them ends a job (HQ, 2026-12-12)."""
    fixes = []
    contact = str((letter.get("recipient") or {}).get("contact") or "")
    greeting = str(letter.get("greeting") or "")
    wanted_greeting, name_only = greeting_for(contact)
    if wanted_greeting and (not greeting or GENERIC.search(greeting)):
        letter["greeting"] = wanted_greeting
        fixes.append(f"Anrede an die genannte Person: \u201e{wanted_greeting}\u201c"
                     + (" (die Anzeige nennt nur den Namen, ohne Frau oder Herr)" if name_only else ""))
    paragraphs = [str(item) for item in letter.get("paragraphs") or []]
    if paragraphs and str(letter.get("greeting") or "").rstrip().endswith(","):
        first = re.match(r"\s*([A-ZÄÖÜ][a-zäöüß]*)\b", paragraphs[0])
        if first and first.group(1).casefold() in NOT_NOUNS and not GREETING.match(paragraphs[0].strip()):
            word = first.group(1)
            paragraphs[0] = paragraphs[0][:first.start(1)] + word[0].lower() + word[1:] + paragraphs[0][first.end(1):]
            letter["paragraphs"] = paragraphs
            fixes.append(f"Nach der Anrede klein: \u201e{word[0].lower() + word[1:]}\u201c")
    title = clean_title(str(manifest.get("title") or ""))
    subject = str(letter.get("subject") or "")
    wanted, have = _words(title), _words(subject)
    found = {word for word in wanted if any(other.startswith(word[:7]) or word.startswith(other[:7]) for other in have)}
    if not subject.startswith("Bewerbung") or (wanted and len(found) < max(1, len(wanted) // 2)):
        letter["subject"] = f"Bewerbung als {title}" if title else (subject or "Bewerbung")
        fixes.append(f"Betreff ersetzt: \u201e{letter['subject']}\u201c")
    # Only the department itself as the role: "als Marketing" (end, comma, "bei ..."), not "als Marketing Managerin".
    department = re.compile(rf"\bals ({DEPARTMENTS})(?=\s*(?:$|[,.;:!?)]|(?:bei|in|im|f(?:ü|ue)r|zu|zum|zur|und|an|ab)\b))")

    def role(text: str) -> str:
        new = department.sub(lambda match: "im " + match.group(1), text)
        if new != text:
            fixes.append(f"\u201eals {department.search(text).group(1)}\u201c als \u201eim ...\u201c geschrieben")
        return new

    letter["subject"] = role(str(letter.get("subject") or ""))
    paragraphs = [str(item) for item in letter.get("paragraphs") or []]
    for number, text in enumerate(paragraphs):
        parts = sentences(text)
        changed = [role(part) if _applied_for(part) else part for part in parts]
        new = " ".join(changed)
        bracket = re.compile(r"\s*\(\s*(?:\d{1,2}[./])?(\d{4})\s*[\u2013\-]\s*(?:\d{1,2}[./])?(\d{4}|heute)\s*\)")
        if bracket.search(new):
            new = bracket.sub(lambda match: f" von {match.group(1)} bis {match.group(2)}" if match.group(2) != "heute"
                              else f" seit {match.group(1)}", new)
            fixes.append(f"Absatz {number + 1}: Jahreszahlen in Klammern als Text geschrieben")
        if re.search(r"\bDeshalb bewerbe ich mich\b", new):
            new = re.sub(r"\bDeshalb bewerbe ich mich\b", "Ich bewerbe mich", new)
            fixes.append(f"Absatz {number + 1}: \u201eDeshalb bewerbe ich mich\u201c ersetzt")
        if len(sentences(new)) > 3:
            fixes.append(f"Absatz {number + 1} hat {len(sentences(new))} S\u00e4tze (h\u00f6chstens drei empfohlen)")
        paragraphs[number] = new
    letter["paragraphs"] = paragraphs
    return fixes


def hard_stops(letter: Mapping[str, Any], manifest: Mapping[str, Any]) -> list[str]:
    """Form only: one greeting, the right employer, about one page, no text about the task. A second session gets
    them as a note; what is still wrong after it becomes a note that holds the upload, never a FAILED job."""
    problems = []
    paragraphs = [str(item) for item in letter.get("paragraphs") or []]
    if not paragraphs:
        problems.append("the letter has no paragraphs")
    greeting = str(letter.get("greeting") or "")
    if not GREETING.search(greeting):
        problems.append("the greeting line is missing")
    for number, text in enumerate([*paragraphs, str(letter.get("closing") or "")], 1):
        if GREETING.search(text):
            problems.append(f"a second greeting stands in paragraph {number}")
    recipient = letter.get("recipient") or {}
    employer = str(manifest.get("employer") or "")
    company = str(recipient.get("company") or "")
    same_name = " ".join(employer.casefold().split()) in " ".join(company.casefold().split())   # "AB SE": short words
    if employer and not (_words(employer) & _words(company)) and not same_name:
        problems.append(f"the recipient is not the employer of the ad ({employer})")
    if letter_words(letter) > MAX_WORDS:
        problems.append(f"the letter has {letter_words(letter)} words and runs onto a second page (at most {MAX_WORDS})")
    for text in [str(letter.get("subject") or ""), greeting, *paragraphs, str(letter.get("closing") or "")]:
        found = META.search(text)
        if found:
            problems.append(f"text about the task: '{found.group(0)}'")
    return problems


def _anchor(letter: Mapping[str, Any], problem: str) -> str:
    """A sentence of the letter the person can find for a problem the program could not repair."""
    if "recipient" in problem:
        return str((letter.get("recipient") or {}).get("company") or letter.get("subject") or "Empf\u00e4nger")
    paragraphs = [str(item) for item in letter.get("paragraphs") or []]
    match = re.search(r"paragraph (\d+)", problem)
    if match and paragraphs and int(match.group(1)) <= len(paragraphs):
        return sentences(paragraphs[int(match.group(1)) - 1])[0]
    found = next((text for text in paragraphs if META.search(text)), "") if "task" in problem else ""
    return found or (sentences(paragraphs[0])[0] if paragraphs else str(letter.get("subject") or "Anschreiben"))


def open_fields(letter: Mapping[str, Any]) -> list[str]:
    text = " ".join([*map(str, letter.get("paragraphs") or []), str(letter.get("closing") or "")])
    return sorted({match.group(0) for match in FIELD.finditer(text)})


# ------------------------------------------------------------------------------------------------------ the letter


# Not a place for the address block (HQ 13 Dec late, 4a): "verschiedene Orte", a region, a state or "bundesweit".
NOT_A_PLACE = re.compile(
    r"verschiedene|mehrere|bundesweit|deutschlandweit|europaweit|weltweit|remote|home\s*-?office|mobil|hybrid|"
    r"region|landkreis|kreis\b|raum\b|umgebung|nähe|naehe|^\s*(?:deutschland|germany|baden-w(?:ü|ue)rttemberg|"
    r"bayern|brandenburg|hessen|mecklenburg-vorpommern|niedersachsen|nordrhein-westfalen|rheinland-pfalz|saarland|"
    r"sachsen(?:-anhalt)?|schleswig-holstein|th(?:ü|ue)ringen)\s*$", re.I)


def real_place(value: object) -> str:
    """The town of a recipient line, or "" when it is no real town ("verschiedene Orte", "Baden-Württemberg")."""
    text = " ".join(str(value or "").split()).strip(" ,;")
    if not text or NOT_A_PLACE.search(text):
        return ""
    # "74523 Schwäbisch Hall, Baden-Württemberg, Deutschland": the postcode and town only.
    first = text.split(",")[0].strip()
    return "" if NOT_A_PLACE.search(first) else first


def recipient_address(folder: Path, recipient: Mapping[str, Any], manifest: Mapping[str, Any]) -> tuple[str, str]:
    """(street, place) of the address block: the employer's street address from the ad when it is there, else the
    street the letter names; the place only when it is a real town, else nothing (HQ 13 Dec late, 4a)."""
    from . import letterhead
    try:
        ad = (Path(folder) / "stellenanzeige.txt").read_text(encoding="utf-8", errors="replace")
    except OSError:
        ad = ""
    postal = letterhead.address(ad)
    if postal:
        return postal[0], postal[1]
    street = str(recipient.get("street") or "").strip()
    place = real_place(recipient.get("city")) or real_place(manifest.get("location"))
    return (street if place else ""), place


def build_letter(folder: Path, config, letter: Mapping[str, Any], manifest: Mapping[str, Any],
                 generation_date: date | None = None) -> str:
    """The DOCX from the person's letter template (her letterhead, the recipient table, the date); returns its name."""
    letter = clean_text(dict(letter))
    from lxml import etree
    from . import applications as ap
    docs = Path(config.job_documents_dir)
    templates = sorted(docs.glob("Anschreiben*.docx"), key=lambda path: (len(path.stem), path.name.casefold()))
    if not templates:
        raise WriterProblem("form", "The letter template (Job App Docs/Anschreiben_<Name>.docx) is missing.")
    template = templates[0]
    stem = str(getattr(config, "applicant_file_stem", "") or "").strip() or template.stem.removeprefix("Anschreiben_")
    name = f"Anschreiben_{stem}_{ap._slug(str(manifest.get('employer') or ''), maximum=36)}.docx"
    target_path = Path(folder) / name
    output = Path(folder) / f".{name}.{os.getpid()}.tmp.docx"
    paragraphs = [str(item) for item in letter.get("paragraphs") or []]
    profile = _yaml(Path(config.applicant_profile_path))
    when = generation_date or date.today()
    with zipfile.ZipFile(template, "r") as source:
        root = etree.fromstring(source.read("word/document.xml"))
        body = root.find("w:body", namespaces=ap.NS)
        items = body.findall("w:p", namespaces=ap.NS)
        subject = ap._find_paragraph(items, lambda value: "Bewerbung als" in value, "subject")
        greeting = ap._find_paragraph(items, lambda value: value.startswith("Sehr geehrt"), "greeting")
        closing = ap._find_paragraph(items, lambda value: value.startswith("Aktuell bin ich")
                                     or value.startswith("Einen möglichen Starttermin"), "closing")
        start, end = items.index(greeting), items.index(closing)
        slots = [item for item in items[start + 1:end] if ap._paragraph_text(item).strip()]
        if not slots:
            raise WriterProblem("form", "The letter template has no paragraph slots between greeting and closing.")
        ap._set_paragraph_text(subject, str(letter.get("subject") or ""))
        ap._set_paragraph_text(greeting, str(letter.get("greeting") or "Sehr geehrte Damen und Herren,"))
        for number, text in enumerate(paragraphs):
            if number < len(slots):
                ap._set_paragraph_text(slots[number], text)
            else:
                new = __import__("copy").deepcopy(slots[-1])
                slots[-1].addnext(new)
                slots.append(new)
                ap._set_paragraph_text(new, text)
        for extra in slots[len(paragraphs):]:
            body.remove(extra)
        ap._set_paragraph_text(closing, str(letter.get("closing") or ""))
        signoff = str(letter.get("signoff") or "").strip()
        if signoff:
            for item in body.findall("w:p", namespaces=ap.NS):
                if ap._paragraph_text(item).strip().startswith("Mit freundlichen"):
                    ap._set_paragraph_text(item, signoff)
                    break
        recipient = letter.get("recipient") or {}
        street, town = recipient_address(folder, recipient, manifest)
        extra = [str(recipient.get("contact") or "").strip(), street]
        ap._set_recipient_and_date(body, str(recipient.get("company") or manifest.get("employer") or ""),
                                   town, when, [line for line in extra if line])
        city = str(profile.get("city") or "").strip()
        if city:
            for item in body.xpath("./w:tbl[1]/w:tr[1]/w:tc//w:p", namespaces=ap.NS):
                text = ap._paragraph_text(item)
                if re.fullmatch(r"\s*\d{2}\.\d{2}\.\d{4}\s*", text):
                    ap._set_paragraph_text(item, f"{city}, {text.strip()}")
                    break
        # The line comes from the attachment index, not from the model (Farzad, 2026-12-13): the CV and the labels of
        # the person's confirmed files.
        ad = ""
        for name in ("stellenanzeige.txt",):
            try:
                ad = (folder / name).read_text(encoding="utf-8")
            except OSError:
                pass
        names = ["Lebenslauf", *anlagen_names(config, ad)] if anlagen_names(config, ad) else \
            [str(item) for item in letter.get("attachments") or [] if str(item).strip()]
        if names:
            ap._add_attachments_line(body, "Anlagen: " + ", ".join(names))
        patched = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
        with zipfile.ZipFile(output, "w") as target:
            for info in source.infolist():
                target.writestr(info, patched if info.filename == "word/document.xml" else source.read(info.filename))
    final = place(output, target_path)
    previous = str(manifest.get("cover_letter") or "")
    if previous and previous != final.name and previous.startswith("Anschreiben"):
        try:
            (Path(folder) / previous).unlink()    # an earlier letter under another name, best effort
        except OSError:
            pass
    hook = {"intro": paragraphs[0] if paragraphs else "", "company_paragraph": " ".join(paragraphs[1:]),
            "source": "agent", "letter_reason": ""}
    write_json(Path(folder) / "hook.json", hook)
    return final.name


# ------------------------------------------------------------------------------------------------------ the CV


def _pdf_converter(config):
    """The export's PDF engine (Word on her PC), to measure the CV's pages; None in tests and without Word."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return None
    from .officepdf import convert_to_pdf
    engine = str(getattr(config, "pdf_engine", "auto") or "auto")
    return lambda pairs: convert_to_pdf(pairs, engine=engine)


def _apply_traced(changes: Mapping[str, Any], selection: dict, cv_data: Mapping[str, Any], config,
                  stations: Mapping[str, dict], known: Mapping[str, Any], applied: list, skipped: list,
                  *, ad_title: str = "") -> list[dict]:
    """The CV in the ad's words (HQ's CV review, 2026-12-13): headline, profile, bullets and skills, each statement
    with the lines of her files it comes from; a statement that does not trace to them (jobfilter/cvtrace.py) keeps
    her own line. Returns the trace of every new statement."""
    from . import cvtrace
    docs = Path(config.job_documents_dir)
    facts = _yaml(Path(config.evidence_path)) if getattr(config, "evidence_path", None) else _yaml(docs / "nachweise.yaml")
    her = cvtrace.sources(selection, cv_data, facts if isinstance(facts, Mapping) else {},
                          not_hers(docs / "profile_answers.yaml"))
    trace: list[dict] = []

    def traced(where: str, text: str, cited, station: str = "") -> bool:
        why = cvtrace.check(text, cited, her, station=station)
        if where == "headline":
            problem = cvtrace.headline_problem(text, her, ad_title=ad_title)
            if problem:
                why.append(problem)
        trace.append({"where": where, "text": text, "from": [str(item) for item in cited or []], "ok": not why, "why": why})
        if why:
            skipped.append(f"{where}: kept her own line, because the new one {'; '.join(why)}")
        return not why

    headline = changes.get("headline")
    if isinstance(headline, Mapping) and str(headline.get("text") or "").strip():
        text = " ".join(str(headline["text"]).split())
        if traced("headline", text, headline.get("from")):
            selection.setdefault("header", {})["headline"] = text
            applied.append({"kind": "headline", "where": "headline", "text": text})
    header = selection.setdefault("header", {})
    if not header.get("headline"):
        # Fix of 2026-12-17: her family CV's own headline stays; without one, at most three of her competencies, first
        # those Claude named for this job (before: every station title and competency in one line of 270 characters).
        wanted = headline if isinstance(headline, Mapping) else {}
        parts = [part for part in re.split(r"\s*[·|•]\s*", " ".join(str(wanted.get("text") or "").split()))
                 if part and not cvtrace.headline_problem(part, her, ad_title=ad_title)]
        cited = [str(name).split(":", 1)[1].strip() for name in wanted.get("from") or [] if str(name).startswith("competency:")]
        parts = [name for name in cited if name in her.competency_names] + parts
        parts = list(dict.fromkeys(parts or her.competency_names))[:3]
        header["headline"] = " · ".join(parts) or "Berufliches Profil"
    new_profile = changes.get("profile")
    if isinstance(new_profile, Mapping):
        text, cited = " ".join(str(new_profile.get("text") or "").split()), new_profile.get("from")
    else:   # the older form: a text alone is checked against all her lines
        text, cited = " ".join(str(new_profile or "").split()), list(her.lines)
    if text and text != " ".join(str(selection.get("profile") or "").split()):
        if not cvtrace.check(text, cited, her):
            traced("profile", text, cited)
            selection["profile"] = text
            applied.append({"kind": "profile", "where": "profile", "text": text})
        else:
            # One sentence that does not trace no longer costs the whole profile (HQ 14 Dec: a job kept her standard
            # profile because one sentence claimed an equivalence): the sentences that trace stay, in their order.
            parts = sentences(text)
            kept = [part for part in parts if not cvtrace.check(part, cited, her)]
            dropped = [part for part in parts if part not in kept]
            if kept and len(" ".join(kept).split()) >= 12:
                joined = " ".join(kept)
                trace.append({"where": "profile", "text": joined, "from": [str(item) for item in cited or []],
                              "ok": True, "why": [], "dropped": dropped})
                selection["profile"] = joined
                applied.append({"kind": "profile", "where": "profile", "text": joined})
                for part in dropped:
                    skipped.append(f"profile: left out one sentence ({'; '.join(cvtrace.check(part, cited, her))}): {part}")
            else:
                traced("profile", text, cited)
    for station_id, items in dict(changes.get("stations") or {}).items():
        item = stations.get(str(station_id))
        if not item or not isinstance(items, list):
            skipped.append(f"bullets of {station_id}: no such station")
            continue
        own = list(item.get("bullets") if item.get("bullets") is not None else known[str(station_id)].get("description") or [])
        lines: list[str] = []
        used: set[int] = set()
        for entry in items:
            if not isinstance(entry, Mapping):
                continue
            text = " ".join(str(entry.get("text") or "").split())
            cited = [str(name) for name in entry.get("from") or []]
            if text and traced(f"{station_id}", text, cited, station=str(station_id)):
                lines.append(text)
                used |= {int(match.group(1)) for name in cited
                         for match in [re.fullmatch(rf"{re.escape(str(station_id))}:(\d+)", name)] if match}
                continue
            for name in cited:    # her own line instead
                match = re.fullmatch(rf"{re.escape(str(station_id))}:(\d+)", name)
                if match and int(match.group(1)) < len(own) and own[int(match.group(1))] not in lines:
                    lines.append(own[int(match.group(1))])
                    break
        # A line with a result (a number: "rund 30 % Marktanteil") is never dropped (HQ's rerun, 2026-12-13: the
        # writer left out her strongest result in both jobs); it goes after the reworded lines.
        lines += [line for number, line in enumerate(own) if number not in used and line not in lines
                  and re.search(r"\d", re.sub(r"\(\d{4}\s*[\u2013-]\s*\d{4}\)|\b(?:19|20)\d{2}\b", "", str(line)))]
        if lines and lines != own:
            item["bullets"] = lines
            applied.append({"kind": "bullets", "where": str(station_id), "text": f"{len(lines)} lines in the ad's words"})
    skills = [entry for entry in changes.get("skills") or [] if isinstance(entry, Mapping) and entry.get("name")]
    kept = []
    # Languages have their own section: not again in the skills block.
    skills = [entry for entry in skills if str(entry["name"]).strip().casefold() not in {"sprachen", "sprachkenntnisse", "languages"}]
    for entry in skills[:6]:
        name, details = " ".join(str(entry["name"]).split()), " ".join(str(entry.get("details") or "").split())
        if traced("skills", f"{name}: {details}".rstrip(": "), entry.get("from")):
            kept.append({"name": name, "details": details})
    if kept:
        selection["competencies"] = kept
        applied.append({"kind": "skills", "where": "competencies", "text": ", ".join(item["name"] for item in kept)})
    return trace


def apply_cv(folder: Path, config, changes: Mapping[str, Any], manifest: Mapping[str, Any],
             out: Path | None = None) -> dict[str, Any]:
    """Her family CV in this ad's words: order, wording, headline, profile, bullets and skills, each new statement
    traced to a line of her files (_apply_traced). Builds the package's CV DOCX."""
    changes = clean_text(dict(changes))
    from . import cvbuild
    from .cvdata import load_cv_data
    family = str(manifest.get("primary_cv_family") or "")[:3] or "B01"
    profile = _yaml(Path(config.applicant_profile_path))
    bank = _yaml(Path(config.answer_bank_path))
    tier2 = [str(item) for item in bank.get("tier2_skills") or []] if isinstance(bank, Mapping) else []
    cv_data = load_cv_data(config.cv_data_path, tier2_skills=tier2, profile=profile)
    path = Path(config.cv_selection_dir) / f"{family}.yaml"
    selection = cvbuild.load_selection(path, cv_data)
    applied, skipped = [], []
    stations = {str(item.get("id")): item for item in selection.get("stations") or []}
    known = __import__("jobfilter.cvdata", fromlist=["stations"]).stations(cv_data)
    for station_id, order in dict(changes.get("bullet_order") or {}).items():
        item = stations.get(str(station_id))
        if not item:
            skipped.append(f"order of {station_id}: no such station")
            continue
        lines = list(item.get("bullets") if item.get("bullets") is not None else known[str(station_id)].get("description") or [])
        try:
            order = [int(index) for index in order]
        except (TypeError, ValueError):
            skipped.append(f"order of {station_id}: not a list of numbers")
            continue
        if sorted(order) != list(range(len(lines))):
            skipped.append(f"order of {station_id}: must name each of its {len(lines)} lines once")
            continue
        if order != list(range(len(lines))):
            item["bullets"] = [lines[index] for index in order]
            applied.append({"kind": "order", "where": station_id, "text": f"lines in the order {order}"})
    wanted = [str(name).casefold() for name in changes.get("competency_order") or []]
    competencies = list(selection.get("competencies") or [])
    if wanted and competencies:
        ranked = sorted(competencies, key=lambda item: wanted.index(str(item.get("name")).casefold())
                        if str(item.get("name")).casefold() in wanted else len(wanted))
        if ranked != competencies:
            selection["competencies"] = ranked
            applied.append({"kind": "order", "where": "competencies", "text": ", ".join(str(item.get("name")) for item in ranked)})
    for change in changes.get("replacements") or []:
        where, old, new = str(change.get("where") or ""), str(change.get("from") or ""), str(change.get("to") or "")
        if not old or not new or old == new:
            continue
        done = False
        if where == "profile" and old in str(selection.get("profile") or ""):
            selection["profile"] = str(selection["profile"]).replace(old, new, 1)
            done = True
        elif where == "competencies":
            for item in selection.get("competencies") or []:
                for key in ("name", "details"):
                    if old in str(item.get(key) or ""):
                        item[key] = str(item[key]).replace(old, new, 1)
                        done = True
                        break
                if done:
                    break
        elif where in stations:
            item = stations[where]
            lines = list(item.get("bullets") if item.get("bullets") is not None else known[where].get("description") or [])
            for number, line in enumerate(lines):
                if old in line:
                    lines[number] = line.replace(old, new, 1)
                    item["bullets"] = lines
                    done = True
                    break
        (applied if done else skipped).append({"kind": "wording", "where": where, "text": f"{old} -> {new}",
                                               "reason": str(change.get("reason") or "")} if done
                                              else f"wording in {where}: '{old}' is not in that line")
    trace = _apply_traced(changes, selection, cv_data, config, stations, known, applied, skipped,
                          ad_title=str(manifest.get("title") or ""))
    from .enrichment import confirmed_station_answers, relevant_station_answers
    from .occurrence import exact
    table = _json_file(Path(out or current_out(folder) or Path(folder) / OUT) / "table.json")
    for item in relevant_station_answers(config, table if isinstance(table, list) else []):
        key, statement = item["station"], item["statement"]
        if key not in known or known[key]["section"] != "work":
            continue
        if key not in stations:
            stations[key] = {"id": key}
            selection.setdefault("stations", []).append(stations[key])
        station = stations[key]
        lines = list(station.get("bullets") if station.get("bullets") is not None else known[key].get("description") or [])
        if statement not in lines:
            station["bullets"] = [statement, *lines]
            trace.append({"where": key, "text": statement, "from": [f"fact:{item['id']}"], "ok": True, "why": []})
    evidence = getattr(config, "evidence_path", None)
    confirmations = confirmed_station_answers(Path(config.job_documents_dir), Path(evidence) if evidence else None)
    if confirmations:
        from .keywords import glossary
        from .occurrence import fold
        from .reqtable import approved_facts

        basic = selection.get("basic_knowledge") or []
        basics_and_tools = {fold(term) for term in [*basic, *tier2, *cv_data.get("skills", [])]}
        basics_and_tools.update(fold(alias) for entry in glossary().entries.values() if entry.kind == "tool"
                                for alias, _ in entry.aliases)
        applied_ids = {fact.id for fact in approved_facts(config) if fact.level == "applied"}
        used_tools = {}
        for item in confirmations:
            if item["id"] not in applied_ids or known.get(item["station"], {}).get("section") != "work":
                continue
            for name in [*basic, *item.get("terms", [])]:
                key = fold(name)
                if key in basics_and_tools and exact(name, item["statement"]):
                    used_tools.setdefault(key, (name, item["id"]))
        selection["basic_knowledge"] = [skill for skill in basic if fold(skill) not in used_tools]
        competencies = selection.setdefault("competencies", [])
        new_tools = [(name, fact_id) for name, fact_id in used_tools.values()
                     if not any(exact(name, f"{entry['name']} {entry['details']}") for entry in competencies)]
        if new_tools:
            line = {"name": "Eingesetzte Werkzeuge", "details": ", ".join(name for name, _ in new_tools)}
            competencies.append(line)
            trace.append({"where": "skills", "text": f"{line['name']}: {line['details']}",
                          "from": [f"fact:{fact_id}" for _, fact_id in new_tools], "ok": True, "why": []})
    content = cvbuild.cv_content(cv_data, selection, profile)
    target = Path(folder) / str(manifest.get("selected_cv") or f"Lebenslauf_{family}.docx")
    temporary = target.with_name(f".{target.stem}.{os.getpid()}.tmp.docx")
    pages = cvbuild.fit_pages(content, temporary, base_dir=Path(config.cv_selection_dir), converter=_pdf_converter(config))
    try:
        temporary.with_suffix(".txt").unlink()
    except OSError:
        pass
    final = place(temporary, target)
    record = {"applied": applied, "skipped": skipped, "cv_file": final.name, "trace": trace, "pages": pages}
    write_json(Path(out or current_out(folder) or Path(folder) / OUT) / "cv_applied.json", record)
    return record


# ------------------------------------------------------------------------------------------------------ review


def latest(out: Path, name: str) -> Path:
    """The newest of name, name_2, ... (a locked file is kept and the next version gets a new name)."""
    stem, suffix = Path(name).stem, Path(name).suffix
    versions = [path for path in Path(out).glob(f"{stem}*{suffix}")
                if path.name == name or re.fullmatch(rf"{re.escape(stem)}_\d+{re.escape(suffix)}", path.name)]
    return max(versions, key=lambda path: (path.stat().st_mtime_ns, path.name)) if versions else Path(out) / name


def _review_path(folder: Path) -> Path:
    return latest(current_out(folder) or Path(folder) / OUT, "review.json")


def load_review(folder: Path) -> dict[str, Any]:
    try:
        return json.loads(_review_path(folder).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_review(folder: Path, review: Mapping[str, Any], out: Path | None = None) -> None:
    write_json(latest(Path(out), "review.json") if out else _review_path(folder), review)


def make_review(out: Path, outputs: Mapping[str, Any], fixes: Sequence[str], record: Mapping[str, Any],
                cv: Mapping[str, Any]) -> dict[str, Any]:
    letter = outputs.get("letter") or {}
    notes_in = outputs.get("notes") or {}
    notes = []
    for item in notes_in.get("notes") or []:
        sentence = str(item.get("sentence") or "").strip()
        program = str(item.get("reason") or "").startswith(("Bitte pr\u00fcfen: ", "Vom Programm korrigiert: "))
        if sentence or (program and item.get("kind") == "info"):
            note = {"where": str(item.get("where") or ""), "sentence": sentence,
                    "reason": str(item.get("reason") or ""), "decision": "",
                    "kind": "info" if str(item.get("kind") or "").casefold() == "info" else "decide"}
            if not program:
                note["kind"] = note_kind(note)
            notes.append(note)
    count = len(letter.get("paragraphs") or [])
    if not 3 <= count <= 4:
        notes.append({"where": "letter", "sentence": "", "decision": "", "kind": "info",
                      "reason": f"The letter has {count} paragraphs; the rules ask for three or four."})
    review = {"notes": notes, "questions": [str(item) for item in notes_in.get("questions") or []],
              "fixes": list(fixes), "fields": open_fields(letter), "cv": dict(cv), "run": dict(record),
              "keywords": (outputs.get("keywords") or {}).get("requirements") or []}
    save_review(out, review, out)
    return review


_LEARN = re.compile(r"\b(möchte|will|würde)\b[^.]{0,80}\b(aneignen|lernen|erlernen|einarbeiten|vertiefen|übernehmen|"
                    r"kennenlernen|ausbauen|erweitern|einbringen|anwenden|einsetzen)\b", re.IGNORECASE)
_LEVEL = re.compile(r"\b(?:A1|A2|B1|B2|C1|C2|Muttersprache|muttersprachlich)\b")


def note_kind(note: Mapping[str, Any]) -> str:
    """"decide": a statement about the person that is not word for word in her files and changes what is claimed;
    "info": everything else. Claude sets the kind; three cases are info whatever it set, because they claim nothing
    new: a sentence written as something to learn or take on, the language level as in the profile (the app checks
    the level against the profile when it builds the brief), and a sentence that only carries an open field such as
    [Gehaltsvorstellung] (the field itself holds the upload)."""
    sentence = str(note.get("sentence") or "")
    if not sentence or str(note.get("kind") or "") == "info":
        return "info"
    if _LEARN.search(sentence) or FIELD.search(sentence):
        return "info"
    if _LEVEL.search(sentence) and not re.search(r"\b(verhandlungssicher|fließend|perfekt)\b", sentence, re.IGNORECASE):
        return "info"
    return "decide"


def marks(folder: Path) -> list[dict[str, str]]:
    """The letter's open marks (the extension shows them as "letter has open marks"): undecided "decide" notes and
    open fields such as [Gehaltsvorstellung]. Only these hold the upload; "info" notes never do."""
    review = load_review(folder)
    if not review:
        return []
    items = [{"kind": "decide", "text": note["sentence"], "reason": note.get("reason", "")}
             for note in review.get("notes") or []
             if note.get("sentence") and not note.get("decision") and (note.get("kind") or note_kind(note)) == "decide"]
    items += [{"kind": "field", "text": field, "reason": "fill before upload"} for field in review.get("fields") or []]
    return items


def open_items(folder: Path) -> list[str]:
    return [f"{'sentence' if item['kind'] == 'decide' else 'field'}: {item['text'][:80]}" for item in marks(folder)]


def hold(folder: Path) -> dict[str, object]:
    items = marks(folder)
    if not items:
        return {}
    sentences = sum(1 for item in items if item["kind"] == "decide")
    fields = [item["text"] for item in items if item["kind"] == "field"]
    parts = ([f"{sentences} sentence(s) to decide"] if sentences else []) + ([f"fill {', '.join(fields)}"] if fields else [])
    return {"letter_hold": True, "writer_open": len(items), "writer_marks": items,
            "writer_reason": "Letter has open marks: " + " and ".join(parts) + " in the jobfilter letter window."}


def current_letter(folder: Path) -> dict[str, Any]:
    try:
        return json.loads(latest(current_out(folder) or Path(folder) / OUT, "letter.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


def save_letter_json(out: Path, letter: Mapping[str, Any]) -> None:
    write_json(latest(Path(out), "letter.json"), clean_text(dict(letter)))


def decide(folder: Path, config, index: int, decision: str, manifest: Mapping[str, Any]) -> dict[str, Any]:
    """"True, keep" or "Remove" for one note. Remove takes the sentence out of the letter and builds it again."""
    if decision not in {"keep", "remove"}:
        raise ValueError("decision must be keep or remove")
    out = current_out(folder)
    if out is None:
        raise ValueError("This package has no letter written by Claude.")
    review = load_review(folder)
    notes = review.get("notes") or []
    if not 0 <= index < len(notes):
        raise ValueError("No such note.")
    note = notes[index]
    note["decision"] = decision
    if decision == "remove" and note.get("sentence"):
        letter = current_letter(folder)
        sentence = note["sentence"]
        found = False
        paragraphs = []
        for text in letter.get("paragraphs") or []:
            if sentence in text:
                text = " ".join(text.replace(sentence, " ").split())
                found = True
            if text.strip():
                paragraphs.append(text)
        if found:
            letter["paragraphs"] = paragraphs
            save_letter_json(out, letter)
            review["cover_letter"] = build_letter(folder, config, letter, manifest)
            review["fields"] = open_fields(letter)
        else:
            note["reason"] += " (The sentence is in the CV, not in the letter: change it in the CV window.)"
    save_review(folder, review, out)
    return review


def save_edit(folder: Path, config, text: str, manifest: Mapping[str, Any]) -> dict[str, Any]:
    """The person's own edit of the letter's paragraphs (blank lines between paragraphs; the last one is the
    closing). Notes whose sentence is gone count as decided."""
    blocks = [" ".join(block.split()) for block in re.split(r"\n\s*\n", str(text or "")) if block.strip()]
    if len(blocks) < 2:
        raise ValueError("Write at least one paragraph and the closing, separated by an empty line.")
    out = current_out(folder)
    if out is None:
        raise ValueError("This package has no letter written by Claude.")
    letter = current_letter(folder)
    letter["paragraphs"], letter["closing"] = blocks[:-1], blocks[-1]
    problems = [problem for problem in hard_stops(letter, manifest) if "recipient" not in problem]
    if problems:
        raise ValueError("Not saved: " + "; ".join(problems))
    save_letter_json(out, letter)
    name = build_letter(folder, config, letter, manifest)
    review = load_review(folder)
    review["cover_letter"] = name
    joined = " ".join(blocks)
    for note in review.get("notes") or []:
        if note.get("sentence") and not note.get("decision") and note["sentence"] not in joined:
            note["decision"] = "edited"
    review["fields"] = open_fields(letter)
    save_review(folder, review, out)
    return review


# ------------------------------------------------------------------------------------------------------ one letter


def _include_confirmed_experience(letter: dict[str, Any], run: Path) -> None:
    records = json.loads(_job_brief(run) or "{}").get("confirmed_experience") or []
    paragraphs = letter.get("paragraphs") or []
    if not paragraphs:
        return
    missing = [f"Zu meiner Tätigkeit bei {item['employer']}: {item['statement']}" for item in records
               if item.get("employer") and not any(
                   item["employer"].casefold() in para.casefold() and item["statement"].casefold() in para.casefold()
                   for para in paragraphs)]
    if missing:
        letter["paragraphs"] = [*paragraphs, " ".join(missing)]


def write(folder: Path, config, manifest: Mapping[str, Any], *, note: str = "",
          runner: Callable[..., Any] = subprocess.run) -> dict[str, Any]:
    """Inputs, one session (a second one when a hard stop is hit), the letter and CV DOCX, the review.
    Returns {"cover_letter", "review", "run"}. Raises WriterProblem."""
    folder = Path(folder)
    executable = ready(runner)
    run = new_run(folder)
    prepare(folder, config, note, run)
    try:
        record = run_session(folder, config, runner, executable, run)
    except WriterProblem as problem:
        if problem.kind == "knockout":
            # Remembered with the cheap check's verdict (HQ 2026-12-13: two jobs went to Sonnet in three runs in a
            # row): until the ad or her profile changes the job is "Not for you today" at 0 tokens.
            try:
                from .fitcheck import remember_knockout
                remember_knockout(folder, config, str(problem))
            except Exception:  # noqa: BLE001 - remembering never hides the knock-out itself
                pass
        raise
    outputs = read_outputs(run)
    letter = outputs["letter"]
    _include_confirmed_experience(letter, run)
    fixes = normalise(letter) + repair(letter, manifest)
    problems = hard_stops(letter, manifest)
    if problems:
        second = "Die erste Fassung hatte diese Formfehler; schreibe sie ohne sie: " + "; ".join(problems)
        first_run, first_outputs, first_letter, first_fixes = run, outputs, letter, fixes
        run = new_run(folder)
        prepare(folder, config, (note + "\n" if note else "") + second, run)
        first = record
        try:
            record = run_session(folder, config, runner, executable, run, attempt=2)
            record["first_try"] = {"seconds": first.get("seconds"), "usage": first.get("usage"), "problems": problems}
            write_json(run / "run.json", record)
            outputs = read_outputs(run)
            letter = outputs["letter"]
            _include_confirmed_experience(letter, run)
            fixes = normalise(letter) + repair(letter, manifest)
        except WriterProblem as problem:
            if problem.kind in {"unavailable", "knockout", "needs_ad"}:
                raise
            # The second session failed: the first letter is kept, with its problems as notes.
            run, outputs, letter, fixes, record = first_run, first_outputs, first_letter, first_fixes, first
        problems = hard_stops(letter, manifest)
        if "the letter has no paragraphs" in problems:
            raise WriterProblem("failed", "Claude wrote no letter text twice.")
    table_rows = _json_file(run / "table.json")
    # HQ 15 Dec, item 5 (review 2 P0-B): an empty or failed table is frozen too; the writer's own list never becomes
    # the table, so nothing counts as documented by default.
    table_rows = table_rows if isinstance(table_rows, list) else []
    if True:
        # keywords.json is the requirement table (HQ 14 Dec, B.4), with the writer's own additions merged in.
        try:
            her_text = _read(Path(json.loads(_job_brief(run)).get("fixed_file") or ""))
        except (ValueError, TypeError, OSError):
            her_text = ""
        from . import reqtable
        # The table made before writing is final (HQ 14 Dec 21:00, P0.1); the writer's proposals are kept apart
        # and asked as questions.
        outputs["keywords"] = reqtable.merge(table_rows, outputs.get("keywords"), reqtable.facts_text(her_text))
        write_json(run / "keywords.json", outputs["keywords"])
        try:
            reqtable.proposal_questions(Path(config.job_documents_dir), outputs["keywords"]["writer_proposals"])
        except Exception:  # noqa: BLE001 - the questions wait for the next writing
            pass
    outputs.setdefault("notes", {})
    outputs["notes"] = {**(outputs.get("notes") or {}), "notes": [
        *((outputs.get("notes") or {}).get("notes") or []),
        *({"kind": "decide", "where": "letter", "sentence": _anchor(letter, problem), "reason": "Bitte pr\u00fcfen: " + problem}
          for problem in problems),
        *({"kind": "info", "where": "letter", "sentence": "", "reason": "Vom Programm korrigiert: " + fix}
          for fix in fixes if "\u2014" not in fix),
        *equivalence_notes(letter)]}
    missing_terms = [str(item.get("term") or "") for item in (outputs.get("keywords") or {}).get("requirements") or []
                     if isinstance(item, Mapping) and str(item.get("status") or "") == "missing"]
    write_json(run / "answers_checked.json", check_answers(outputs.get("answers"), missing_terms))
    save_letter_json(run, letter)
    name = build_letter(folder, config, letter, manifest)
    cv = apply_cv(folder, config, outputs.get("cv_changes") or {}, manifest, run)
    outputs["notes"] = {**(outputs.get("notes") or {}),
                        "notes": [*((outputs.get("notes") or {}).get("notes") or []), *cv_decide_notes(cv)]}
    review = make_review(run, outputs, fixes, record, cv)
    # Only now is this run the current one: until here the last good letter and its review stay in force.
    write_json(run / DONE, {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "cover_letter": name, "cv": cv.get("cv_file")})
    # The stand-in sessions of the tests write the same files every time: the pass runs there only when a test asks.
    tests = bool(os.environ.get("PYTEST_CURRENT_TEST")) and not os.environ.get("JF_REPAIR_PASS")
    if getattr(config, "writer_repair", True) and not tests:
        passes = []
        texts = lambda: {name: _read(run / name) for name in ("letter.json", "cv_changes.json")}  # noqa: E731
        versions = [{"label": "first version", "texts": texts(), "score": None, "rank": None}]
        for number in range(REPAIR_PASSES):     # at most two passes (HQ 14 Dec, B.7)
            try:
                fixed_pass = repair_pass(folder, config, manifest, run, record, runner, executable)
            except Exception as error:  # noqa: BLE001 - the pass never costs the letter already written
                fixed_pass = {"error": f"{type(error).__name__}: {error}"[:300]}
            if versions[0]["score"] is None:
                versions[0]["score"] = (fixed_pass.get("before") or {}).get("score")
                versions[0]["rank"] = (fixed_pass.get("before") or {}).get("rank")
            passes.append(fixed_pass)
            if fixed_pass.get("tokens") and not fixed_pass.get("error"):
                versions.append({"label": f"pass {number + 1}", "texts": texts(),
                                 "score": (fixed_pass.get("after") or {}).get("score"),
                                 "rank": (fixed_pass.get("after") or {}).get("rank")})
            left = set(((fixed_pass.get("after") or {}).get("failed") or {}))
            if not fixed_pass.get("tokens") or not left & set(TERM_CHECKS):
                break
        # HQ review P1.5: the version with no critical failure, the fewest unsupported statements, then must-have
        # coverage, language, exact and by-meaning coverage, then the score; on a tie the earlier one.
        best = versions[kept_index(versions)]
        if len(passes) > 1 or best is not versions[-1]:
            fixed_pass = {**passes[-1], "tokens": sum(int(item.get("tokens") or 0) for item in passes),
                          "passes": sum(1 for item in passes if item.get("tokens")), "before": passes[0].get("before"),
                          "versions": [{"label": item["label"], "score": item["score"], "rank": item["rank"]}
                                       for item in versions],
                          "kept": best["label"]}
            if best is not versions[-1]:
                # Not "name": that is the letter's file, returned below (2026-12-18: the kept earlier version made
                # the package's letter "cv_changes.json", so no letter PDF was made and no file was uploaded).
                for file_name, text in best["texts"].items():
                    if text:
                        write_text(run / file_name, text)
                rebuild(folder, config, manifest, run, record)
            fixed_pass["kept_files"] = kept_files(folder, run)
            write_json(run / "repair.json", fixed_pass)
            try:
                from . import quality
                quality.build(folder, config)   # quality.json carries the passes and the kept version
            except Exception:  # noqa: BLE001
                pass
        if fixed_pass.get("tokens"):
            review = load_review(folder) or review
            cv = {**cv, "cv_file": (json.loads(_read(run / "cv_applied.json") or "{}").get("cv_file") or cv.get("cv_file"))}
        record = {**record, "repair": {key: fixed_pass.get(key) for key in ("needed", "checks", "tokens", "error")}}
    cleanup_runs(folder)
    try:
        review["open_points_added"] = add_open_points(Path(config.job_documents_dir).resolve().parent, manifest,
                                                      review.get("questions") or [])
    except OSError:
        review["open_points_added"] = 0
    return {"cover_letter": name, "cv_file": cv.get("cv_file"), "review": review, "run": record, "out": str(run)}


# The checks of the quality record that a short second pass can fix (HQ 13 Dec late, item 2).
# HQ review P0.4: critical and important failures go to the repair pass; optimisations (repetition, preferred terms,
# style) are only reported (quality.OPTIMISATION).
REPAIRABLE = ("letter_length", "keywords_letter", "keywords_cv", "letter_greeting", "letter_facts",
              "missing_not_claimed", "letter_intro", "cv_headline", "cv_profile_tasks", "cv_skills", "cv_profile_new",
              "letter_musts", "letter_gaps", "letter_agency", "cv_exact", "letter_critical_facts")
# A term she has that the CV or the letter misses is repaired until none is left (HQ 14 Dec, B.7): at most two passes.
TERM_CHECKS = ("keywords_cv", "keywords_letter", "letter_musts", "cv_skills", "cv_profile_tasks", "cv_profile_new",
               "cv_exact")
REPAIR_PASSES = 2
REPAIR_PROMPT = (
    "\n\n# Korrektur deiner ersten Fassung\n\nDiese Prüfungen deiner ersten Fassung sind nicht erfüllt:\n{items}\n\n"
    "Unten stehen nur die Teile, die sie betreffen. Ändere nur, was diese Prüfungen nennen, nach denselben Regeln wie "
    "vorher: keine neuen Fakten; was sie nicht hat, nur als das, was sie lernen oder übernehmen möchte; Empfänger und "
    "Betreff bleiben. Du hast keine Werkzeuge: antworte nur mit einem JSON-Objekt mit den geänderten Teilen in derselben "
    "Form, z. B. {{\"letter\": {{\"paragraphs\": [...]}}, \"cv_changes\": {{\"skills\": [...]}}}}.\n\n{parts}\n")
REPAIR_HEAD = ("Deine Anweisungen, ihre Fakten und Lebenslaufdaten stehen oben in deinen Anweisungen (fixed.md). "
               "Du hast für diese Stelle eine erste Fassung geschrieben; die Befunde unten nennen die Worte der Anzeige.")
# Which part of the first version each check needs (HQ 14 Dec: only the failing paragraph or CV block is sent).
REPAIR_PARTS = {"letter_greeting": ("letter", "greeting"), "letter_intro": ("letter", "paragraphs[0]"),
                "keywords_cv": ("cv_changes", "profile skills stations"), "letter_facts": ("letter", "greeting paragraphs"),
                "cv_headline": ("cv_changes", "headline"), "cv_profile_tasks": ("cv_changes", "profile"),
                "cv_skills": ("cv_changes", "skills"), "cv_profile_new": ("cv_changes", "profile"),
                "cv_exact": ("cv_changes", "headline profile skills")}
RULES = {"letter_length": "Der Brief hat 170 bis 230 Wörter.",
         "letter_employer": "Ein Satz sagt, warum dieser Arbeitgeber, mit den Worten der Anzeige über das Unternehmen.",
         "keywords_letter": "Die genannten Anforderungen, die sie erfüllt, stehen im Brief, in den Worten der Anzeige.",
         "keywords_cv": "Die genannten Anforderungen, die sie erfüllt, stehen im Lebenslauf, in den Worten der Anzeige "
                        "(Profil, Fachkompetenzen oder Stationen, mit Quellen in from).",
         "letter_greeting": "Die Anrede nennt die Kontaktperson; nach dem Komma geht es klein weiter.",
         "letter_facts": "Arbeitgeber, Kontaktperson, Eintrittstermin und Gehaltsvorstellung (aus ihrem Profil) stimmen.",
         "missing_not_claimed": "Was sie nicht hat, steht nicht als Erfahrung da, sondern als das, was sie lernen möchte.",
         "letter_tie": "Ein Satz verbindet ihre Erfahrung mit dieser Stelle in den Worten der Anzeige.",
         "letter_intro": "Der erste Absatz stellt sie vor und nennt die Stelle.",
         "letter_form": "Höchstens drei Sätze je Absatz, kein Satz doppelt.",
         "cv_headline": "Die Kopfzeile des Lebenslaufs trägt den Stellentitel der Anzeige (oder seine nächste wahre Form).",
         "cv_profile_tasks": "Der erste Satz des Profils nennt die Hauptaufgaben der Anzeige, die sie hat, in den Worten "
                             "der Anzeige.",
         "cv_skills": "Jedes Werkzeug und jede Fachkenntnis der Anzeige, die sie hat, steht im Block Fachkompetenzen, "
                      "in den Worten der Anzeige.",
         "cv_profile_new": "Das Profil ist für diese Stelle neu geschrieben (profile in cv_changes.json, mit from).",
         "letter_musts": "Jede Pflichtanforderung, die sie hat, steht im Brief, verbunden mit einer Station oder einem "
                         "Ergebnis aus ihren Dateien.",
         "letter_gaps": "Lücken im Brief: nur eine Lücke, die die Anzeige verlangt, höchstens zwei Sätze, nie eine Liste; "
                        "nie etwas als fehlend, das sie hat.",
         "cv_exact": "Jeder Begriff der Anzeige, den sie hat, steht mindestens einmal genau im Wortlaut der Anzeige in "
                     "Kopfzeile, Profil oder Fachkompetenzen.",
         "letter_agency": "Die Stelle ist beim Kunden des Personaldienstleisters: \"bei Ihrem Kunden\", nie \"bei "
                          "Ihnen\" für die Arbeit.",
         "letter_critical_facts": "Empfänger ist der Arbeitgeber der Anzeige; jeder Abschluss, jedes Sprachniveau und "
                                  "jede Zahl steht genau so in ihren Dateien oder in der Anzeige."}


def _tokens_of(record: Mapping[str, Any]) -> int:
    usage = record.get("usage") or {}
    return sum(int(usage.get(key) or 0) for key in ("input_tokens", "output_tokens", "cache_creation_input_tokens"))


def repair_pass(folder: Path, config, manifest: Mapping[str, Any], run: Path, record: Mapping[str, Any],
           runner: Callable[..., Any] = subprocess.run, executable: str = "") -> dict[str, Any]:
    """One short second pass when the quality record fails a check that a rewrite can fix (HQ 13 Dec late, item 2):
    it gets only the failed checks with their details and changes only what they name. One pass, never a loop. The
    pass reuses the first session's cached instructions and job (the same prompt start), so only the changes cost;
    the session history itself is not kept on disk (--no-session-persistence), so it is not resumed by id.
    Writes <run>/repair.json (before, after, tokens) and returns it; the first version stays when the pass fails."""
    from . import quality
    before = quality.build(folder, config)
    checks = before.get("checks") or {}
    failed = {name: check for name, check in checks.items() if name in REPAIRABLE and check.get("ok") is False}
    passed = sum(1 for check in checks.values() if check.get("ok") is True)
    judged = sum(1 for check in checks.values() if check.get("ok") in (True, False))
    # HQ 14 Dec: no pass when the first version passes all but one check, or when nothing a rewrite can fix failed
    # (attachments; a requirement she does not have is never counted by the keyword checks).
    skip = "" if failed else "nothing a rewrite can fix failed"
    if failed and judged and passed >= judged - 1 and not set(failed) & set(TERM_CHECKS):
        skip = f"the first version passes {passed} of {judged}"   # a term she has that is missing is always repaired
    result: dict[str, Any] = {"needed": bool(failed) and not skip, "checks": sorted(failed), "skipped": skip,
                              "before": {"score": before.get("score"), "line": before.get("line"),
                                         "rank": list(quality.rank_key(before)),
                                         "failed": {name: check.get("detail") for name, check in failed.items()}}}
    if skip:
        write_json(run / "repair.json", result)
        return result
    items = "\n".join(f"- {RULES.get(name, name)} Befund: {'; '.join(map(str, check.get('detail') or []))}"
                      for name, check in failed.items())
    first = {name: _read(run / name) for name in ("letter.json", "cv_changes.json")}
    keep = run / "first"
    keep.mkdir(exist_ok=True)
    for name, text in first.items():
        write_text(keep / name, text)
    parts = repair_parts(failed, first)
    if {"letter_employer", "letter_tie", "keywords_letter", "letter_facts"} & set(failed):
        try:   # the ad's own words, short (the job's full text is no longer sent with the pass)
            from .requirements import compact_ad
            parts += "\n\n## Anzeige (gekürzt)\n\n" + compact_ad(ad_text(folder)[0], 1500)
        except Exception:  # noqa: BLE001 - the findings alone still name the ad's words
            pass
    extra = REPAIR_PROMPT.format(items=items, parts=parts)
    try:
        second = run_session(folder, config, runner, executable, run, attempt=3, extra=extra,
                             record_name="repair_run.json", answer_json=True)
        merge_repair(run, first, second.get("answer_text") or "")
        outputs = read_outputs(run)
        letter = outputs["letter"]
        _include_confirmed_experience(letter, run)
        fixes = normalise(letter) + repair(letter, manifest)
        if hard_stops(letter, manifest):
            # The pass may not move the address block away from the first version's (HQ's real run: a company "AB SE").
            try:
                letter["recipient"] = json.loads(first["letter.json"]).get("recipient") or letter.get("recipient")
            except ValueError:
                pass
        if hard_stops(letter, manifest):
            raise WriterProblem("failed", "the corrected letter broke a form rule: " + "; ".join(hard_stops(letter, manifest)))
    except (WriterProblem, KeyError, ValueError) as problem:
        for name, text in first.items():   # the first version stays
            if text:
                write_text(run / name, text)
        result.update({"error": str(problem)[:300]})
        write_json(run / "repair.json", result)
        return result
    save_letter_json(run, letter)
    build_letter(folder, config, letter, manifest)
    cv = apply_cv(folder, config, outputs.get("cv_changes") or {}, manifest, run)
    outputs["notes"] = {**(outputs.get("notes") or {}),
                        "notes": [*((outputs.get("notes") or {}).get("notes") or []), *cv_decide_notes(cv)]}
    make_review(run, outputs, fixes, record, cv)
    after = quality.build(folder, config)
    result.update({"tokens": _tokens_of(second), "cache_reads": int((second.get("usage") or {}).get("cache_read_input_tokens") or 0),
                   "seconds": second.get("seconds"), "changed": [name for name, text in first.items() if _read(run / name) != text],
                   "after": {"score": after.get("score"), "line": after.get("line"),
                             "rank": list(quality.rank_key(after)),
                             "failed": {name: check.get("detail") for name, check in (after.get("checks") or {}).items()
                                        if name in failed and check.get("ok") is False}}})
    write_json(run / "repair.json", result)
    quality.build(folder, config)   # quality.json now carries the pass too
    return result


def repair_parts(failed: Mapping[str, Any], first: Mapping[str, str]) -> str:
    """Only the parts of the first version that the failed checks need: the greeting, the first paragraph, the
    paragraphs, or the CV profile and skills (HQ 14 Dec)."""
    try:
        letter = json.loads(first.get("letter.json") or "{}")
    except ValueError:
        letter = {}
    try:
        cv = json.loads(first.get("cv_changes.json") or "{}")
    except ValueError:
        cv = {}
    wanted: dict[str, dict[str, Any]] = {}
    for name in failed:
        where, keys = REPAIR_PARTS.get(name, ("letter", "paragraphs"))
        source = letter if where == "letter" else cv
        for key in keys.split():
            if key == "paragraphs[0]":
                if "paragraphs" in wanted.get("letter", {}):
                    continue
                paragraphs = list(source.get("paragraphs") or [])
                wanted.setdefault("letter", {})["paragraphs[0]"] = paragraphs[:1]
            elif key in source:
                wanted.setdefault(where, {})[key] = source[key]
                if key == "paragraphs":
                    wanted["letter"].pop("paragraphs[0]", None)
    return "\n\n".join(f"## {where}\n\n{json.dumps(parts, ensure_ascii=False, indent=1)}" for where, parts in wanted.items())


def merge_repair(run: Path, first: Mapping[str, str], answer: str) -> list[str]:
    """The changed parts of the repair answer put into the first version's files; returns the files changed.
    Raises WriterProblem when the answer is no JSON object."""
    text = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", str(answer or "").strip())
    start, end = text.find("{"), text.rfind("}")
    try:
        changes = json.loads(text[start:end + 1]) if start >= 0 else None
    except ValueError:
        changes = None
    if not isinstance(changes, dict):
        raise WriterProblem("failed", "the repair answer was no JSON object")
    changed = []
    for where, name in (("letter", "letter.json"), ("cv_changes", "cv_changes.json")):
        parts = changes.get(where)
        if not isinstance(parts, dict) or not parts:
            continue
        try:
            data = json.loads(first.get(name) or "{}")
        except ValueError:
            data = {}
        for key, value in parts.items():
            if key == "paragraphs[0]":
                paragraphs = list(data.get("paragraphs") or [])
                new = value if isinstance(value, list) else [value]
                data["paragraphs"] = [*new[:1], *paragraphs[1:]] if new else paragraphs
            elif key not in {"recipient", "subject"}:
                data[key] = value
        write_text(run / name, json.dumps(data, ensure_ascii=False, indent=1))
        changed.append(name)
    return changed


def kept_index(versions: Sequence[Mapping[str, Any]]) -> int:
    """The index of the version to keep: the highest rank (quality.rank_key), the earlier one on a tie; a version
    without a rank (its quality record failed) ranks lowest."""
    best = 0
    for index, item in enumerate(versions):
        rank, top = item.get("rank"), versions[best].get("rank")
        if rank is not None and (top is None or tuple(rank) > tuple(top)):
            best = index
    return best


def kept_files(folder: Path, run: Path) -> dict[str, Any]:
    """Proof that the kept letter.json, the letter DOCX and the letter PDF are one version: the JSON's hash and
    whether the newest DOCX and PDF of the package hold its first and last paragraphs."""
    import hashlib
    from . import quality
    text = _read(run / "letter.json")
    try:
        letter = json.loads(text or "{}")
    except ValueError:
        letter = {}
    paragraphs = [" ".join(str(item).split()) for item in letter.get("paragraphs") or [] if str(item).strip()]
    marks = [paragraphs[0][:60], paragraphs[-1][:60]] if paragraphs else []

    def holds(found: str) -> bool:
        flat = " ".join(str(found or "").split())
        return bool(marks) and all(mark in flat for mark in marks)
    docx = sorted(Path(folder).glob("Anschreiben*.docx"), key=lambda path: path.stat().st_mtime)
    pdfs = sorted(Path(folder).glob("Anschreiben*.pdf"), key=lambda path: path.stat().st_mtime)
    pdf_text = ""
    if pdfs:
        try:
            from pypdf import PdfReader
            pdf_text = " ".join(page.extract_text() or "" for page in PdfReader(str(pdfs[-1])).pages)
        except Exception:  # noqa: BLE001 - an unreadable PDF is reported as not matching
            pdf_text = ""
    return {"letter_json_sha1": hashlib.sha1(text.encode("utf-8")).hexdigest()[:12],
            "docx": docx[-1].name if docx else "", "docx_matches": holds(" ".join(quality._docx_lines(docx[-1]))) if docx else None,
            "pdf": pdfs[-1].name if pdfs else "", "pdf_matches": holds(pdf_text) if pdfs else None}


def rebuild(folder: Path, config, manifest: Mapping[str, Any], run: Path, record: Mapping[str, Any]) -> None:
    """The letter, the CV and the review again from the run's letter.json and cv_changes.json (a kept version)."""
    outputs = read_outputs(run)
    letter = outputs["letter"]
    fixes = normalise(letter) + repair(letter, manifest)
    save_letter_json(run, letter)
    build_letter(folder, config, letter, manifest)
    cv = apply_cv(folder, config, outputs.get("cv_changes") or {}, manifest, run)
    make_review(run, outputs, fixes, record, cv)


def cv_decide_notes(cv: Mapping[str, Any]) -> list[dict[str, str]]:
    """A CV sentence left out because it declared an equivalence: hers to decide, shown in the review."""
    return [{"kind": "decide", "where": "cv", "sentence": line.split("): ", 1)[-1],
             "reason": "Bitte entscheiden: Dieser Satz für Ihr Profil setzt Ihre Qualifikation einer anderen gleich; "
                       "er steht nicht im Lebenslauf. Aufnehmen?"}
            for line in cv.get("skipped") or [] if "equivalence" in str(line)]


def equivalence_notes(letter: Mapping[str, Any]) -> list[dict[str, str]]:
    """A letter sentence that declares one qualification the same as another is hers to decide (HQ 14 Dec)."""
    from .cvtrace import EQUIVALENCE
    return [{"kind": "decide", "where": "letter", "sentence": sentence,
             "reason": "Bitte entscheiden: Dieser Satz setzt Ihre Qualifikation einer anderen gleich; Ihre Unterlagen "
                       "sagen das nicht. Behalten oder entfernen?"}
            for paragraph in letter.get("paragraphs") or [] for sentence in sentences(str(paragraph))
            if EQUIVALENCE.search(sentence)]


def save_pasted_ad(folder: Path, text: str) -> None:
    cleaned = str(text or "").strip()
    if employer_words(clean_ad(cleaned)) < 60:
        raise ValueError("Paste the whole ad text (at least a few sentences of the employer's own text).")
    write_text(Path(folder) / IN / "ad_pasted.txt", cleaned)
