"""One gate before anything leaves her computer (HQ 15 Dec, item 1; Codex review 2, P0-A).

submission_allowed(folder, config, stage) is asked
- "fill":  before a form is filled and files are uploaded (the daily run, "Write and fill now");
- "ready": before a job is listed as READY (asked on her phone);
- "send":  before Send is pressed.

It allows only with a current quality record (made after the newest letter and CV), no critical failure, the
required attachments present and not placeholders, and from "ready" on: a form that stopped at its send button,
every required question answered with a source, no required field open, and the files uploaded. Anything missing,
failed or stale is a reason; the job then goes to FOR HER with that reason. No model, no tokens.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

STAGES = ("fill", "ready", "send")
REQUIRED_ATTACHMENT = "Unterlagen_gesamt.pdf"


def gated_extension(config) -> bool:
    """The release uses the uploads-only extension. The classic extension is a separate workflow."""
    return getattr(config, "extension_mode", "full") == "uploads"


def _json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _newest_document(folder: Path) -> float:
    manifest = _json(folder / "application.json")
    paths = {path for pattern in ("Anschreiben*.docx", "Lebenslauf*.docx", "Anschreiben*.pdf",
                                  "Lebenslauf*.pdf") for path in folder.glob(pattern)}
    for key in ("cover_letter", "selected_cv"):
        if manifest.get(key):
            paths.add(folder / Path(str(manifest[key])).name)
    return max((path.stat().st_mtime for path in paths if path.is_file()), default=0.0)


def _record_time(record: dict[str, Any]) -> float:
    checked_at = record.get("checked_at")
    if isinstance(checked_at, (int, float)):
        return checked_at
    try:
        return datetime.strptime(str(record.get("time") or ""), "%Y-%m-%dT%H:%M:%S").timestamp()
    except ValueError:
        return 0.0


def refresh_record(folder: Path, config) -> bool:
    """Make the quality record again when it is missing although Claude's letter is there, or when only a PDF is newer
    (the PDF export runs after the check). A DOCX newer than the record is left alone: submission_allowed then says
    so. No model, no tokens (fix of 2026-12-17)."""
    folder = Path(folder)
    record = _json(folder / "quality.json")
    if record.get("checks"):
        at = _record_time(record)
        if at >= _newest_document(folder):
            return False
        sources = [path.stat().st_mtime for pattern in ("Anschreiben*.docx", "Lebenslauf*.docx")
                   for path in folder.glob(pattern)]
        if any(changed > at for changed in sources):
            return False
    from .quality import build
    try:
        return bool(build(folder, config))
    except Exception:  # noqa: BLE001 - without a record the gate stays closed and says why
        return False


def attachments_present(config) -> str:
    """"" when the required attachment exists and is no placeholder, else the reason."""
    docs = Path(getattr(config, "job_documents_dir", "") or "")
    path = docs / "Anlagen" / REQUIRED_ATTACHMENT
    if not path.is_file():
        return f"the required attachment {REQUIRED_ATTACHMENT} is missing"
    try:
        head = path.read_bytes()[:400000]
    except OSError as error:
        return f"the required attachment cannot be read ({error})"
    if b"PLATZHALTER" in head:
        return f"{REQUIRED_ATTACHMENT} is still a placeholder"
    return ""


def form_problems(folder: Path, *, require_inventory: bool = False) -> list[str]:
    """What the filled form still lacks: its send button not reached, required fields or questions open, files not
    uploaded."""
    from . import formquestions
    from .formfill import attachments_ok, misplaced_uploads, required_unfilled_uploads
    result = _json(Path(folder) / "form_result.json")
    if not result:
        return ["no filled form"]
    problems = []
    if result.get("stopped_at") != "send":
        problems.append(f"the form stopped at {result.get('stopped_at') or 'an unknown step'}")
    open_fields = [str(item) for item in result.get("fields_open") or []]
    for item in required_unfilled_uploads(result):
        label = str(item.get("field") or "required upload field")
        if label not in open_fields:
            open_fields.append(label)
    if open_fields:
        problems.append("required fields open: " + ", ".join(open_fields))
    wrong = misplaced_uploads(result)
    if wrong:
        problems.append("a file went into a field that asks for another document: " + "; ".join(wrong[:3]))
    if require_inventory and result.get("upload_inventory") is not True:
        problems.append("the extension did not verify the form's file fields")
    unanswered = [str(item.get("label")) for item in result.get("questions") or []
                  if isinstance(item, dict) and item.get("required") and not formquestions.answered(item)]
    if unanswered:
        problems.append("required questions without an answer and source: " + ", ".join(unanswered[:4]))
    if any(isinstance(item, dict) and formquestions.answered(item) for item in result.get("questions") or []) \
            and not result.get("source_checked"):
        problems.append("the answers were not checked against their sources")
    if "files" in result:
        ok, line = attachments_ok(result.get("files") or [])
        if not ok:
            problems.append(f"attachments not uploaded ({line})")
    else:
        problems.append("the uploads were not verified")
    return problems


def provisional_salary(folder: Path, config) -> str:
    """HQ 15 Dec, item 4: "" unless her salary is still provisional and this job would carry it to the employer (in
    the letter or in a form answer); then the reason."""
    import re
    from .daily import salary_note
    from .profilecheck import salary_confirmed
    from .quality import SALARY_ASKED
    from .agentwriter import ad_text
    if salary_confirmed(Path(config.job_documents_dir)):
        return ""
    try:
        ad, _ = ad_text(folder)
    except (OSError, ValueError):
        ad = ""
    if SALARY_ASKED.search(ad):
        return "the ad requires a salary expectation that she has not confirmed"
    try:
        note = salary_note(config)
    except Exception:  # noqa: BLE001 - unknown counts as provisional only when the note says so
        note = ""
    found = re.search(r"\(([^)]*)\)", note)
    digits = re.sub(r"\D", "", found.group(1)) if found else ""
    uses = []
    result = _json(Path(folder) / "form_result.json")
    for item in result.get("questions") or []:
        if isinstance(item, dict) and (item.get("required") or item.get("answer")) and (
            str(item.get("source") or "").startswith("person.salary") and note
            or item.get("required") and SALARY_ASKED.search(str(item.get("label") or ""))
        ):
            uses.append("the form")
            break
    if digits:
        from .quality import _docx_lines
        for path in Path(folder).glob("Anschreiben*.docx"):
            try:
                text = re.sub(r"\D", "", " ".join(_docx_lines(path)))
            except Exception:  # noqa: BLE001
                continue
            if digits in text:
                uses.append("the letter")
                break
    if not uses:
        return ""
    return "her salary is provisional and stands in " + " and ".join(uses) + "; it waits until she confirms it"


def submission_allowed(folder: Path, config, stage: str = "send") -> tuple[bool, str]:
    """(allowed, reason). The reason is the first thing that is missing, failed or stale."""
    if stage not in STAGES:
        raise ValueError(f"stage is one of {STAGES}")
    folder = Path(folder)
    record = _json(folder / "quality.json")
    if not record or "checks" not in record:
        return False, "no quality record"
    recorded_at = _record_time(record)
    if not recorded_at:
        return False, "the quality record has no valid time"
    if recorded_at < _newest_document(folder):
        return False, "the quality record is older than the letter or CV"
    if record.get("blocked") or (record.get("severity") or {}).get("critical"):
        critical = ", ".join((record.get("severity") or {}).get("critical") or []) or "a critical check"
        return False, f"critical failure: {critical}"
    missing = attachments_present(config)
    if missing:
        return False, missing
    if stage in {"ready", "send"}:
        problems = form_problems(folder, require_inventory=gated_extension(config))
        if problems:
            return False, "; ".join(problems)
        salary = provisional_salary(folder, config)
        if salary:
            return False, salary
    return True, ""


SEND_ATTEMPT = "send_attempt.json"
ATTEMPTED = ("a send was already started for this job and its outcome is not confirmed: look at the employer's page "
             "and set the job to Submitted or Not sent by hand")


def claim_send(folder: Path, by: str) -> tuple[bool, str]:
    """Release 11 (Codex review of release 10): one automatic send attempt per job, whatever path starts it (the
    extension's Send press or the Claude in Chrome send session) and however often the app, the extension's worker
    or a run restarts. The claim is a file created atomically in the package folder; a second claim is refused, and
    only the person clears it ("Not sent" in the app removes the file)."""
    import os
    path = Path(folder) / SEND_ATTEMPT
    try:
        handle = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False, ATTEMPTED
    except OSError as error:
        return False, f"the send claim could not be written ({error}); nothing is sent"
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        json.dump({"by": by, "at": datetime.now().isoformat(timespec="seconds")}, stream)
    return True, ""


def release_send(folder: Path) -> None:
    """The person said the job was not sent: the next attempt is allowed again."""
    try:
        (Path(folder) / SEND_ATTEMPT).unlink()
    except OSError:
        pass
