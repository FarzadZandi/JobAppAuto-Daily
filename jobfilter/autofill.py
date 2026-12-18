"""Local autofill hand-off: PDF export, applicant profile and the data file of the browser extension.

Nothing here calls a network service or a model. The browser extension in ``extension/`` reads
the files this module writes and fills application forms locally; it never submits a form.
"""
from __future__ import annotations

import filecmp
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import time
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, Mapping, Sequence
from urllib.parse import urlsplit

import yaml
from lxml import etree

from .applications import backfill_full_descriptions, is_legacy_manifest
from .safeio import discard as _discard, move as _move

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

# Statuses whose packages are still to be sent.
OPEN_STATUSES = frozenset({"needs_hook", "not_submitted", "approved", "opened"})

PROFILE_TEMPLATE = """\
# Applicant profile for the form filler. Personal data: this file stays local (Job App Docs is gitignored).
# Leave a value empty ("") when you do not want it filled; the extension then leaves the field for you.
salutation: ""          # Herr / Frau, exactly as forms offer it
academic_title: ""
first_name: ""
last_name: ""
email: ""
phone: ""
street: ""
house_number: ""
postal_code: ""
city: ""
country: "Deutschland"
state: ""               # Bundesland, e.g. Baden-Württemberg (from her address)
birth_date: ""          # TT.MM.JJJJ
birth_place: ""
nationality: ""
linkedin: ""
xing: ""
github: ""
website: ""
german_level: ""         # GER level only, e.g. B2
english_level: ""        # GER level only, e.g. C1
language_statement_de: "" # one sentence on the language levels, approved by the person
disability: ""           # only an explicit user answer, e.g. No / Nein
highest_education: ""    # completed degree, subject, institution, grade and graduation year
current_employment: ""   # current position and employment period
start_date: ""          # earliest start, e.g. 01/12/2026 or "nach Absprache"
salary: ""              # Gehaltsvorstellung, e.g. "55.000 EUR brutto pro Jahr"
salary_max: ""          # upper end of a salary range field ("bis"), e.g. "60.000 EUR brutto pro Jahr"
notice_period: ""
relocation: ""           # verified relocation willingness
travel_willingness: ""   # verified travel willingness
driving_licence: ""      # verified licence class, if any
work_authorisation_text: "" # exact verified work-authorisation wording
"""

PROFILE_KEYS = tuple(
    line.split(":", 1)[0] for line in PROFILE_TEMPLATE.splitlines() if line and not line.startswith("#")
)
REQUIRED_PROFILE_KEYS = ("first_name", "last_name", "email")


class AutofillError(RuntimeError):
    pass


def load_profile(path: str | Path) -> dict[str, str]:
    profile_path = Path(path)
    if not profile_path.exists():
        raise AutofillError(
            f"Applicant profile not found: {profile_path}. Run 'jobfilter export-autofill --init-profile' "
            "and fill it in."
        )
    raw = yaml.safe_load(profile_path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise AutofillError(f"{profile_path} must contain key: value pairs")
    # Older builds wrote this metadata into the profile. It never grants confirmation.
    unknown = sorted(set(raw) - set(PROFILE_KEYS) - {"salary_status"})
    if unknown:
        raise AutofillError(f"Unknown profile keys in {profile_path}: {', '.join(unknown)}")
    profile = {key: str(raw.get(key) or "").strip() for key in PROFILE_KEYS}
    missing = [key for key in REQUIRED_PROFILE_KEYS if not profile[key]]
    if missing:
        raise AutofillError(f"Profile {profile_path} needs: {', '.join(missing)}")
    return profile


def init_profile(path: str | Path) -> bool:
    """Write the empty profile template. Never overwrites an existing profile."""
    profile_path = Path(path)
    if profile_path.exists():
        return False
    profile_path.parent.mkdir(parents=True, exist_ok=True)
    profile_path.write_text(PROFILE_TEMPLATE, encoding="utf-8")
    return True


def application_source(urls: Sequence[str]) -> str:
    """Employer-facing source name derived only from the package's original URLs."""
    joined = " ".join(str(url).casefold() for url in urls)
    for needle, label in (
        ("arbeitsagentur", "Bundesagentur für Arbeit"), ("xing", "XING"), ("linkedin", "LinkedIn"),
        ("indeed", "Indeed"), ("stepstone", "StepStone"),
    ):
        if needle in joined:
            return label
    # Jobs read from an employer's own career site or its applicant-tracking system.
    return "Karriereseite des Unternehmens" if joined.strip() else ""


def docx_paragraphs(path: str | Path) -> list[str]:
    with zipfile.ZipFile(path) as archive:
        root = etree.fromstring(archive.read("word/document.xml"))
    paragraphs = []
    for paragraph in root.iter(f"{W}p"):
        text = "".join(node.text or "" for node in paragraph.iter(f"{W}t"))
        paragraphs.append(" ".join(text.replace("\u00a0", " ").split()))
    return paragraphs


def letter_text(path: str | Path) -> str:
    """Cover letter from the salutation to the signature, for a form's free-text field."""
    paragraphs = docx_paragraphs(path)
    start = next((i for i, text in enumerate(paragraphs) if text.startswith(("Sehr geehrte", "Guten Tag", "Dear"))), 0)
    end = len(paragraphs)
    for index in range(start, len(paragraphs)):
        if paragraphs[index].startswith(("Mit freundlichen Grüßen", "Kind regards", "Best regards")):
            signature = next((j for j in range(index + 1, len(paragraphs)) if paragraphs[j]), index)
            end = signature + 1
            break
    blocks = [text for text in paragraphs[start:end] if text]
    return "\n\n".join(blocks)


def cv_text(path: str | Path) -> str:
    return "\n".join(text for text in docx_paragraphs(path) if text)


_MOJIBAKE = re.compile("[\u00c2-\u00f4][\u0080-\u00bf]{1,3}")


def repair_mojibake(text: str) -> str:
    """Undo UTF-8 text that an older fetch decoded as ISO-8859-1 (\"PrÃ¤sentation\")."""
    def fix(match: re.Match[str]) -> str:
        try:
            return match.group().encode("latin-1").decode("utf-8")
        except UnicodeError:
            return match.group()

    for _ in range(3):
        repaired = _MOJIBAKE.sub(fix, text)
        if repaired == text:
            break
        text = repaired
    return text


def convert_to_pdf(pairs: Sequence[tuple[Path, Path]], *, engine: str = "auto") -> str:
    """Convert (docx, pdf) pairs: Word on Windows, Word for Mac, then LibreOffice (``jobfilter/officepdf.py``)."""
    from .officepdf import PdfExportError, convert_to_pdf as office_convert
    try:
        return office_convert(pairs, engine=engine)
    except PdfExportError as error:
        raise AutofillError(str(error)) from error


def _needs_build(source: Path, target: Path) -> bool:
    return not target.exists() or target.stat().st_mtime < source.stat().st_mtime


def _hosts(urls: Iterable[str]) -> list[str]:
    hosts = []
    for url in urls:
        host = urlsplit(url).hostname or ""
        host = host.removeprefix("www.")
        if host and host not in hosts:
            hosts.append(host)
    return hosts


def _retry(action: Callable[[], object], attempts: int = 6) -> object:
    """Windows: OneDrive, the virus scanner or the browser can hold a file for a moment."""
    for attempt in range(attempts):
        try:
            return action()
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.5 * (attempt + 1))
    return None


def _copy_if_changed(source: Path, target: Path) -> None:
    """Copy only when the target is missing or different, so unchanged files are never touched."""
    if target.is_file() and filecmp.cmp(source, target, shallow=False):
        return
    target.parent.mkdir(parents=True, exist_ok=True)

    def copy() -> None:
        if target.exists():
            os.chmod(target, stat.S_IWRITE)  # a read-only copy cannot be replaced on Windows
        shutil.copy2(source, target)

    _retry(copy)


def _remove_stale(files_dir: Path, keep: set[Path]) -> list[str]:
    """Delete files that no open package uses any more. A file that stays locked is left for the next export."""
    left: list[str] = []
    for path in sorted(files_dir.rglob("*"), key=lambda item: len(item.parts), reverse=True):
        try:
            if path.is_file() and path not in keep:
                os.chmod(path, stat.S_IWRITE)
                path.unlink()
            elif path.is_dir() and not any(path.iterdir()):
                path.rmdir()
        except OSError:
            left.append(str(path))
    return left


def _combine_pdfs(sources: Sequence[Path], target: Path) -> bool:
    """Build one temporary upload PDF; return False only for malformed legacy test/input PDFs."""
    if not sources:
        return False
    newest = max(source.stat().st_mtime for source in sources)
    if target.is_file() and target.stat().st_mtime >= newest:
        return True
    try:
        from pypdf import PdfReader, PdfWriter
        writer = PdfWriter()
        for source in sources:
            for page in PdfReader(str(source)).pages:
                writer.add_page(page)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(".tmp.pdf")
        with temporary.open("wb") as stream:
            writer.write(stream)
        temporary.replace(target)
        return True
    except Exception:
        return False


def letter_review(folder: Path) -> dict[str, object]:
    """The actual hook decides which opening the employer will read. A standard letter is held (Output quality,
    2026-12-10: with three refused drafts the standard letter was exported and uploaded): ``letter_hold`` until the
    person chooses "Use the standard letter anyway" (manifest ``standard_letter_ok``) or writes it again."""
    # letter_check review (fix round, 2026-12-12): sentences the fact check doubts wait for "True, keep" or "Remove";
    # until none is left the letter and the CV are held, with one line why.
    from . import lettercheck
    marks = lettercheck.open_marks(folder)
    if marks:
        return {"letter_reason": lettercheck.summary(folder), "letter_hold": True, "letter_marks": marks}
    try:
        hook = json.loads((folder / "hook.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if isinstance(hook, dict) and hook.get("source") == "agent":
        # Writer B (2026-12-12): no standard letter; uploads wait only while a marked sentence or a field is open.
        from .agentwriter import hold
        held = hold(folder)
        return ({"letter_reason": held["writer_reason"], "letter_hold": True, "writer_open": held["writer_open"],
                 "writer_marks": held["writer_marks"]} if held else {})
    if isinstance(hook, dict) and hook.get("source") == "standard":
        try:
            manifest = json.loads((folder / "application.json").read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            manifest = {}
        return {"letter_reason": hook.get("letter_reason") or "The package uses the standard opening.",
                "letter_hold": not manifest.get("standard_letter_ok")}
    return {}


def indexed_uploads(config, applicant_status: str):
    """The upload files of the attachment index (setting attachment_index), built where the export builds them, for
    the e-mail draft. None when the setting is off or the index does not fit the folder: the allowlist applies."""
    if not getattr(config, "attachment_index", False):
        return None
    from .attachments import AttachmentError, build_uploads, index_status, load_index
    docs = Path(config.job_documents_dir)
    try:
        index = load_index(config.attachment_index_path)
        if index_status(index, docs).problems:
            return None
        profile = load_profile(config.applicant_profile_path)
    except (AttachmentError, AutofillError):
        return None
    person = (str(config.applicant_file_stem or "").strip() or f"{profile['first_name']}_{profile['last_name']}").replace(" ", "_")
    target = Path(config.autofill_extension_dir) / "data" / "files" / "_index" / (applicant_status or "none")
    return build_uploads(index, docs, target, person, applicant_status)


def export_autofill(
    output_dir: str | Path,
    profile_path: str | Path,
    extension_dir: str | Path,
    *,
    only_ids: Iterable[str] = (),
    make_pdf: bool = True,
    rebuild_pdf: bool = False,
    attachment_order: Sequence[str] = (),
    attachment_names: Sequence[str] | None = None,
    residence_attachment_names: Sequence[str] = (),
    pdf_engine: str = "auto",
    converter: Callable[[Sequence[tuple[Path, Path]]], str] | None = None,
    attachments_dir: str | Path | None = None,
    current_id: str = "",
    keep_ids: Iterable[str] = (),
    cv_pending_ids: Iterable[str] = (),
    window_limit: int = 6,
    applicant_file_stem: str = "",
    workbook_path: str | Path | None = None,
    database_path: str | Path | None = None,
    answer_bank_path: str | Path | None = None,
    backfill_descriptions: bool = True,
    cv_data_path: str | Path | None = None,
    form_agent: bool = False,
    attachment_index: str | Path | None = None,
    ats_match: bool = False,
    extension_mode: str = "full",
    salary_docs: Path | None = None,
    gate_config=None,
) -> dict[str, object]:
    """Create the PDFs of every open package and write the extension's data folder.
    ``extension_mode`` "uploads" (Track B): the extension only puts files into file fields (Claude in Chrome fills
    the rest); "full": it fills the form as before.

    General attachments come from ``attachments_dir`` (the one original folder); a package folder
    of an older version may still hold its own copies. Restricted residence documents are published
    separately and are never included in general or combined application PDFs.
    ``cv_data_path`` (only with the setting extended_form_filling) adds the structured CV data for
    work-experience, education, skill and language entries; a missing or invalid file is reported
    to the extension and in the result, it never stops the export. ``form_agent`` (setting form_agent, only with the
    CV data) tells the extension to run the form agent (extension/agent.js).
    With ``ats_match``, a package without keyword confirmation exports its profile and attachments, with both
    application PDFs held back.
    ``attachment_index`` (setting attachment_index: the path of Job App Docs/anlagen.yaml) sends the attachments by
    category instead of the allowlist: one file per category, per pair of categories and all of them combined, built
    from the confirmed entries of the index (jobfilter/attachments.py), and the ID documents the person allowed, for
    form fields that explicitly ask for them only. An index that does not fit the folder (a new or changed file, pages
    without an entry) is not used: the allowlist applies, and the result says why.
    """
    profile = load_profile(profile_path)
    bank: dict = {}
    if answer_bank_path:
        from .answerbank import load_bank
        bank = load_bank(answer_bank_path)
        facts = bank.get("facts", {})
        # The user's explicit bank wording wins. Values stay plain because filler.js formats
        # dates and numeric salary fields from their actual HTML attributes and labels.
        for key in ("start_date", "salary", "relocation", "travel_willingness", "driving_licence", "work_authorisation_text", "other_languages"):
            wording = facts.get(key, {}) if isinstance(facts, dict) else {}
            value = str((wording or {}).get("de") or (wording or {}).get("en") or "").strip()
            if value:
                profile[key] = value
    from .profilecheck import salary_confirmed
    confirmed_salary = salary_confirmed(salary_docs or Path(profile_path).parent)
    provisional_digits = re.sub(r"\D", "", profile.get("salary", "")) if not confirmed_salary else ""
    if not confirmed_salary:
        profile.pop("salary", None)
        profile.pop("salary_expectation", None)
    destination = Path(output_dir)
    backfill = backfill_full_descriptions(destination, workbook_path, database_path) if backfill_descriptions \
        else {"full": 0, "excerpt": 0, "unchanged": 0}
    extension = Path(extension_dir)
    if not (extension / "manifest.json").exists():
        raise AutofillError(f"Extension folder not found: {extension}")
    order = [str(name) for name in attachment_order]
    configured_names = None if attachment_names is None else [str(name) for name in attachment_names]
    residence_names = [str(name) for name in residence_attachment_names]
    shared_attachments = Path(attachments_dir) if attachments_dir else None
    indexed: dict[str, object] = {}
    index_state = "off"
    # A typed list that cannot be used yet (not confirmed, a file changed): nothing of it is sent, and each package
    # says so, so the form result and the quality record name what is missing.
    typed_waiting: list[str] = []
    if attachment_index is not None:
        from .attachments import AttachmentError, index_status, load_index
        docs_root = shared_attachments.parent if shared_attachments else Path(attachment_index).parent
        try:
            index = load_index(attachment_index)
            problems = index_status(index, docs_root).problems
        except AttachmentError as error:
            problems = [str(error)]
        if problems:
            index_state = "not used: " + "; ".join(problems[:3]) + ("; ..." if len(problems) > 3 else "")
            from .attachtypes import missing as typed_missing, typed as is_typed
            if "index" in locals() and is_typed(index):
                typed_waiting = [f"{line}, not sent" for line in typed_missing(index)] or \
                    ["Unterlagen_gesamt.pdf: attachment list not confirmed in setup, not sent"]
        else:
            indexed = {"index": index, "docs": docs_root, "built": {}}
            index_state = "ok"
            residence_names = []  # the index decides; restricted documents come only from it
    missing_residence = [
        name for name in residence_names
        if shared_attachments is None or not (shared_attachments / name).is_file()
    ]
    if missing_residence:
        raise AutofillError("Restricted residence attachment(s) not found: " + ", ".join(missing_residence))
    only = {str(value).strip().lower() for value in only_ids if str(value).strip()}
    person = (applicant_file_stem.strip() or f"{profile['first_name']}_{profile['last_name']}").replace(" ", "_")
    cv_name = f"Lebenslauf_{person}.pdf"
    letter_name = f"Anschreiben_{person}.pdf"

    selected: list[tuple[Path, dict[str, object]]] = []
    for manifest_path in sorted(destination.glob("*/application.json"), key=lambda item: item.parent.name.casefold()):
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        application_id = str(manifest.get("application_id", "")).lower()
        if only and application_id not in only:
            continue
        if is_legacy_manifest(manifest) or manifest.get("submission_status") not in OPEN_STATUSES:
            continue
        folder = manifest_path.parent
        if gate_config is not None and extension_mode == "uploads":
            from .gate import refresh_record, submission_allowed
            refresh_record(folder, gate_config)
            if not submission_allowed(folder, gate_config, "fill")[0]:
                continue
        if not (folder / str(manifest.get("selected_cv", ""))).is_file():
            continue
        selected.append((folder, manifest))

    sheet_order = {name: index for index, name in enumerate(("PRIORITY", "DE Required", "INDUSTRY-PhD", "REVIEW"))}
    def score(item):
        folder, manifest = item
        try: points = float(manifest.get("score") or 0)
        except (TypeError, ValueError): points = 0
        return (
            0 if str(manifest.get("board") or "").casefold() == "manual" else 1,
            sheet_order.get(str(manifest.get("source_sheet") or ""), 99), -points, folder.name.casefold(),
        )
    from . import queueorder
    if queueorder.current() == "chance":
        # The queue's order: manual jobs, then the chance of being invited.
        selected.sort(key=lambda item: queueorder.chance_key(item[1], item[0].name))
    else:
        selected.sort(key=score)
    writing_cv = {str(item).casefold() for item in cv_pending_ids}
    # The job being opened and the jobs made ready for a form a moment ago: their combined PDFs are built.
    current_keys = {str(value).casefold() for value in [current_id, *keep_ids] if str(value).strip()}
    # The whole queue's size, for the extension's panel ("6 of 10 shown"; Forms fix, HQ 2026-12-12).
    queue_total = len(selected) if not only else 0
    if not only and window_limit > 0:
        # Winnability 3 (Farzad, 2026-12-10): the window holds the first ``window_limit`` packages of the queue's
        # order; the package being opened (``current_id``) is added on top when it is further down, so every open
        # package can be opened without pushing one of the first ones out.
        head = selected[:window_limit]
        # ``keep_ids``: the jobs made ready for a form a moment ago (one daily run's session fills several forms; Track B
        # fault of 2026-12-13: only the last one stayed in the data and the extension did not know the others).
        wanted = [str(value).casefold() for value in [current_id, *keep_ids] if str(value).strip()]
        inside = {str(item[1].get("application_id") or "").casefold() for item in head}
        for key in dict.fromkeys(wanted):
            if key not in inside:
                head += [item for item in selected[window_limit:]
                         if str(item[1].get("application_id") or "").casefold() == key][:1]
                inside.add(key)
        selected = head
    pairs: list[tuple[Path, Path]] = []
    # Each PDF is made under a new name and then moved into place (Track B, HQ 2026-12-12: OneDrive or a viewer can
    # hold the old PDF); when the old one stays locked, the new one keeps a new name for this export.
    final_of: dict[Path, Path] = {}
    for folder, manifest in selected:
        sources = [(manifest["selected_cv"], cv_name)]
        if (not (ats_match and not manifest.get("confirmed_at"))
                and manifest.get("submission_status") != "needs_hook" and manifest.get("cover_letter")
                and (folder / str(manifest["cover_letter"])).is_file()):
            sources.append((manifest["cover_letter"], letter_name))
        for source_name, target_name in sources:
            source, target = folder / str(source_name), folder / target_name
            if rebuild_pdf or _needs_build(source, target):
                temporary = target.with_name(f"{target.stem}.new{os.getpid()}.pdf")
                pairs.append((source, temporary))
                final_of[temporary] = target
    engine = "skipped"
    conversion_started = time.perf_counter()
    if make_pdf:
        engine = (converter or (lambda items: convert_to_pdf(items, engine=pdf_engine)))(pairs)
    conversion_seconds = time.perf_counter() - conversion_started
    placed: dict[Path, Path] = {}
    for temporary, target in final_of.items():
        if not temporary.is_file():
            continue
        try:
            from .agentwriter import place
            placed[target] = place(temporary, target)
        except OSError:
            placed[target] = temporary     # neither name could be used: this export uses the new file as it is
    try:
        from .metrics import append_jsonl
        append_jsonl(destination.parent / "timings.jsonl", {
            "time": datetime.now().astimezone().isoformat(timespec="seconds"), "task": "export",
            "step": "pdf-conversion", "seconds": round(conversion_seconds, 3), "items": len(pairs),
            "seconds_per_document": round(conversion_seconds / len(pairs), 3) if pairs else 0,
        })
    except OSError:
        pass

    data_dir = extension / "data"
    files_dir = data_dir / "files"
    files_dir.mkdir(parents=True, exist_ok=True)
    # Files are updated in place, never by deleting the folder: on Windows a folder that OneDrive,
    # the virus scanner or the browser holds for a moment cannot be deleted.
    published: set[Path] = set()

    def publish(source: Path, relative: str, upload_name: str) -> dict[str, str]:
        target = data_dir / relative
        if target not in published:
            _copy_if_changed(source, target)
            published.add(target)
        return {"path": f"data/{relative}", "name": upload_name, "disk_path": str(source), "size": source.stat().st_size}

    def built(path: Path) -> dict[str, object]:
        # Files of the attachment index are written straight into the extension's data folder.
        published.add(path)
        return {"path": f"data/{path.relative_to(data_dir).as_posix()}", "name": path.name, "disk_path": str(path),
                "size": path.stat().st_size}

    def index_uploads(status: str):
        from .attachments import build_uploads
        if status not in indexed["built"]:
            folder = files_dir / "_index" / (status or "none")
            uploads = build_uploads(indexed["index"], indexed["docs"], folder, person, status)
            published.add(folder / ".stamp.json")
            indexed["built"][status] = uploads
        return indexed["built"][status]

    packages = []
    missing_pdf = []
    for folder, manifest in selected:
        application_id = str(manifest["application_id"])
        cv_pdf, letter_pdf = placed.get(folder / cv_name, folder / cv_name), placed.get(folder / letter_name, folder / letter_name)
        keywords_pending = bool(ats_match and not manifest.get("confirmed_at"))
        needs_hook = manifest.get("submission_status") == "needs_hook"
        review = letter_review(folder)
        cv_pending = (keywords_pending or application_id.casefold() in writing_cv
                      or (ats_match and needs_hook and not manifest.get("cv_final") and (folder / "cv_tailoring.json").is_file())
                      # a CV line the fact check doubts waits for the person too (letter_check review, 2026-12-12)
                      or any(str(mark.get("part") or "").startswith("cv:") for mark in review.get("letter_marks") or []))
        letter_pending = (keywords_pending or (ats_match and cv_pending) or needs_hook
                          or not (folder / str(manifest.get("cover_letter") or "")).is_file()
                          or bool(review.get("letter_hold")))
        if not letter_pending and provisional_digits:
            draft = letter_text(folder / str(manifest["cover_letter"]))
            letter_pending = provisional_digits in re.sub(r"\D", "", draft)
        if not cv_pdf.exists() or (not letter_pending and not letter_pdf.exists()):
            missing_pdf.append(application_id)
            continue
        urls = [str(manifest.get(key) or "") for key in ("application_url", "external_url", "url")]
        urls = [url for index, url in enumerate(urls) if url and url not in urls[:index]]
        attachments = []
        indexed_package: dict[str, object] = {}
        id_documents: list[dict[str, object]] = []
        uploads = None
        if indexed:
            uploads = index_uploads(str(manifest.get("applicant_status") or ""))
            attachments = [built(path) for path in uploads.categories.values()]
            if not attachments and uploads.combined:
                attachments = [built(uploads.combined)]   # typed index with Unterlagen_gesamt.pdf only
            indexed_package = {
                "attachment_mode": "index",
                "attachment_categories": {category: built(path) for category, path in uploads.categories.items()},
                "attachment_sets": {key: built(path) for key, path in uploads.sets.items()},
                "attachments_left_out": list(uploads.left_out),
            }
            from .attachtypes import typed as typed_index
            if typed_index(indexed["index"]):
                # Typed index (2026-12-13): the separate files, for a field that asks for exactly one type.
                indexed_package["attachment_types"] = {key: built(path) for key, path in uploads.types.items()}
            residence_documents = [built(path) | {"kind": kind} for kind, path in uploads.restricted if kind == "residence"]
            id_documents = [built(path) | {"kind": kind} for kind, path in uploads.restricted if kind != "residence"]
        else:
            names = list(configured_names) if configured_names is not None else [str(name) for name in manifest.get("attachments", [])]
            # Forms often cap the number of extra files: the configured order decides which go first.
            names.sort(key=lambda name: order.index(name) if name in order else len(order))
            for name in names:
                source = folder / "Attachements" / str(name)
                if attachments_dir and (Path(attachments_dir) / str(name)).is_file():
                    source = Path(attachments_dir) / str(name)
                if source.is_file():
                    from .pdfopt import upload_pdf
                    attachments.append(publish(upload_pdf(source), f"files/_attachments/{name}", str(name)))
            residence_documents = [
                publish(shared_attachments / name, f"files/_restricted/{name}", str(name))
                for name in residence_names
            ] if shared_attachments else []
        combined_name = f"Bewerbungsunterlagen_{person}.pdf"
        combined_target = files_dir / application_id / combined_name
        # Restricted documents are never part of a combined file: with the index the combined attachments file holds
        # the upload categories only.
        if uploads is not None:
            everything = [uploads.combined] if uploads.combined else []
        else:
            everything = [Path(str(item["disk_path"])) for item in attachments]
        # The CV first, then the letter, then the attachments (Output quality review, 2026-12-11, decision b: a form
        # with one upload field gets this file; the CV comes first and is never replaced).
        combined_sources = [cv_pdf, letter_pdf, *everything]
        combined = None
        is_current = application_id.casefold() in current_keys
        if is_current and not letter_pending and _combine_pdfs(combined_sources, combined_target):
            published.add(combined_target)
            combined = {
                "path": f"data/files/{application_id}/{combined_name}", "name": combined_name,
                "disk_path": str(combined_target), "size": combined_target.stat().st_size,
            }
        letter_cv_combined = None
        letter_cv_name = f"Anschreiben_und_Lebenslauf_{person}.pdf"
        letter_cv_target = files_dir / application_id / letter_cv_name
        if is_current and not letter_pending and _combine_pdfs([letter_pdf, cv_pdf], letter_cv_target):
            published.add(letter_cv_target)
            letter_cv_combined = {
                "path": f"data/files/{application_id}/{letter_cv_name}", "name": letter_cv_name,
                "disk_path": str(letter_cv_target), "size": letter_cv_target.stat().st_size,
            }
        # The CV's own upload field on a form with no letter field: the CV first, then the letter (Output quality,
        # 2026-12-10: the letter-first file put the letter where the employer's system reads the CV).
        cv_letter_combined = None
        cv_letter_name = f"Lebenslauf_und_Anschreiben_{person}.pdf"
        cv_letter_target = files_dir / application_id / cv_letter_name
        if is_current and not letter_pending and _combine_pdfs([cv_pdf, letter_pdf], cv_letter_target):
            published.add(cv_letter_target)
            cv_letter_combined = {
                "path": f"data/files/{application_id}/{cv_letter_name}", "name": cv_letter_name,
                "disk_path": str(cv_letter_target), "size": cv_letter_target.stat().st_size,
            }
        attachments_combined = None
        if uploads is not None:
            attachments_combined = built(uploads.combined) if uploads.combined else None
        elif len(attachments) == 1:
            attachments_combined = attachments[0]
        elif attachments:
            extras_name = f"Anlagen_{person}.pdf"
            extras_target = files_dir / application_id / extras_name
            if _combine_pdfs([Path(str(item["disk_path"])) for item in attachments], extras_target):
                published.add(extras_target)
                attachments_combined = {
                    "path": f"data/files/{application_id}/{extras_name}", "name": extras_name,
                    "disk_path": str(extras_target), "size": extras_target.stat().st_size,
                }
        brief_path = folder / "letter_brief.json"
        brief = json.loads(brief_path.read_text(encoding="utf-8")) if brief_path.exists() else {}
        package = {
            "id": application_id,
            "title": manifest.get("title", ""),
            "employer": manifest.get("employer", ""),
            "location": manifest.get("location", ""),
            "status": manifest.get("submission_status", ""),
            **review,
            "applicant_status": manifest.get("applicant_status", ""),
            "graduation_date": manifest.get("graduation_date", ""),
            "letter_error": manifest.get("letter_error", ""),
            "confirmed_at": manifest.get("confirmed_at", ""),
            "queue_rank": manifest.get("queue_rank", 0),
            "urls": urls,
            "hosts": _hosts(urls),
            "folder": str(folder),
            **({"cv": publish(cv_pdf, f"files/{application_id}/{cv_name}", cv_name)} if not cv_pending else {}),
            "letter_pending": letter_pending,
            "cv_pending": cv_pending,
            "keywords_pending": keywords_pending,
            "attachments": attachments,
            "residence_documents": residence_documents,
            **({**indexed_package, "id_documents": id_documents} if uploads is not None else {}),
            **({"attachments_left_out": typed_waiting} if uploads is None and typed_waiting else {}),
            "combined": combined,
            "letter_cv_combined": letter_cv_combined,
            "cv_letter_combined": cv_letter_combined,
            "attachments_combined": attachments_combined,
            "letter_text": "" if letter_pending else letter_text(folder / str(manifest["cover_letter"])),
            # Sentences of the letter the fact check marked (letter_brief.json "proof_warnings"): the extension never
            # writes such a letter as text into a form (Forms fix, HQ 2026-12-12).
            "letter_marked": sum(len(items) if isinstance(items, list) else 1
                                 for items in (brief.get("proof_warnings") or {}).values()),
            "cv_text": cv_text(folder / str(manifest["selected_cv"])),
            "job_excerpt": repair_mojibake(str(brief.get("ad_text") or ""))[:2500],
            "job_description": repair_mojibake(str(brief.get("ad_text_full") or brief.get("ad_text") or ""))[:15000],
            "job_description_source": str(brief.get("ad_text_full_source") or "excerpt"),
            "source": application_source(urls),
        }
        if not letter_pending:
            package["letter"] = publish(letter_pdf, f"files/{application_id}/{letter_name}", letter_name)
        packages.append(package)
    packages.sort(key=lambda item: (int(item["queue_rank"] or 0), str(item["id"])))
    payload = {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "profile": profile,
        "salary_confirmed": confirmed_salary,
        "packages": packages,
        "queue_total": max(queue_total, len(packages)) if queue_total else 0,
        "mode": "uploads" if extension_mode == "uploads" else "full",
    }
    if attachment_index is not None:
        from .attachtypes import attachments_key
        payload["attachments_key"] = attachments_key(attachment_index, docs_root)
    cv_data = "off"
    if cv_data_path is not None:
        from .cvdata import CvDataError, load_cv_data
        form: dict[str, object] = {"extended": True, "cv": None, "cv_error": ""}
        try:
            form["cv"] = load_cv_data(cv_data_path, tier2_skills=bank.get("tier2_skills") or (), profile=profile)
            cv_data = "ok"
        except CvDataError as error:
            form["cv_error"] = cv_data = str(error)
        if form_agent:
            form["agent"] = True
        payload["form"] = form
    text = json.dumps(payload, ensure_ascii=False, indent=1)
    from .safeio import atomic_write_text
    atomic_write_text(data_dir / "data.json", text)
    stale_left = _remove_stale(files_dir, published)
    return {
        "stale_left": stale_left,
        "packages": [item["id"] for item in packages],
        "converted": len(pairs) if make_pdf else 0,
        "engine": engine,
        "conversion_seconds": round(conversion_seconds, 3),
        "seconds_per_document": round(conversion_seconds / len(pairs), 3) if pairs else 0,
        "missing_pdf": missing_pdf,
        "data_file": data_dir / "data.json",
        "description_backfill": backfill,
        "cv_data": cv_data,
        "attachment_index": index_state,
        "attachments_left_out": sorted({reason for done in indexed.get("built", {}).values() for reason in done.left_out}),
    }
