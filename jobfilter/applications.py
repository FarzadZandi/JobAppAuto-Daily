from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import sqlite3
import unicodedata
import webbrowser
import zipfile
from collections import Counter
from dataclasses import asdict, dataclass, fields, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Collection, Iterable, Mapping, Sequence

import yaml
from lxml import etree
from openpyxl import load_workbook

from .config import APPLICATION_FORMATS
from .germantext import application_subject
from .cvbuild import HEADINGS as CV_HEADINGS
from .github_projects import Project, select_projects
from .store import canonicalize_url
from .known import KnownPositions
from .safeio import atomic_write_json, atomic_write_text
from .safeio import discard as _discard, move as _move


APPLICATION_SHEET_ORDER = ("PRIORITY", "DE Required", "INDUSTRY-PhD", "REVIEW")
FULL_TIME_VALUE = APPLICATION_FORMATS["vollzeit"]
OTHER_WORKBOOK_NAME = "jobs_other.xlsx"  # every format except full-time; written next to jobs_vollzeit.xlsx
WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
XML_NS = "http://www.w3.org/XML/1998/namespace"
NS = {"w": WORD_NS}
MISSING_EVIDENCE = "[FEHLT: Bewerber muss dies liefern]"
APPLICATION_STATUSES = (
    "needs_hook", "not_submitted", "approved", "opened", "submitted",
    "skipped", "failed", "expired",
)
MANIFEST_VERSION = 2
# Target status -> statuses it may be reached from. "needs_hook" is set only by
# prepare-applications, never by hand.
STATUS_TRANSITIONS: dict[str, frozenset[str]] = {
    "approved": frozenset({"not_submitted"}),
    "opened": frozenset({"approved"}),
    "submitted": frozenset({"approved", "opened"}),
    "failed": frozenset({"approved", "opened"}),
    # "submitted" is accepted only as an explicit correction of a mistaken
    # confirmation. The app asks for confirmation before using this path.
    "not_submitted": frozenset({"needs_hook", "opened", "failed", "skipped", "submitted"}),
    "skipped": frozenset({"needs_hook", "not_submitted", "approved", "opened", "failed"}),
    "expired": frozenset({"needs_hook", "not_submitted", "approved", "opened", "failed"}),
    "needs_hook": frozenset(),
}
LEGACY_ALLOWED_STATUSES = frozenset({"expired", "skipped"})
PROTECTED_STATUSES = frozenset({"opened", "submitted"})


def is_legacy_manifest(manifest: Mapping[str, object]) -> bool:
    """Packages built before the evidence-only letter builder must not be sent."""
    if int(_number(manifest.get("manifest_version"))) >= MANIFEST_VERSION:
        return False
    return (
        "application_url" not in manifest
        or _text(manifest.get("submission_mode")) == "manual_or_authorized_integration"
    )


@dataclass(frozen=True)
class ApplicationJob:
    queue_rank: int
    source_sheet: str
    score: float
    band: str
    title: str
    employer: str
    location: str
    posted: str
    deadline: str
    board: str
    url: str
    external_url: str
    primary_cv_family: str
    secondary_cv_family: str
    family_hits: str
    analysis_task_hits: str
    method_hits: str
    tool_hits: str
    language_flags: str
    full_text: str
    employment_format: str = ""
    # Filter quality (2026-12-11): the lists' staffing-agency mark and other flags ("NO AD TEXT: ...").
    staffing_agency: bool = False
    other_flags: str = ""

    @property
    def application_url(self) -> str:
        return self.external_url or self.url


def _text(value: object) -> str:
    return str(value or "").strip()


def _number(value: object) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


GERMAN_MONTHS = {
    "januar": 1, "jan": 1, "jaenner": 1, "februar": 2, "feb": 2,
    "marz": 3, "maerz": 3, "mar": 3, "maer": 3, "mrz": 3,
    "april": 4, "apr": 4, "mai": 5, "juni": 6, "jun": 6,
    "juli": 7, "jul": 7, "august": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9,
    "oktober": 10, "okt": 10, "november": 11, "nov": 11,
    "dezember": 12, "dez": 12,
}
_ISO_DATE = re.compile(r"(?<!\d)(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)")
_NUMERIC_DATE = re.compile(r"(?<!\d)(\d{1,2})[./](\d{1,2})[./](\d{4}|\d{2})(?!\d)")
_WORD_DATE = re.compile(r"(?<!\d)(\d{1,2})\.?\s*([A-Za-zÄÖÜäöüß]+)\.?\s+(\d{4})(?!\d)")


def _date_value(value: object) -> date | None:
    """Parse ISO, DD.MM.YYYY, DD.MM.YY, DD/MM/YYYY and "18. Oktober 2026" style dates."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = _text(value)
    if not text:
        return None
    match = _ISO_DATE.search(text)
    if match:
        try:
            return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            pass
    match = _NUMERIC_DATE.search(text)
    if match:
        year = int(match.group(3))
        if len(match.group(3)) == 2:
            year += 2000
        try:
            return date(year, int(match.group(2)), int(match.group(1)))
        except ValueError:
            pass
    for match in _WORD_DATE.finditer(text):
        month_name = (
            unicodedata.normalize("NFKD", match.group(2).replace("ä", "ae").replace("Ä", "Ae"))
            .encode("ascii", "ignore").decode("ascii").casefold()
        )
        if month_name in GERMAN_MONTHS:
            try:
                return date(int(match.group(3)), GERMAN_MONTHS[month_name], int(match.group(1)))
            except ValueError:
                return None
    return None


def _is_expired(posted: object, deadline: object, *, today: date, max_age_days: int) -> bool:
    posted_date = _date_value(posted)
    deadline_date = _date_value(deadline)
    return bool(
        (deadline_date is not None and deadline_date < today)
        or (posted_date is not None and posted_date < today - timedelta(days=max_age_days))
    )


def load_application_jobs(
    workbook_path: str | Path,
    *,
    limit: int | None = None,
    max_age_days: int = 21,
    today: date | None = None,
    employment_format: str | Collection[str] | None = FULL_TIME_VALUE,
) -> list[ApplicationJob]:
    """Read fresh candidates, then rank by sheet, score, and deadline.

    ``employment_format`` is one employment_format label, a collection of labels, or None for every format.
    """
    path = Path(workbook_path)
    if not path.exists():
        raise FileNotFoundError(f"Application workbook does not exist: {path}")
    if limit is not None and limit < 1:
        raise ValueError("limit must be positive")
    if max_age_days < 1:
        raise ValueError("max_age_days must be positive")
    today = today or date.today()
    wanted = None if employment_format is None else (
        {employment_format} if isinstance(employment_format, str) else set(employment_format)
    )
    workbook = load_workbook(path, read_only=True, data_only=True)
    jobs: list[ApplicationJob] = []
    seen: set[str] = set()
    try:
        for sheet_name in APPLICATION_SHEET_ORDER:
            if sheet_name not in workbook.sheetnames:
                continue
            sheet = workbook[sheet_name]
            rows = sheet.iter_rows(values_only=True)
            header_values = next(rows, ())
            headers = [_text(value) for value in header_values]
            for values in rows:
                record = {header: value for header, value in zip(headers, values) if header}
                if wanted is not None and _text(record.get("employment_format")) not in wanted:
                    continue
                url = _text(record.get("url"))
                title = _text(record.get("title"))
                if not url or not title or _is_expired(
                    record.get("posted"), record.get("deadline"),
                    today=today, max_age_days=max_age_days,
                ):
                    continue
                key = canonicalize_url(url)
                if key in seen:
                    continue
                seen.add(key)
                jobs.append(ApplicationJob(
                    queue_rank=0,
                    source_sheet=sheet_name,
                    score=_number(record.get("score")),
                    band=_text(record.get("band")),
                    title=title,
                    employer=_text(record.get("employer")),
                    location=_text(record.get("location")),
                    posted=_text(record.get("posted")),
                    deadline=_text(record.get("deadline")),
                    board=_text(record.get("board")),
                    url=url,
                    external_url=_text(record.get("external_url")),
                    primary_cv_family=_text(record.get("primary_cv_family")),
                    secondary_cv_family=_text(record.get("secondary_cv_family")),
                    family_hits=_text(record.get("family_hits")),
                    analysis_task_hits=_text(record.get("analysis_task_hits")),
                    method_hits=_text(record.get("method_hits")),
                    tool_hits=_text(record.get("tool_hits")),
                    language_flags=_text(record.get("language_flags")),
                    full_text=_text(record.get("full_text")),
                    employment_format=_text(record.get("employment_format")),
                    staffing_agency=str(record.get("is_staffing_agency") or "").casefold() in {"true", "1", "yes"},
                    other_flags=_text(record.get("other_flags")),
                ))
    finally:
        workbook.close()
    jobs.sort(key=_queue_sort_key)
    ranked = [replace(job, queue_rank=index) for index, job in enumerate(jobs, 1)]
    return ranked[:limit] if limit is not None else ranked


def _queue_sort_key(job: ApplicationJob) -> tuple[object, ...]:
    sheet_rank = {name: index for index, name in enumerate(APPLICATION_SHEET_ORDER)}
    return (
        sheet_rank[job.source_sheet], -job.score,
        _date_value(job.deadline) or date.max,
        -(_date_value(job.posted) or date.min).toordinal(),
    )


def application_workbooks(workbook_path: str | Path) -> tuple[Path, ...]:
    """The two job lists: application_workbook (full-time) and jobs_other.xlsx next to it."""
    primary = Path(workbook_path)
    other = primary.with_name(OTHER_WORKBOOK_NAME)
    return (primary,) if other == primary else (primary, other)


def load_application_queue(
    workbook_path: str | Path,
    *,
    formats: Iterable[str] | None = ("vollzeit",),
    max_age_days: int = 21,
    today: date | None = None,
) -> list[ApplicationJob]:
    """Fresh jobs of the chosen formats (names from APPLICATION_FORMATS) from both job lists, ranked together.

    ``formats=None`` takes every format (rebuilds and manual selection). The full-time list must exist;
    jobs_other.xlsx is read only when it exists and a chosen format can be in it, so the default
    ``("vollzeit",)`` reads the full-time list alone, as before.
    """
    labels = None if formats is None else {APPLICATION_FORMATS[name] for name in formats}
    primary, *others = application_workbooks(workbook_path)
    paths = [primary]
    if labels is None or labels - {FULL_TIME_VALUE}:
        paths.extend(path for path in others if path.exists())
    jobs: list[ApplicationJob] = []
    seen: set[str] = set()
    for path in paths:
        for job in load_application_jobs(path, max_age_days=max_age_days, today=today, employment_format=labels):
            key = canonicalize_url(job.url)
            if key not in seen:
                seen.add(key)
                jobs.append(job)
    jobs.sort(key=_queue_sort_key)
    return [replace(job, queue_rank=index) for index, job in enumerate(jobs, 1)]


def _family_code(job: ApplicationJob) -> str:
    for value in (job.primary_cv_family, job.secondary_cv_family):
        match = re.search(r"\bB(0[1-9]|1[0-9]|20)\b", value, re.IGNORECASE)
        if match:
            return f"B{match.group(1)}"
    raise ValueError(f"No the configured CV families CV family is assigned to {job.title!r}")


def _slug(value: str, *, maximum: int = 48) -> str:
    normalized = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    normalized = re.sub(r"[^A-Za-z0-9]+", "-", normalized).strip("-").lower()
    return (normalized or "job")[:maximum].rstrip("-")


_GENDER_TAG = re.compile(r"\s*\((?:[mwdfxgn]\s*/\s*){1,3}[mwdfxgn]\)|\s*\((?:all genders|gn\*?|gn)\)|"
                         r"\s*\b[mwd]\s*/\s*[mwd]\s*/\s*[mwd]\b", re.I)


def package_folder_name(employer: str, title: str, *, maximum: int = 90) -> str:
    """"Company - Job" (Farzad, 2026-12-18: she finds her CV and letter by the application's name). Letters of
    any language, digits, spaces and . _ - only; the gender tag "(m/w/d)" and other signs are left out."""
    def clean(value: str) -> str:
        value = _GENDER_TAG.sub("", str(value or "")).replace("&", " und ")
        value = re.sub(r"[^\w .\-]+", " ", value, flags=re.UNICODE).replace("_", " ")
        return " ".join(value.split()).strip(" .-")
    company, job = clean(employer) or "Arbeitgeber", clean(title) or "Stelle"
    name = f"{company} - {job}"
    return name[:maximum].rstrip(" .-")


def package_folders(destination: Path) -> dict[str, Path]:
    """Every package folder by its application ID, read from application.json (the folder name holds no ID)."""
    found: dict[str, Path] = {}
    for manifest_path in Path(destination).glob("*/application.json"):
        try:
            application_id = str(json.loads(manifest_path.read_text(encoding="utf-8-sig")).get("application_id") or "")
        except (OSError, ValueError):
            continue
        if application_id:
            found[application_id] = manifest_path.parent
    return found


def new_package_folder(destination: Path, employer: str, title: str) -> Path:
    """A free folder "Company - Job", or "Company - Job 2" and so on when that name is taken."""
    base = package_folder_name(employer, title)
    folder, number = Path(destination) / base, 2
    while folder.exists():
        folder, number = Path(destination) / f"{base} {number}", number + 1
    return folder


def _clean_german(value: str) -> str:
    return " ".join(value.replace(" — ", ", ").replace(" – ", ", ").split())


def _lowercase_first(value: str) -> str:
    value = _clean_german(value)
    match = re.match(r"(?P<prefix>[^A-Za-zÄÖÜäöüß]*)(?P<word>[A-Za-zÄÖÜäöüß]+)", value)
    if not match:
        return value
    function_words = {
        "der", "die", "das", "den", "dem", "ein", "eine", "bei", "mit", "für", "in", "im",
        "als", "seit", "durch", "nach", "auf", "an", "wenn", "da", "weil", "während",
        "mein", "meine", "ich",
    }
    word = match.group("word")
    if word.casefold() in function_words:
        index = match.start("word")
        return value[:index] + word[0].lower() + value[index + 1:]
    return value


def load_paragraph_bank(path: str | Path, families: tuple[str, ...] | None = None) -> dict[str, tuple[str, str]]:
    bank_path = Path(path)
    if not bank_path.exists():
        raise FileNotFoundError(f"Cover-letter paragraph bank does not exist: {bank_path}")
    raw = yaml.safe_load(bank_path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, Mapping):
        raise ValueError("Cover-letter paragraph bank must be a mapping")
    result: dict[str, tuple[str, str]] = {}
    expected = families or tuple(sorted(str(key) for key in raw if re.fullmatch(r"B\d{2}", str(key))))
    for family in expected:
        paragraphs = raw.get(family)
        if not isinstance(paragraphs, list) or len(paragraphs) != 2:
            raise ValueError(f"{family} must contain exactly two evidence paragraphs")
        result[family] = (_clean_german(str(paragraphs[0])), _clean_german(str(paragraphs[1])))
    return result


# Paragraphs of the bank that fail the fact check, per bank file (Output quality, 2026-12-10): never used in a letter.
_BANK_CHECKS: dict[tuple[str, int, int], tuple[dict[str, tuple[str, str]], dict[str, list[str]], object]] = {}


def usable_paragraph_bank(path: str | Path) -> dict[str, tuple[str, str]]:
    """The paragraph bank for letters. Every paragraph goes through the fact check (with the ledger: the station verb
    rule and "a result keeps its owner"); ``bank_refusals`` says why one fails. With strict_paragraph_bank: true a
    failing paragraph is left empty, so no letter, prompt or check uses it; by default it stays usable and the doctor
    and the keyword window show the warning (Output quality review, 2026-12-11: the check is not proven on real
    data yet)."""
    from .paragraph_bank import strict
    bank = load_paragraph_bank(path)
    key = _bank_key(path)
    if key is None:
        return bank
    from . import evidence
    ledger = evidence.configured().get("ledger")
    cached = _BANK_CHECKS.get(key)
    if cached is None or cached[2] is not ledger:
        from .paragraph_bank import letter_problems
        usable: dict[str, tuple[str, str]] = {}
        refused: dict[str, list[str]] = {}
        for family, pair in bank.items():
            texts = []
            for number, text in enumerate(pair, 1):
                problems = letter_problems(text) if text and MISSING_EVIDENCE not in text else []
                if problems:
                    refused[f"{family} paragraph {number}"] = problems
                texts.append("" if problems else text)
            usable[family] = (texts[0], texts[1])
        if len(_BANK_CHECKS) > 8:
            _BANK_CHECKS.clear()
        cached = _BANK_CHECKS[key] = (usable, refused, ledger)
    return dict(cached[0]) if strict() else bank


def _bank_key(path: str | Path) -> tuple[str, int, int] | None:
    """The cache key of one bank file; None without a ledger (nothing is checked). The cached value keeps the ledger
    it was checked with: another ledger checks again."""
    from . import evidence
    if not evidence.ready():
        return None
    file = Path(path)
    stat = file.stat()
    return str(file.resolve()), stat.st_mtime_ns, stat.st_size


def bank_refusals(path: str | Path) -> dict[str, list[str]]:
    """Why paragraphs of the bank are not used ("B01 paragraph 1" -> problems with the sentence and the fact); empty
    without a ledger."""
    usable_paragraph_bank(path)
    key = _bank_key(path)
    return dict(_BANK_CHECKS[key][1]) if key is not None and key in _BANK_CHECKS else {}


def package_proof(folder: str | Path) -> tuple[str, str] | None:
    """The two proof paragraphs chosen for this package (letter_brief.json): picked by the experience bank, or from
    the paragraph bank by the ad's must-haves (Output quality, 2026-12-10); None for the family's pair."""
    try:
        brief = json.loads((Path(folder) / "letter_brief.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    texts = [_clean_german(str(text)) for text in brief.get("proof_paragraphs") or [] if str(text).strip()]
    if brief.get("proof_source") not in {"experience bank", "paragraph bank"} or len(texts) != 2:
        return None
    return texts[0], texts[1]


def _stored_picks(folder: Path) -> dict[str, object] | None:
    """The experience bank's choice kept in a package's letter_brief.json (proof_* and further_* keys), or None."""
    if package_proof(folder) is None:
        return None
    brief = json.loads((folder / "letter_brief.json").read_text(encoding="utf-8-sig"))
    return {key: value for key, value in brief.items() if key.startswith(("proof_", "further_"))}


def _stored_bank_keys(folder: Path) -> list[str]:
    """The paragraph keys a package's letter was written against (letter_brief.json), so a new prepare keeps them."""
    try:
        brief = json.loads((folder / "letter_brief.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return []
    return [str(key) for key in brief.get("proof_keys") or []] if brief.get("proof_source") == "paragraph bank" else []


def _proof_fit(proof: Sequence[str], job: "ApplicationJob") -> dict[str, object]:
    from .proofpick import fit_of
    try:
        return fit_of(proof, ad=job.full_text, title=job.title, employer=job.employer)
    except Exception:  # noqa: BLE001 - the fit note is help, never a reason to stop a package
        return {}


def _proof_warnings(chosen, family: str, refusals: Mapping[str, list[str]]) -> dict[str, object]:
    """The fact check's warnings for the letter's two stored paragraphs (letter_brief.json "proof_warnings"; the
    keyword window shows them): the chosen paragraphs, else the family's pair. {} when there are none."""
    keys = list(chosen.keys) if chosen is not None else [f"{family} paragraph 1", f"{family} paragraph 2"]
    found = {key: list(refusals[key]) for key in keys if key in (refusals or {})}
    return {"proof_warnings": found} if found else {}


def _verified_proof(bank: Mapping[str, tuple[str, str]], family: str, *,
                    refusals: Mapping[str, list[str]] | None = None) -> tuple[str, str]:
    from .paragraph_bank import strict
    paragraphs = bank[family]
    failed = [f"{family} paragraph {number}" for number in (1, 2) if f"{family} paragraph {number}" in (refusals or {})]
    if failed and strict():
        # Output quality, 2026-12-10: a stored paragraph that fails the fact check is never used; the person sees why.
        raise ValueError(f"{failed[0]} is not used in letters: {(refusals or {})[failed[0]][0]} Fix it in "
                         "anschreiben_bausteine.yaml (the doctor lists every sentence with its fact).")
    if any(not paragraph or MISSING_EVIDENCE in paragraph for paragraph in paragraphs):
        raise ValueError(f"{family} cannot be prepared: {MISSING_EVIDENCE}")
    return paragraphs


def _paragraph_text(paragraph: etree._Element) -> str:
    return "".join(paragraph.xpath(".//w:t/text()", namespaces=NS))


def _set_paragraph_text(paragraph: etree._Element, text: str) -> None:
    runs = paragraph.xpath(".//w:r", namespaces=NS)
    first_run = runs[0] if runs else etree.SubElement(paragraph, f"{{{WORD_NS}}}r")
    for child in list(first_run):
        if child.tag != f"{{{WORD_NS}}}rPr":
            first_run.remove(child)
    for extra_run in runs[1:]:
        parent = extra_run.getparent()
        if parent is not None:
            parent.remove(extra_run)
    for index, line in enumerate(text.split("\n")):
        if index:
            etree.SubElement(first_run, f"{{{WORD_NS}}}br")
        node = etree.SubElement(first_run, f"{{{WORD_NS}}}t")
        if line.startswith(" ") or line.endswith(" "):
            node.set(f"{{{XML_NS}}}space", "preserve")
        node.text = line


def _set_paragraph_bold(paragraph: etree._Element, bold: bool) -> None:
    runs = paragraph.xpath(".//w:r", namespaces=NS)
    if not runs:
        return
    run = runs[0]
    rpr = run.find("w:rPr", namespaces=NS)
    if bold:
        if rpr is None:
            rpr = etree.Element(f"{{{WORD_NS}}}rPr")
            run.insert(0, rpr)
        if rpr.find("w:b", namespaces=NS) is None:
            etree.SubElement(rpr, f"{{{WORD_NS}}}b")
    elif rpr is not None:
        for tag in ("b", "bCs"):
            for node in rpr.findall(f"w:{tag}", namespaces=NS):
                rpr.remove(node)


def _find_paragraph(paragraphs: Iterable[etree._Element], predicate, label: str) -> etree._Element:
    for paragraph in paragraphs:
        if predicate(_paragraph_text(paragraph).strip()):
            return paragraph
    raise ValueError(f"Cover-letter template is missing the {label} slot")


def _set_recipient_and_date(body: etree._Element, company: str, location: str, generation_date: date,
                            extra: Sequence[str] = ()) -> None:
    """Company in bold, then ``extra`` (the contact person, the street; Letters, 2026-12-11), then the location."""
    recipient_cells = body.xpath("./w:tbl[1]/w:tr[2]/w:tc[1]", namespaces=NS)
    if not recipient_cells:
        raise ValueError("Cover-letter template is missing the recipient table cell")
    cell = recipient_cells[0]
    paragraphs = cell.xpath("./w:p", namespaces=NS)
    if not paragraphs:
        paragraphs = [etree.SubElement(cell, f"{{{WORD_NS}}}p")]
    _set_paragraph_text(paragraphs[0], company)
    _set_paragraph_bold(paragraphs[0], True)
    lines = [line for line in (*extra, location) if line]
    for number, line in enumerate(lines, 1):
        if len(paragraphs) <= number:
            new = copy.deepcopy(paragraphs[number - 1])
            paragraphs[number - 1].addnext(new)
            paragraphs.insert(number, new)
        _set_paragraph_text(paragraphs[number], line)
        _set_paragraph_bold(paragraphs[number], False)
    keep = 1 + len(lines)
    for paragraph in paragraphs[keep:]:
        cell.remove(paragraph)

    sender_cells = body.xpath("./w:tbl[1]/w:tr[1]/w:tc", namespaces=NS)
    date_paragraph = None
    for sender_cell in sender_cells:
        for paragraph in sender_cell.xpath(".//w:p", namespaces=NS):
            if re.search(r"\b\d{2}\.\d{2}\.\d{4}\b", _paragraph_text(paragraph)):
                date_paragraph = paragraph
                break
        if date_paragraph is not None:
            break
    if date_paragraph is None:
        raise ValueError("Cover-letter template is missing the date slot")
    _set_paragraph_text(date_paragraph, generation_date.strftime("%d.%m.%Y"))
    for date_node in date_paragraph.xpath(".//w:date", namespaces=NS):
        date_node.set(f"{{{WORD_NS}}}fullDate", generation_date.isoformat() + "T00:00:00Z")


# One page (Letters, 2026-12-11: a letter ran onto a second page that held only the name). Calibri 11 on A4 with the
# template's margins: about 92 characters a line; the head (sender, recipient, date, subject, greeting) and the foot
# (closing words, signature space, name) take about 20 lines; a page holds about 52.
LETTER_CHARS_PER_LINE = 92
LETTER_FIXED_LINES = 20
LETTER_PAGE_LINES = 52


def letter_lines(paragraphs: Sequence[str], extra_lines: int = 0) -> int:
    """Estimated lines of the letter: each paragraph's lines and one empty line after it, plus the fixed parts."""
    import math
    body = sum(math.ceil(len(str(text or "")) / LETTER_CHARS_PER_LINE) + 1 for text in paragraphs if str(text or "").strip())
    return LETTER_FIXED_LINES + extra_lines + body


def fit_one_page(closing: str, paragraphs: Sequence[str], *, extra_lines: int = 0) -> str:
    """The closing, shortened sentence by sentence (never below its first sentence) while the letter would not fit on
    one page; the proof and fit paragraphs are never cut here."""
    sentences = [part for part in re.split(r"(?<=[.!?])\s+", closing.strip()) if part]
    while len(sentences) > 1 and letter_lines([*paragraphs, " ".join(sentences)], extra_lines) > LETTER_PAGE_LINES:
        # Keep the start date sentence ("Ich stehe Ihnen ab ...") and drop the invitation first.
        sentences.pop()
    return " ".join(sentences)


def _add_attachments_line(body: etree._Element, line: str) -> None:
    """The "Anlagen" line after the signature, one empty line below it, in the signature's format."""
    paragraphs = [paragraph for paragraph in body.findall("w:p", namespaces=NS) if _paragraph_text(paragraph).strip()]
    if not paragraphs or any(_paragraph_text(paragraph).startswith("Anlage") for paragraph in paragraphs):
        return
    last = paragraphs[-1]
    gap = copy.deepcopy(last)
    _set_paragraph_text(gap, "")
    added = copy.deepcopy(last)
    _set_paragraph_text(added, line)
    _set_paragraph_bold(added, False)
    last.addnext(gap)
    gap.addnext(added)


def available_from(start_date: object, today: date) -> str:
    """The profile's earliest start date as TT.MM.JJJJ when it is a real future date, else ''."""
    text = str(start_date or "").strip()
    match = re.fullmatch(r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})", text)
    iso = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", text)
    try:
        if match:
            when = date(int(match.group(3)), int(match.group(2)), int(match.group(1)))
        elif iso:
            when = date(int(iso.group(1)), int(iso.group(2)), int(iso.group(3)))
        else:
            return ""
    except ValueError:
        return ""
    return when.strftime("%d.%m.%Y") if when > today else ""


MONTHS_DE = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November",
             "Dezember")

ASK_START = "Einen möglichen Starttermin stimme ich gerne mit Ihnen ab."
_MONTH_KEYS = {name.casefold()[:3]: number for number, name in enumerate(MONTHS_DE, 1)} | {"mar": 3, "mae": 3}
_NOW = re.compile(r"^(?:ab\s+)?(?:sofort|umgehend|jederzeit|immediately|asap|now)\b", re.I)
_LEAD = re.compile(r"^(?:in|mit|nach)\s+(einem|einer|zwei|drei|vier|sechs|1|2|3|4|6)\s+(monat|monaten|woche|wochen)\b",
                   re.I)
_COUNT = {"einem": "einem", "einer": "einer", "1": "einem", "zwei": "zwei", "2": "zwei", "drei": "drei", "3": "drei",
          "vier": "vier", "4": "vier", "sechs": "sechs", "6": "sechs"}


def start_sentence(start_date: object, today: date) -> str:
    """The closing's sentence about the start, from the profile's start date (fix round 2026-12-12).

    "01.03.2027" -> "Ich stehe Ihnen ab dem 01.03.2027 zur Verfügung.", "sofort" or a date already past -> "Ich kann ab
    sofort beginnen.", "03/2027" or "März 2027" -> "Ich kann ab März 2027 beginnen.", "In einem Monat" -> "Ich kann mit
    einem Monat Vorlauf beginnen." Anything else (empty, "Weiß ich noch nicht", "nach Absprache", text the app cannot
    read) keeps ASK_START: the letter never prints a start the person did not give."""
    text = re.sub(r"\s+", " ", str(start_date or "")).strip().strip(".").strip()
    text = re.sub(r"^(?:ab|from)\s+(?:dem\s+|dem\s+)?(?=\d|[A-Za-zÄÖÜäöü]+\s+\d{4})", "", text, flags=re.I)
    if not text:
        return ASK_START
    if _NOW.match(text):
        return "Ich kann ab sofort beginnen."
    lead = _LEAD.match(text)
    if lead:
        count, unit = _COUNT[lead.group(1).casefold()], lead.group(2).casefold()
        unit = "Monat" if unit.startswith("monat") and count == "einem" else "Monaten" if unit.startswith("monat") \
            else "Woche" if count in {"einer", "einem"} else "Wochen"
        if count == "einem" and unit == "Woche":
            count = "einer"
        if unit in {"Monat"}:
            return "Ich kann mit einem Monat Vorlauf beginnen."
        return f"Ich kann mit {count} {unit} Vorlauf beginnen."
    day = available_from(text, today)
    if day:
        return f"Ich stehe Ihnen ab dem {day} zur Verfügung."
    when: date | None = None
    month_only = False
    numeric = re.fullmatch(r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})|(\d{4})-(\d{2})-(\d{2})", text)
    written = re.fullmatch(r"(?:(\d{1,2})\.?\s+)?([A-Za-zÄÖÜäöü]+)\s+(\d{4})", text)
    month = re.fullmatch(r"(\d{1,2})\s*[/.-]\s*(\d{4})", text)
    try:
        if numeric:
            parts = numeric.groups()
            when = date(int(parts[2]), int(parts[1]), int(parts[0])) if parts[0] else \
                date(int(parts[3]), int(parts[4]), int(parts[5]))
        elif written and written.group(2).casefold().replace("ä", "ae")[:3] in _MONTH_KEYS:
            number = _MONTH_KEYS[written.group(2).casefold().replace("ä", "ae")[:3]]
            when = date(int(written.group(3)), number, int(written.group(1) or 1))
            month_only = not written.group(1)
        elif month and 1 <= int(month.group(1)) <= 12:
            when, month_only = date(int(month.group(2)), int(month.group(1)), 1), True
    except ValueError:
        return ASK_START
    if when is None:
        return ASK_START
    if month_only:
        if (when.year, when.month) <= (today.year, today.month):
            return "Ich kann ab sofort beginnen."
        return f"Ich kann ab {MONTHS_DE[when.month - 1]} {when.year} beginnen."
    if when <= today:
        return "Ich kann ab sofort beginnen."
    return f"Ich stehe Ihnen ab dem {when.strftime('%d.%m.%Y')} zur Verfügung."


def _graduation_when(value: object) -> str:
    """ "09/2025" -> "im September 2025", "15.09.2025" -> "am 15.09.2025", "2025" -> "im Jahr 2025"."""
    text = _text(value)
    month = re.fullmatch(r"(\d{1,2})/(\d{4})", text)
    if month and 1 <= int(month.group(1)) <= 12:
        return f"im {MONTHS_DE[int(month.group(1)) - 1]} {month.group(2)}"
    if re.fullmatch(r"\d{4}", text):
        return f"im Jahr {text}"
    day = re.sub(r"^0(?=\d)", "", text)
    return f"am {day}" if text else ""


def exams_done_sentence(graduation_date: str) -> str:
    when = _graduation_when(graduation_date)
    return f"Alle Prüfungen habe ich{' ' + when if when else ''} abgeschlossen; das Abschlusszeugnis wird derzeit ausgestellt."


def tailor_cover_letter(
    template_path: str | Path,
    output_path: str | Path,
    job: ApplicationJob,
    *,
    proof_paragraphs: tuple[str, str],
    hook: Mapping[str, object],
    applicant_status: str,
    graduation_date: str = "",
    generation_date: date | None = None,
    start_date: str = "",
    ad_text: str | None = None,
    attachments: Sequence[str] = (),
) -> Path:
    """Create a deterministic, evidence-only letter without calling a model API.

    Letters (2026-12-11): the recipient block names the contact person and the street when the ad gives them, the
    greeting names the contact ("Sehr geehrte Frau Beispiel,"), an "Anlagen" line follows the signature when documents
    go with the letter, and a letter that would run onto a second page is shortened to one."""
    if applicant_status not in {"enrolled", "graduating", "exams_done", "graduated", "professional"}:
        raise ValueError(
            "Set applicant_status to enrolled, graduating, exams_done, graduated, or professional before preparing applications"
        )
    from .hooks import GREETING, strip_greeting
    intro = strip_greeting(_text(hook.get("intro")))   # the letter's own greeting line stays the only one
    company_paragraph = _text(hook.get("company_paragraph"))
    if not intro or (not company_paragraph and hook.get("source") != "standard") or MISSING_EVIDENCE in intro + company_paragraph:
        raise ValueError("hook.json needs non-empty intro and company_paragraph values")
    # Output quality (2026-12-10): a real letter went out with two greetings. A greeting left in any part of the
    # letter's body is refused here, before anything is written.
    doubled = [name for name, text in (("opening", intro), ("first proof paragraph", proof_paragraphs[0]),
                                       ("second proof paragraph", proof_paragraphs[1]),
                                       ("fit paragraph", company_paragraph)) if GREETING.search(str(text or ""))]
    if doubled:
        raise ValueError("The letter would contain two greetings (a greeting stands in the " + ", ".join(doubled)
                         + "). Write the letter again.")
    template = Path(template_path)
    output = Path(output_path)
    if not template.exists():
        raise FileNotFoundError(f"Cover-letter template does not exist: {template}")
    graduation_date_text = "" if applicant_status == "professional" else _graduation_when(graduation_date)
    # Degree-neutral (Setup for Everyone, 2026-12-02): a school leaver or a nurse with a vocational training graduates
    # too, so only "enrolled" (immatrikuliert) speaks of a Studium.
    closing = (
        "Aktuell bin ich immatrikuliert. Einen möglichen Starttermin stimme ich gerne mit Ihnen "
        "ab. Ich freue mich, Ihnen in einem persönlichen Gespräch mehr über meine Erfahrung und "
        "meinen Beitrag zu dieser Position zu berichten."
        if applicant_status == "enrolled" else
        "Derzeit stehe ich kurz vor meinem Abschluss. Einen möglichen Starttermin "
        "stimme ich gerne mit Ihnen ab. Ich freue mich, Ihnen in einem persönlichen Gespräch mehr "
        "über meine Erfahrung und meinen Beitrag zu dieser Position zu berichten."
        if applicant_status in {"graduating", "exams_done"} else
        (
            f"Meinen Abschluss habe ich {graduation_date_text} erworben. Einen möglichen Starttermin "
            "stimme ich gerne mit Ihnen ab. Ich freue mich, Ihnen in einem persönlichen Gespräch mehr "
            "über meine Erfahrung und meinen Beitrag zu dieser Position zu berichten."
            if graduation_date_text else
            "Einen möglichen Starttermin stimme ich gerne mit Ihnen ab. Ich freue mich, Ihnen in einem "
            "persönlichen Gespräch mehr über meine Erfahrung und meinen Beitrag zu dieser Position zu berichten."
        )
    )
    if applicant_status == "exams_done":
        closing = closing.replace("Derzeit stehe ich kurz vor meinem Abschluss.",
                                  exams_done_sentence(graduation_date))
    closing = closing.replace(ASK_START, start_sentence(start_date, generation_date or date.today()))
    from . import letterhead
    ad = job.full_text if ad_text is None else ad_text
    person = letterhead.contact(ad)
    postal = letterhead.address(ad)
    closing = fit_one_page(closing, [intro, proof_paragraphs[0], proof_paragraphs[1], company_paragraph],
                           extra_lines=(1 if person else 0) + (1 if postal else 0) + (2 if attachments else 0))
    replacements = {
        "subject": _clean_german(application_subject(job.title)),
        "greeting": person.greeting() if person else "Sehr geehrte Damen und Herren,",
        "intro": _lowercase_first(intro),
        "proof_1": _clean_german(proof_paragraphs[0]),
        "proof_2": _clean_german(proof_paragraphs[1]),
        "company": _clean_german(company_paragraph),
        "closing": closing,
    }
    with zipfile.ZipFile(template, "r") as source:
        root = etree.fromstring(source.read("word/document.xml"))
        body = root.find("w:body", namespaces=NS)
        if body is None:
            raise ValueError("Cover-letter template has no Word document body")
        paragraphs = body.findall("w:p", namespaces=NS)
        slots = {
            "subject": _find_paragraph(paragraphs, lambda value: "Bewerbung als" in value, "subject"),
            "greeting": _find_paragraph(paragraphs, lambda value: value.startswith("Sehr geehrt"), "greeting"),
            "company": _find_paragraph(
                paragraphs,
                lambda value: value.startswith("An ") and "interessiert mich besonders" in value,
                "company paragraph",
            ),
            "closing": _find_paragraph(
                paragraphs,
                lambda value: value.startswith("Aktuell bin ich") or value.startswith("Einen möglichen Starttermin"),
                "closing",
            ),
        }
        greeting_index = paragraphs.index(slots["greeting"])
        company_index = paragraphs.index(slots["company"])
        content_slots = [
            paragraph for paragraph in paragraphs[greeting_index + 1:company_index]
            if _paragraph_text(paragraph).strip()
        ]
        if len(content_slots) < 3:
            raise ValueError("Cover-letter template needs introduction and two evidence paragraphs")
        slots["intro"], slots["proof_1"], slots["proof_2"] = content_slots[:3]
        for name, paragraph in slots.items():
            _set_paragraph_text(paragraph, replacements[name])
        if not replacements["company"]:
            # The standard letter has no fit paragraph: an empty one would be an extra blank gap in the employer's
            # letter. The letter editor inserts a fit paragraph the person adds before the closing.
            body.remove(slots["company"])
        extra = [person.line()] if person else []
        location = job.location
        if postal:
            extra.append(postal[0])
            location = postal[1]
        _set_recipient_and_date(body, job.employer, location, generation_date or date.today(), extra)
        line = letterhead.attachments_line(attachments)
        if line:
            _add_attachments_line(body, line)
        patched_xml = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
        output.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(output, "w") as destination:
            for info in source.infolist():
                data = patched_xml if info.filename == "word/document.xml" else source.read(info.filename)
                destination.writestr(info, data)
    with zipfile.ZipFile(output, "r") as check:
        if check.testzip() is not None:
            raise ValueError(f"Generated cover letter is not a valid DOCX: {output}")
    return output


def render_existing_letter(
    output_dir: str | Path,
    documents_dir: str | Path,
    application_id: str,
    *,
    applicant_status: str,
    graduation_date: str = "",
    start_date: str = "",
    applicant_file_stem: str = "",
) -> Path:
    """Render the letter of one already prepared package and make it queue-ready.

    This is the small on-demand counterpart of ``prepare_application_packages``:
    it never selects another job, rewrites a CV, or touches another package.
    """
    destination = Path(output_dir)
    match = next((path for path in destination.glob("*/application.json")
                  if json.loads(path.read_text(encoding="utf-8-sig")).get("application_id") == application_id), None)
    if match is None:
        raise FileNotFoundError(f"Application ID not found: {application_id}")
    manifest = json.loads(match.read_text(encoding="utf-8-sig"))
    folder = match.parent
    hook = _load_hook(folder / "hook.json")
    if hook is None:
        raise ValueError(f"No checked hook exists for {application_id}")
    documents = Path(documents_dir)
    templates = sorted(documents.glob("Anschreiben*.docx"), key=lambda path: (len(path.stem), path.name.casefold()))
    template = templates[0] if templates else documents / "Anschreiben_Master.docx"
    bank_path = documents / "anschreiben_bausteine.yaml"
    bank = usable_paragraph_bank(bank_path)
    family = str(manifest.get("primary_cv_family") or "")[:3]
    from .atswriter import ats_proof
    reworded = ats_proof(folder)
    proof = reworded or package_proof(folder) or _verified_proof(bank, family, refusals=bank_refusals(bank_path))
    from .paragraph_bank import letter_problems, strict
    # With strict_paragraph_bank: a stored proof chosen earlier that no longer passes is never rendered (ATS Match's
    # reworded proofs were checked as letter sentences when they were written). By default the keyword window shows
    # the warning and the letter is rendered.
    for text in () if reworded or not strict() else proof:
        problems = letter_problems(text)
        if problems:
            raise ValueError(f"A proof paragraph of this letter does not pass the fact check: {problems[0]} Prepare "
                             "the package again or fix the paragraph.")
    stem = applicant_file_stem.strip() or template.stem.removeprefix("Anschreiben_") or "Bewerber"
    cover_name = f"Anschreiben_{stem}_{_slug(str(manifest.get('employer') or ''), maximum=36)}.docx"
    values = {item.name: manifest.get(item.name, "") for item in fields(ApplicationJob)}
    values["staffing_agency"] = bool(values.get("staffing_agency"))
    values["queue_rank"] = int(_number(values.get("queue_rank")))
    values["score"] = _number(values.get("score"))
    job = ApplicationJob(**values)
    try:
        brief = json.loads((folder / "letter_brief.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        brief = {}
    ad_text = str(job.full_text or brief.get("ad_text_full") or brief.get("ad_text") or "")
    rendered = tailor_cover_letter(
        template, folder / cover_name, job, proof_paragraphs=proof, hook=hook,
        applicant_status=applicant_status, graduation_date=graduation_date, start_date=start_date,
        ad_text=ad_text, attachments=[str(name) for name in manifest.get("attachments") or []],
    )
    manifest["cover_letter"] = cover_name
    manifest["submission_status"] = "not_submitted"
    manifest["status_updated_at"] = datetime.now(timezone.utc).isoformat()
    atomic_write_json(match, manifest)
    _queue_rows(destination)
    return rendered


def _application_id(job: ApplicationJob) -> str:
    return hashlib.sha1(canonicalize_url(job.url).encode("utf-8")).hexdigest()[:12]


def _manifest_sort_key(manifest: Mapping[str, object]) -> tuple[object, ...]:
    sheet_rank = {name: index for index, name in enumerate(APPLICATION_SHEET_ORDER)}
    return (
        sheet_rank.get(_text(manifest.get("source_sheet")), len(sheet_rank)),
        -_number(manifest.get("score")),
        _date_value(manifest.get("deadline")) or date.max,
        -(_date_value(manifest.get("posted")) or date.min).toordinal(),
    )


def _read_manifest(manifest_path: Path, attempts: int = 25) -> dict[str, object] | None:
    """A package's application.json. On Windows a file that another thread is replacing cannot be opened for a moment
    (PermissionError): read it again instead of leaving the package out of the queue (seen on GitHub's Windows runner,
    2026-12-02, as a form that did not open)."""
    import time
    for attempt in range(attempts):
        try:
            return json.loads(manifest_path.read_text(encoding="utf-8"))
        except PermissionError:
            if attempt == attempts - 1:
                return None
            time.sleep(0.02)
        except (OSError, json.JSONDecodeError):
            return None
    return None


def _queue_rows(output_dir: str | Path) -> list[dict[str, object]]:
    destination = Path(output_dir)
    manifests: list[tuple[Path, dict[str, object]]] = []
    for manifest_path in destination.glob("*/application.json"):
        manifest = _read_manifest(manifest_path)
        if manifest is None:
            continue
        manifests.append((manifest_path, manifest))
    # Folder name breaks ties, so the order never depends on how the file system lists folders.
    from . import queueorder
    if queueorder.current() == "chance":
        manifests.sort(key=lambda item: queueorder.chance_key(item[1], item[0].parent.name))
    else:
        manifests.sort(key=lambda item: (_manifest_sort_key(item[1]), item[0].parent.name.casefold()))
    rows: list[dict[str, object]] = []
    for queue_rank, (manifest_path, manifest) in enumerate(manifests, 1):
        if int(_number(manifest.get("queue_rank"))) != queue_rank:
            manifest["queue_rank"] = queue_rank
            atomic_write_json(manifest_path, manifest)
        package_dir = manifest_path.parent.resolve()
        external_url = _text(manifest.get("external_url"))
        url = _text(manifest.get("url"))
        rows.append({
            "application_id": _text(manifest.get("application_id")),
            "queue_rank": queue_rank,
            "source_sheet": _text(manifest.get("source_sheet")),
            "score": _number(manifest.get("score")),
            "title": _text(manifest.get("title")),
            "employer": _text(manifest.get("employer")),
            "posted": _text(manifest.get("posted")),
            "deadline": _text(manifest.get("deadline")),
            "url": url,
            "external_url": external_url,
            "application_url": external_url or url,
            "selected_cv": _text(manifest.get("selected_cv")),
            "cover_letter": _text(manifest.get("cover_letter")),
            "attachments_dir": str(package_dir / "Attachements") if (package_dir / "Attachements").is_dir() else "",
            "package_dir": str(package_dir),
            "submission_status": _text(manifest.get("submission_status")) or "not_submitted",
            "legacy": "yes" if is_legacy_manifest(manifest) else "",
        })
    return rows


def next_application(output_dir: str | Path) -> dict[str, object] | None:
    return next(
        (
            row for row in _queue_rows(output_dir)
            if row["submission_status"] == "approved" and not row["legacy"]
        ),
        None,
    )


def _show_manual_action_notification() -> None:
    try:
        from .osutil import alert
        alert(
            "Manual application check required",
            "Use the jobfilter extension, then manually complete every CAPTCHA and any field it could not fill. "
            "Review everything before you submit.",
        )
    except OSError:
        return


def open_application_handoff(output_dir: str | Path) -> dict[str, object] | None:
    """Open one approved form/package, notify the user, and record it as opened."""
    row = next_application(output_dir)
    if row is None:
        return None
    webbrowser.open(str(row["application_url"]), new=2)
    from .osutil import open_path
    open_path(str(row["package_dir"]))
    _show_manual_action_notification()
    set_application_status(output_dir, str(row["application_id"]), "opened")
    return row | {"submission_status": "opened"}


def set_application_status(output_dir: str | Path, application_id: str, status: str) -> dict[str, object]:
    if status not in APPLICATION_STATUSES:
        raise ValueError(f"status must be one of: {', '.join(APPLICATION_STATUSES)}")
    destination = Path(output_dir)
    matches: list[Path] = []
    for manifest_path in destination.glob("*/application.json"):
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if _text(manifest.get("application_id")) == application_id:
            matches.append(manifest_path)
    if not matches:
        raise FileNotFoundError(f"Application ID not found: {application_id}")
    if len(matches) > 1:
        raise ValueError(f"Duplicate application ID found: {application_id}")
    path = matches[0]
    manifest = json.loads(path.read_text(encoding="utf-8"))
    current = _text(manifest.get("submission_status")) or "not_submitted"
    if current == status:
        return manifest
    if is_legacy_manifest(manifest) and status not in LEGACY_ALLOWED_STATUSES:
        raise ValueError(
            f"{application_id} was built by the old letter builder; it can only be marked "
            "expired or skipped. Prepare a fresh package instead."
        )
    allowed_from = STATUS_TRANSITIONS.get(status, frozenset())
    if current not in allowed_from:
        raise ValueError(
            f"Cannot change {application_id} from {current} to {status}; allowed from: "
            + (", ".join(sorted(allowed_from)) or "nothing (set automatically)")
        )
    if status in {"approved", "not_submitted"}:
        cover_letter = _text(manifest.get("cover_letter"))
        if not cover_letter or not (path.parent / cover_letter).is_file():
            raise ValueError(
                f"Cannot mark {application_id} {status}: the cover letter file is missing. "
                "Write hook.json and rerun prepare-applications first."
            )
    changed_at = datetime.now(timezone.utc).isoformat()
    if current == "submitted" and status == "not_submitted":
        manifest["submission_correction_at"] = changed_at
        manifest["submission_correction_from"] = "submitted"
        manifest["submission_correction_previous_updated_at"] = _text(manifest.get("status_updated_at"))
    elif status == "submitted":
        manifest.pop("submission_correction_at", None)
        manifest.pop("submission_correction_from", None)
        manifest.pop("submission_correction_previous_updated_at", None)
    manifest["submission_status"] = status
    manifest["status_updated_at"] = changed_at
    if status in {"skipped", "not_submitted"}:
        manifest.pop("confirmed_at", None)
    atomic_write_json(path, manifest)
    _queue_rows(destination)
    return manifest


def expire_applications(
    output_dir: str | Path,
    *,
    max_age_days: int = 21,
    today: date | None = None,
    archive_dir: str | Path | None = None,
) -> list[str]:
    """Mark existing unsubmitted manifests expired when deadline or age is stale."""
    destination = Path(output_dir)
    today = today or date.today()
    expired: list[str] = []
    for path in destination.glob("*/application.json"):
        try:
            manifest = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if _text(manifest.get("submission_status")) in {"submitted", "skipped", "failed", "expired"}:
            continue
        if not _is_expired(manifest.get("posted"), manifest.get("deadline"), today=today, max_age_days=max_age_days):
            continue
        manifest["submission_status"] = "expired"
        manifest["status_updated_at"] = datetime.now(timezone.utc).isoformat()
        atomic_write_json(path, manifest)
        expired.append(_text(manifest.get("application_id")))
        if archive_dir is not None:
            from .jdarchive import archive_package
            archive_package(archive_dir, path.parent, "expired", reason="expired unopened")
    _queue_rows(destination)
    return expired


BRIEF_MAX_CHARS = 2500
FULL_AD_MAX_CHARS = 15000
_TASK_HEADINGS = re.compile(
    r"(?:\b(?:ihre|deine|ihr|dein)\s+(?:aufgaben(?:gebiet|bereich)?|t[aä]tigkeiten|rolle)\b"
    r"|\bdas\s+erwartet\s+(?:sie|dich)\b"
    r"|\bwas\s+(?:sie|dich)\s+erwartet\b"
    r"|\b(?:aufgaben|t[aä]tigkeiten|aufgabengebiet|aufgabenbereich)\s*:"
    r"|\byour\s+(?:tasks|role|responsibilities|mission|impact)\b"
    r"|\bwhat\s+you(?:['’]ll|\s+will)\s+do\b"
    r"|\bresponsibilities\s*:)",
    re.IGNORECASE,
)
_PROFILE_HEADINGS = re.compile(
    r"(?:\b(?:ihr|dein)\s+profil\b"
    r"|\bdas\s+bringen\s+(?:sie|du)\s+mit\b"
    r"|\bwas\s+(?:sie|du)\s+mitbringen?\b|\bwas\s+du\s+mitbringst\b"
    r"|\b(?:ihre|deine)\s+qualifikation(?:en)?\b"
    r"|\banforderungen\b|\bqualifikationen\s*:"
    r"|\byour\s+(?:profile|qualifications|background)\b"
    r"|\bwhat\s+you\s+bring\b|\brequirements\b)",
    re.IGNORECASE,
)
_OFFER_HEADINGS = re.compile(
    r"(?:\bwir\s+bieten\b|\bdas\s+bieten\s+wir\b|\bunser\s+angebot\b|\bihre\s+vorteile\b"
    r"|\bdeine\s+vorteile\b|\bwas\s+wir\s+(?:ihnen|dir)\s+bieten\b|\bbenefits\b"
    r"|\bwhat\s+we\s+offer\b|\bhaben\s+wir\s+ihr\s+interesse\b)",
    re.IGNORECASE,
)


def brief_excerpt(full_text: str, *, max_chars: int = BRIEF_MAX_CHARS) -> tuple[str, str]:
    """Return the task and profile sections of an ad, not the employer boilerplate.

    The workbook stores ad text on one line, so headings are found as phrases.
    Returns (excerpt, source) where source is "sections" or "start".
    """
    text = " ".join(str(full_text or "").split())
    if not text:
        return "", "empty"
    task = _TASK_HEADINGS.search(text)
    profile = _PROFILE_HEADINGS.search(text, task.end() if task else 0)
    start_match = task or profile
    if start_match is None:
        return text[:max_chars].rstrip(), "start"
    start = start_match.start()
    offer = _OFFER_HEADINGS.search(text, (profile or start_match).end())
    end = offer.start() if offer else len(text)
    return text[start:min(end, start + max_chars)].rstrip(), "sections"


def full_ad_text(value: object, *, max_chars: int = FULL_AD_MAX_CHARS) -> str:
    """One compact, repaired copy of an ad for form-question chat context."""
    text = " ".join(str(value or "").split())
    mojibake = re.compile("[\u00c2-\u00f4][\u0080-\u00bf]{1,3}")
    for _ in range(3):
        repaired = mojibake.sub(
            lambda match: _repair_utf8_fragment(match.group()), text,
        )
        if repaired == text:
            break
        text = repaired
    return text[:max_chars].rstrip()


def _repair_text(value: object) -> str:
    """An ad with its line breaks kept and text that an older fetch decoded as ISO-8859-1 repaired."""
    text = str(value or "").replace("\r\n", "\n")
    mojibake = re.compile("[\u00c2-\u00f4][\u0080-\u00bf]{1,3}")
    for _ in range(3):
        repaired = mojibake.sub(lambda match: _repair_utf8_fragment(match.group()), text)
        if repaired == text:
            break
        text = repaired
    return text


def _repair_utf8_fragment(value: str) -> str:
    try:
        return value.encode("latin-1").decode("utf-8")
    except UnicodeError:
        return value


def backfill_full_descriptions(
    output_dir: str | Path, workbook_path: str | Path | None, database_path: str | Path | None = None,
) -> dict[str, int]:
    """Backfill open package briefs from workbook full_text, falling back to the saved excerpt."""
    by_url: dict[str, str] = {}
    by_job: dict[tuple[str, str], str] = {}
    path = Path(workbook_path) if workbook_path else None
    if path and path.is_file():
        workbook = load_workbook(path, read_only=True, data_only=True)
        try:
            for sheet in workbook.worksheets:
                values = sheet.iter_rows(values_only=True)
                headers = [str(value or "").strip() for value in next(values, ())]
                for row in values:
                    record = {name: value for name, value in zip(headers, row) if name}
                    text = full_ad_text(record.get("full_text"))
                    if not text:
                        continue
                    url = canonicalize_url(str(record.get("url") or ""))
                    if url:
                        by_url[url] = text
                    key = (str(record.get("title") or "").casefold().strip(), str(record.get("employer") or "").casefold().strip())
                    if all(key):
                        by_job[key] = text
        finally:
            workbook.close()
    database = Path(database_path) if database_path else None
    if database and database.is_file():
        with sqlite3.connect(database) as connection:
            tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "ad_text_cache" in tables:
                columns = {row[1] for row in connection.execute("PRAGMA table_info(ad_text_cache)")}
                url_column = "canonical_url" if "canonical_url" in columns else "url" if "url" in columns else ""
                if url_column and "full_text" in columns:
                    selected = [url_column, "full_text"] + [name for name in ("title", "employer") if name in columns]
                    for row in connection.execute(f"SELECT {', '.join(selected)} FROM ad_text_cache"):
                        record = dict(zip(selected, row))
                        text = full_ad_text(record.get("full_text"))
                        if not text:
                            continue
                        url = canonicalize_url(str(record.get(url_column) or ""))
                        if url and url not in by_url:
                            by_url[url] = text
                        key = (str(record.get("title") or "").casefold().strip(), str(record.get("employer") or "").casefold().strip())
                        if all(key) and key not in by_job:
                            by_job[key] = text
    counts = {"full": 0, "excerpt": 0, "unchanged": 0}
    open_statuses = {"needs_hook", "not_submitted", "approved", "opened", "failed"}
    for manifest_path in Path(output_dir).glob("*/application.json"):
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        if str(manifest.get("submission_status") or "") not in open_statuses:
            continue
        brief_path = manifest_path.parent / "letter_brief.json"
        try:
            brief = json.loads(brief_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            brief = {}
        if brief.get("ad_text_full") and brief.get("ad_text_full_source") == "full":
            counts["unchanged"] += 1
            continue
        text = ""
        for name in ("url", "external_url", "application_url"):
            url = canonicalize_url(str(manifest.get(name) or ""))
            if url and url in by_url:
                text = by_url[url]
                break
        if not text:
            key = (str(manifest.get("title") or "").casefold().strip(), str(manifest.get("employer") or "").casefold().strip())
            text = by_job.get(key, "")
        source = "full" if text else "excerpt"
        brief["ad_text_full"] = text or full_ad_text(brief.get("ad_text"))
        brief["ad_text_full_source"] = source
        atomic_write_json(brief_path, brief)
        counts[source] += 1
    return counts


SKIP_REASON_TEXT = {
    "missing_evidence_paragraphs": "proof paragraphs still marked FEHLT in anschreiben_bausteine.yaml",
    "no_cv_family": "no the configured CV families CV family assigned by scoring",
    "missing_cv_file": "Lebenslauf file for this family is missing",
    "no_existing_package": "no package exists yet for this ID",
    "protected_status": "already opened or submitted, never rebuilt",
    "retired_status": "expired or skipped; name it with --only to rebuild it",
    "needs_force": "letter already built; add --force to rebuild it",
    "not_in_workbook": "ID not found among the jobs in the workbook",
    "already_handled": "already in the tracker (applied or rejected) or packaged before",
    "cv_from_data": "the CV from CV data could not be built or did not pass the evidence check (cv_from_data)",
    # Filter quality (2026-12-11)
    "agency_cap": "the staffing agency already has its share of this Prepare (staffing_agency_cap); next Prepare",
    "same_ad": "the same ad as another job (posted again under another title or town)",
    "no_ad_text": "the ad has no text: open it yourself",
    "profession_gate": "needs a profession your CV does not show",
    "split_gate": "the other side of your field (for example field sales)",
}


def format_skip_summary(skipped: Iterable[Mapping[str, str]]) -> list[str]:
    """One line per family and reason, most frequent first."""
    counts = Counter((entry["family"], entry["reason"]) for entry in skipped)
    return [
        f"{family}: {count} job(s) skipped, {SKIP_REASON_TEXT.get(reason, reason)}"
        for (family, reason), count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    ]


def _load_hook(path: Path) -> dict[str, object] | None:
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid hook JSON: {path}") from exc
    if not isinstance(raw, dict):
        raise ValueError(f"hook.json must contain an object: {path}")
    return raw


# Headings the CV renderer writes (``cvbuild.render_docx``: guide stage 6 and every CV built from data). It writes
# them as bold paragraphs in the normal style that keep with the next paragraph, not with a Word heading style.
RENDERED_HEADINGS = frozenset(name.casefold() for _, name in CV_HEADINGS)


def _style(paragraph: etree._Element) -> str:
    style = paragraph.xpath("./w:pPr/w:pStyle/@w:val", namespaces=NS)
    return str(style[0]) if style else ""


def _text_runs(paragraph: etree._Element) -> list[etree._Element]:
    return [run for run in paragraph.xpath("./w:r", namespaces=NS)
            if "".join(run.xpath("./w:t/text()", namespaces=NS)).strip()]


def _run_bold(run: etree._Element) -> bool:
    bold = run.find("w:rPr/w:b", namespaces=NS)
    return bold is not None and bold.get(f"{{{WORD_NS}}}val", "true").casefold() not in {"0", "false", "off"}


def _rendered_heading(paragraph: etree._Element) -> bool:
    """A heading of a CV from the CV renderer: normal style, every run bold, kept with the next paragraph."""
    runs = _text_runs(paragraph)
    return (not _style(paragraph) and bool(runs) and all(_run_bold(run) for run in runs)
            and paragraph.find("w:pPr/w:keepNext", namespaces=NS) is not None
            and _paragraph_text(paragraph).strip().casefold() in RENDERED_HEADINGS)


def _rendered_entry(paragraph: etree._Element) -> bool:
    """A project name line of the CV renderer: normal style, bold first run, a right tab stop for the dates."""
    runs = _text_runs(paragraph)
    return (not _style(paragraph) and bool(runs) and _run_bold(runs[0])
            and bool(paragraph.xpath("./w:pPr/w:tabs/w:tab[@w:val='right']", namespaces=NS)))


@dataclass
class _ProjectSlot:
    """One project shown in the CV: one paragraph "Title: line", or (CV renderer) a bold name line with its
    description paragraph below."""
    line: etree._Element
    description: etree._Element | None = None
    pair: bool = False

    def title(self) -> str:
        if self.pair:  # the bold first run is the name; dates follow after a tab element
            runs = _text_runs(self.line)
            return "".join(runs[0].xpath("./w:t/text()", namespaces=NS)).strip() if runs else ""
        return _paragraph_text(self.line).split(":", 1)[0].strip()

    def lines(self) -> int:
        if not self.pair:
            return _rendered_lines(_paragraph_text(self.line))
        return 1 + (_rendered_lines(_paragraph_text(self.description)) if self.description is not None else 0)

    def _parts(self, project: Project) -> tuple[str, str]:
        line = project.cv_line
        if line.casefold().startswith(project.title.casefold() + ":"):
            return project.title, line[len(project.title) + 1:].strip()
        return project.title, line

    def needed(self, project: Project) -> int:
        if not self.pair:
            return _rendered_lines(project.cv_line)
        title, rest = self._parts(project)
        if rest and self.description is None:
            return self.lines() + 1  # no description paragraph to write the line into
        return 1 + (_rendered_lines(rest) if rest else 0)

    def write(self, project: Project) -> None:
        if not self.pair:
            _set_paragraph_text(self.line, project.cv_line)
            return
        title, rest = self._parts(project)
        _set_paragraph_text(self.line, title)  # the first run keeps its bold; dates of the old project go
        if self.description is not None:
            _set_paragraph_text(self.description, rest)


def _project_slots(body: etree._Element) -> list[_ProjectSlot]:
    """The projects of the CV's "Projekte" section, up to the next heading.

    A heading with a Word heading style ends at the next such heading, and every paragraph with text is one project
    (as before). A heading written by the CV renderer ends at the next renderer or Word heading; its projects are
    list bullets or a name line with its description. Any other paragraph there means the layout is not the
    renderer's: no project is placed, so nothing of the person's CV can be overwritten.
    """
    paragraphs = body.findall("w:p", namespaces=NS)
    for index, paragraph in enumerate(paragraphs):
        if _paragraph_text(paragraph).strip().casefold() != "projekte":
            continue
        if _style(paragraph).startswith("Heading"):
            slots = []
            for following in paragraphs[index + 1:]:
                if _style(following).startswith("Heading"):
                    break
                if _paragraph_text(following).strip():
                    slots.append(_ProjectSlot(following))
            return slots
        if not _rendered_heading(paragraph):
            continue
        slots: list[_ProjectSlot] = []
        for following in paragraphs[index + 1:]:
            if _style(following).startswith("Heading") or _rendered_heading(following):
                break
            if not _paragraph_text(following).strip():
                continue
            if _style(following) == "ListBullet":
                slots.append(_ProjectSlot(following))
            elif _rendered_entry(following):
                slots.append(_ProjectSlot(following, pair=True))
            elif not _style(following) and slots and slots[-1].pair and slots[-1].description is None \
                    and not any(_run_bold(run) for run in _text_runs(following)):
                slots[-1].description = following
            else:
                return []
        return slots
    return []


def cv_project_slot_count(cv_path: str | Path) -> int:
    with zipfile.ZipFile(cv_path) as archive:
        root = etree.fromstring(archive.read("word/document.xml"))
    body = root.find("w:body", namespaces=NS)
    return len(_project_slots(body)) if body is not None else 0


CV_LINE_CHARS = 100  # conservative characters per rendered line of a CV bullet


def _rendered_lines(text: str) -> int:
    return max(1, -(-len(text.strip()) // CV_LINE_CHARS))


def place_projects_in_cv(cv_path: str | Path, chosen: Sequence[Project]) -> list[str]:
    """Write the chosen project lines into the existing "Projekte" slots of a CV copy.

    The number of slots, their order on the page and their paragraph formatting stay
    as in the source CV. A project goes only into a slot whose current text needs at
    least as many lines, so the page count does not change; a project that fits no
    slot is left out. A project already shown in a slot keeps that slot. Returns the
    titles now shown. Works on CVs with Word heading styles and on CVs from the CV
    renderer (guide stage 6 and CVs built from data), where a project may be a name
    line with its description below.
    """
    path = Path(cv_path)
    with zipfile.ZipFile(path) as archive:
        entries = [(info, archive.read(info.filename)) for info in archive.infolist()]
    document = next(data for info, data in entries if info.filename == "word/document.xml")
    root = etree.fromstring(document)
    body = root.find("w:body", namespaces=NS)
    slots = _project_slots(body) if body is not None else []
    if not slots or not chosen:
        return [slot.title() for slot in slots]
    remaining = list(chosen[:len(slots)])
    capacity = [slot.lines() for slot in slots]
    assignment: dict[int, Project] = {}
    for index, slot in enumerate(slots):
        for project in remaining:
            if project.title.casefold() == slot.title().casefold() and slot.needed(project) <= capacity[index]:
                assignment[index] = project
                remaining.remove(project)
                break
    for index, slot in enumerate(slots):
        if index in assignment:
            continue
        for project in remaining:
            if slot.needed(project) <= capacity[index]:
                assignment[index] = project
                remaining.remove(project)
                break
    for index, project in assignment.items():
        slots[index].write(project)
    patched = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
    with zipfile.ZipFile(path, "w") as archive:
        for info, data in entries:
            archive.writestr(info, patched if info.filename == "word/document.xml" else data)
    return [slot.title() for slot in slots]


CV_REFUSALS_BEFORE_STOP = 5  # with no package built yet


def prepare_application_packages(
    jobs: Iterable[ApplicationJob],
    *,
    documents_dir: str | Path,
    output_dir: str | Path,
    applicant_status: str,
    graduation_date: str = "",
    attachment_allowlist: Iterable[str],
    start_date: str = "",
    enrolment_attachment_names: Iterable[str] = ("immatbescheinigung.pdf",),
    limit: int | None = None,
    force: bool = False,
    dry_run: bool = False,
    skipped: list[dict[str, str]] | None = None,
    github_projects: Sequence[Project] = (),
    only_ids: Iterable[str] = (),
    existing_only: bool = False,
    known: KnownPositions | None = None,
    applicant_file_stem: str = "",
    applicant_facts: str = "",
    cv_builder: Callable[[str, Path, ApplicationJob], Mapping[str, object]] | None = None,
    proof_picker: Callable[..., Mapping[str, object] | None] | None = None,
    chances: Mapping[str, Mapping[str, object]] | None = None,
    agency_cap: int = 0,
    agency_names: Iterable[str] = (),
) -> list[dict[str, object]]:
    """Build packages; jobs that cannot be prepared are skipped, not fatal.

    ``agency_cap`` (setting staffing_agency_cap, Filter quality 2026-12-11): at most this many of every ten packages
    of this call come from one staffing agency (jobfilter.fitgate.AgencyCap); the others wait for the next Prepare
    with reason agency_cap. 0 switches it off.

    ``cv_builder`` (setting cv_from_data, ``jobfilter.cvbuild.job_cv_builder``) builds the family's CV for the job
    from CV data into the package instead of copying the family DOCX; a CV that cannot be built or fails the
    evidence check skips the job with reason cv_from_data and the problems as detail. A result with ``fallback``
    (the family has no selection file, ...) keeps the family DOCX as it is.

    ``proof_picker`` (setting experience_bank, ``jobfilter.storypick.proof_picker``) picks the job's two proof
    paragraphs from the experience bank by the ad's requirements, those the CV leaves open first; ``None`` from it
    keeps the family's pair of the paragraph bank. The choice is kept in ``letter_brief.json``.

    ``chances`` (setting queue_order: chance, ``jobfilter.chance``): the chance of being invited per application id,
    kept in the manifest (score, band, parts and reasons) for the queue's order; shown to the person only.

    Pass a list as ``skipped`` to receive one entry per skipped job with the
    keys family, reason, title and employer (named IDs also carry application_id).

    ``only_ids`` rebuilds just those existing packages; ``existing_only`` never
    creates a package and renders the existing ones whose hook.json is now
    present. Neither mode creates packages for other jobs. Expired and skipped
    packages are only rebuilt when named in ``only_ids``.
    """
    documents = Path(documents_dir)
    destination = Path(output_dir)
    skip_log: list[dict[str, str]] = skipped if skipped is not None else []
    if applicant_status not in {"enrolled", "graduating", "exams_done", "graduated", "professional"}:
        raise ValueError(
            '[PROFILE: write "enrolled", "graduating", "exams_done", "graduated", or "professional" as applicant_status in config.yaml]'
        )
    template_candidates = sorted(documents.glob("Anschreiben*.docx"), key=lambda path: (len(path.stem), path.name.casefold()))
    template = template_candidates[0] if template_candidates else documents / "Anschreiben_Master.docx"
    stem = applicant_file_stem.strip() or template.stem.removeprefix("Anschreiben_") or "Bewerber"
    paragraph_bank_path = documents / "anschreiben_bausteine.yaml"
    attachments = documents / "Attachements"
    if not template.exists():
        raise FileNotFoundError(f"Cover-letter template does not exist: {template}")
    if not attachments.is_dir():
        raise FileNotFoundError(f"Attachments directory does not exist: {attachments}")
    if limit is not None and limit < 1:
        raise ValueError("limit must be positive")
    # Only paragraphs that pass the fact check (Output quality, 2026-12-10); with the ledger the two proofs of each
    # letter are chosen from all of them by the ad's must-haves (jobfilter/proofpick.py).
    bank = usable_paragraph_bank(paragraph_bank_path)
    refusals = bank_refusals(paragraph_bank_path)
    from . import evidence as _evidence
    choose_proofs = _evidence.ready()
    allowed_names = tuple(dict.fromkeys(_text(name) for name in attachment_allowlist if _text(name)))
    missing_attachments = [name for name in allowed_names if not (attachments / name).is_file()]
    if missing_attachments:
        raise FileNotFoundError("Allowlisted attachments do not exist: " + ", ".join(missing_attachments))
    enrolment_names = {name.casefold() for name in enrolment_attachment_names}
    selected_attachments = [
        name for name in allowed_names
        if applicant_status in {"enrolled", "graduating", "exams_done"} or name.casefold() not in enrolment_names
    ]
    only = {_text(value).lower() for value in only_ids if _text(value)}
    existing_only = existing_only or bool(only)
    from .fitgate import AgencyCap
    cap = AgencyCap(agency_cap, agency_names) if agency_cap and not existing_only else None
    seen_ids: set[str] = set()
    results: list[dict[str, object]] = []
    refused = 0
    existing_folders: dict[str, Path] | None = None
    if not dry_run:
        destination.mkdir(parents=True, exist_ok=True)
    for job in jobs:
        application_id = _application_id(job)
        if only and application_id not in only:
            continue
        seen_ids.add(application_id)
        if existing_folders is None:
            existing_folders = package_folders(destination)
        folder = existing_folders.get(application_id) or new_package_folder(destination, job.employer, job.title)
        existing_folders[application_id] = folder
        manifest_path = folder / "application.json"

        def skip(family_code: str, reason: str, detail: str = "") -> None:
            entry = {
                "family": family_code, "reason": reason,
                "title": job.title, "employer": job.employer,
            }
            if detail:
                entry["detail"] = detail
            if only:
                entry["application_id"] = application_id
            skip_log.append(entry)

        if existing_only and not manifest_path.exists():
            if only:
                skip("none", "no_existing_package")
            continue
        if known is not None and not manifest_path.exists() and known.match(job.title, job.employer, except_id=application_id):
            skip("none", "already_handled")
            continue
        try:
            family = _family_code(job)
        except ValueError:
            skip("none", "no_cv_family")
            continue
        chosen_bank = None
        try:
            proof: tuple[str, str] | None = _verified_proof(bank, family, refusals=refusals)
            proof_problem = ""
        except ValueError as error:
            proof = None
            proof_problem = str(error) if refusals else ""
        if choose_proofs and not dry_run:
            from .proofpick import choose
            folder_keys = _stored_bank_keys(folder) if (folder / "hook.json").exists() else []
            chosen_bank = choose(bank, family, ad=job.full_text, title=job.title, employer=job.employer,
                                 fixed=folder_keys)
            if chosen_bank is not None:
                proof = (chosen_bank.paragraphs[0], chosen_bank.paragraphs[1])
        if proof is None and (proof_picker is None or dry_run):
            from .paragraph_bank import short_families, strict
            if strict() and short_families(bank, [family]):
                # Strict paragraph bank (2026-12-13): no letter without two checked examples.
                proof_problem = (f"{family} has fewer than two paragraphs that pass the fact check, so no letter is "
                                 "written for it. Fix the paragraphs in anschreiben_bausteine.yaml (the doctor and "
                                 "tools/validate_bank.py name each sentence, its fact and what to do). "
                                 + proof_problem).strip()
            skip(family, "missing_evidence_paragraphs", proof_problem)
            continue  # with the experience bank the job may still get its proofs from there (below)
        suffix = family.removeprefix('B')
        cv = next(iter(sorted(documents.glob(f"*_{suffix}.docx"))), documents / f"Lebenslauf_{stem}_{suffix}.docx")
        if not cv.exists():
            skip(family, "missing_cv_file")
            continue
        cover_name = f"Anschreiben_{stem}_{_slug(job.employer, maximum=36)}.docx"
        if manifest_path.exists():
            try:
                existing = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                existing = {}
            existing_status = _text(existing.get("submission_status"))
            if existing_status in PROTECTED_STATUSES:
                if only:
                    skip(family, "protected_status")
                continue
            if existing_status in {"expired", "skipped"} and application_id not in only:
                continue  # never bring retired packages back unless named explicitly
            if not force and not (existing_status == "needs_hook" and (folder / "hook.json").exists()):
                if only:
                    skip(family, "needs_force")
                continue
        if cap is not None and not manifest_path.exists():
            waiting = cap.refuse(job)
            if waiting:
                skip(family, "agency_cap", waiting)
                continue
        hook = _load_hook(folder / "hook.json") if folder.exists() else None
        status = "planned_needs_hook" if dry_run and hook is None else "planned" if dry_run else "needs_hook"
        built_cv: Path | None = None
        built: Mapping[str, object] = {}
        if cv_builder is not None and not dry_run:
            scratch = destination / ".cv_from_data"
            scratch.mkdir(parents=True, exist_ok=True)
            built = cv_builder(family, scratch / cv.name, job)
            if not built.get("ok"):
                skip(family, "cv_from_data", str(built.get("reason") or ""))
                refused += 1
                if not results and refused >= CV_REFUSALS_BEFORE_STOP and not existing_only:
                    # Every CV so far was refused by the fact check: the cause is in the person's CV data or ledger,
                    # not in the jobs. Stop instead of trying every job for many minutes.
                    skip_log.append({"title": "Stopped early", "employer": f"after {refused} refused CVs", "family": family,
                                     "reason": "cv_from_data", "detail": "stopped: fix the CV data or the ledger first "
                                     "(python tools/cv_selection.py check), then run Prepare again"})
                    break
                continue
            if not built.get("fallback"):  # fallback: this family keeps its family DOCX (no selection file, ...)
                built_cv = scratch / cv.name
                _discard(built_cv.with_suffix(".txt"))
        picked: Mapping[str, object] | None = None
        if proof_picker is not None and not dry_run:
            # The hook may already be written against two stories: the picker keeps them while they stay usable.
            keep = _stored_picks(folder) if hook is not None else None
            picked = proof_picker(job, family, dict(built.get("tailoring") or {}) or None, built_cv or cv, keep=keep)
            if picked:
                proof = tuple(str(text) for text in picked["proof_paragraphs"])[:2]  # type: ignore[index]
        if proof is None:
            if built_cv is not None:
                _discard(built_cv)
            skip(family, "missing_evidence_paragraphs", proof_problem)
            continue
        chosen_projects: list[tuple[Project, str]] = []
        project_slots = 0
        if github_projects:
            try:
                project_slots = cv_project_slot_count(built_cv or cv)
            except (zipfile.BadZipFile, KeyError, etree.XMLSyntaxError):
                project_slots = 0  # unreadable CV: keep its projects as they are
        if project_slots:
            chosen_projects = select_projects(
                github_projects,
                slots=project_slots,
                job_title=job.title,
                job_text=" ".join((
                    job.title, job.family_hits, job.analysis_task_hits, job.method_hits,
                    job.tool_hits, brief_excerpt(job.full_text)[0],  # tasks and profile, not boilerplate
                )),
                primary_family=job.primary_cv_family,
                secondary_family=job.secondary_cv_family,
                pinned_text=" ".join(proof),
            )
        if not dry_run:
            folder.mkdir(parents=True, exist_ok=True)
            if built_cv is not None:
                _move(built_cv, folder / cv.name)
                if built.get("tailoring"):
                    # The CV Tailoring record: the family selection, every change with its reason, the coverage.
                    atomic_write_json(folder / "cv_tailoring.json", {**dict(built["tailoring"]), "cv_file": cv.name})
                else:
                    _discard((folder / "cv_tailoring.json"))
                if built.get("ats"):
                    # ATS Match (setting ats_match): the ad's keywords and the estimate, made without tokens.
                    atomic_write_json(folder / "ats_match.json", dict(built["ats"]))
            else:
                shutil.copy2(cv, folder / cv.name)
                _discard((folder / "cv_tailoring.json"))  # an older adapted CV is no longer in the package
            if chosen_projects:
                shown = {
                    title.casefold()
                    for title in place_projects_in_cv(folder / cv.name, [project for project, _ in chosen_projects])
                }
                chosen_projects = [(project, reason) for project, reason in chosen_projects if project.title.casefold() in shown]
        project_record = [
            # cv_line: a CV rebuilt in the app (undo, rewording) gets the same project lines again.
            {"title": project.title, "repo": project.repo, "url": project.url, "reason": reason,
             "cv_line": project.cv_line}
            for project, reason in chosen_projects
        ]
        if not dry_run:
            # Certificates are not copied into the package: the manifest names them and everything that
            # sends them reads the one original folder (Job App Docs/Attachements).
            ad_excerpt, excerpt_source = brief_excerpt(job.full_text)
            brief = {
                "title": job.title,
                "employer": job.employer,
                "location": job.location,
                "family": family,
                "applicant_status": applicant_status,
                "graduation_date": graduation_date,
                "external_url": job.external_url,
                "analysis_task_hits": job.analysis_task_hits,
                "method_hits": job.method_hits,
                "tool_hits": job.tool_hits,
                "cv_projects": [entry["title"] for entry in project_record],
                "ad_text_source": excerpt_source,
                "ad_text": ad_excerpt,
                "ad_text_full": full_ad_text(job.full_text),
                "ad_text_full_source": "full" if full_ad_text(job.full_text) else "excerpt",
                "applicant_facts": applicant_facts,
                # With the experience bank on: which proofs the letter has and why (the setting off: as before). With
                # the ledger: the paragraphs chosen by the ad's must-haves and whether one serves a must-have.
                **(dict(picked) if picked else chosen_bank.brief() if chosen_bank is not None
                   else {"proof_source": "paragraph bank"} if proof_picker is not None else {}),
                **(_proof_fit(proof, job) if picked and choose_proofs else {}),
                **({} if picked else _proof_warnings(chosen_bank, family, refusals)),
            }
            atomic_write_json(folder / "letter_brief.json", brief)
            # The whole ad with its line breaks, for the tracker's sheet "Texte" (setting tracker_texts); the brief
            # keeps the first 15,000 characters on one line for the requests.
            full_ad = _repair_text(job.full_text)
            if full_ad.strip():
                atomic_write_text(folder / "stellenanzeige.txt", full_ad.strip() + "\n")
            if hook is not None:
                tailor_cover_letter(
                    template, folder / cover_name, job,
                    proof_paragraphs=proof, hook=hook, applicant_status=applicant_status,
                    graduation_date=graduation_date, start_date=start_date, attachments=selected_attachments,
                )
                status = "not_submitted"
            manifest = asdict(job) | {
                "manifest_version": MANIFEST_VERSION,
                "application_id": application_id,
                "application_url": job.application_url,
                "applicant_status": applicant_status,
                "graduation_date": graduation_date,
                "selected_cv": cv.name,
                "cv_version": str(built.get("cv_version") or family),
                "cv_changes": sum(1 for change in dict(built.get("tailoring") or {}).get("changes") or []
                                  if change.get("active")),
                "cv_github_projects": project_record,
                "cover_letter": cover_name if hook is not None else "",
                "attachments": selected_attachments,
                "submission_status": status,
                "submission_mode": "manual_extension_handoff",
                "autofill_handoff": "jobfilter_extension",
                "cover_letter_token_usage": 0,
            }
            if chances and application_id in chances:
                manifest["chance"] = dict(chances[application_id])
            atomic_write_json(manifest_path, manifest)
        results.append({
            "queue_rank": job.queue_rank,
            "source_sheet": job.source_sheet,
            "score": job.score,
            "title": job.title,
            "employer": job.employer,
            "url": job.url,
            "external_url": job.external_url,
            "application_url": job.application_url,
            "application_id": application_id,
            "selected_cv": cv.name,
            "github_projects": [entry["title"] for entry in project_record],
            "cover_letter": cover_name if hook is not None else "",
            "attachments_dir": str(attachments),
            "package_dir": str(folder),
            "status": status,
        })
        if cap is not None:
            cap.take(job)
        if limit is not None and len(results) >= limit:
            break
    for missing_id in sorted(only - seen_ids):
        skip_log.append({
            "family": "none", "reason": "not_in_workbook",
            "title": missing_id, "employer": "", "application_id": missing_id,
        })
    if not dry_run:
        scratch = destination / ".cv_from_data"
        try:  # CVs built from data were moved into their packages
            if scratch.is_dir() and not any(scratch.iterdir()):
                _discard(scratch)  # may stay when a sync program still holds it (Windows, OneDrive)
        except OSError:
            pass
        _queue_rows(destination)
    return results
