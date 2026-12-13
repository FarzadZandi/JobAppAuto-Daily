"""Structured CV data for application forms: work stations, education, skills and languages.

The person's file is ``Job App Docs/lebenslauf_daten.yaml`` (private, not in git). Guide stage 6 writes it from
Teil A of the master CV; ``lebenslauf_daten.example.yaml`` shows the format with a fictional person. The export
gives the validated data to the browser extension, which fills repeating work-experience and education entries,
skills and languages with it. Nothing here calls a network service or a model.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Mapping

import yaml

EXAMPLE_NAME = "lebenslauf_daten.example.yaml"
TOP_KEYS = ("work", "education", "skills", "languages")
WORK_KEYS = ("id", "title", "employer", "city", "country", "start", "end", "current", "description")
EDUCATION_KEYS = ("id", "degree", "field", "field_en", "school", "city", "country", "start", "end", "grade")
# Station ids link the evidence ledger (Job App Docs/nachweise.yaml) and the per-family CV selection to a work or
# education entry: short, lowercase, unique ("beispiel-analyst"). Entries without an id get one from employer and
# start (work) or school and degree (education), which changes when those change.
STATION_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,47}")
_FOLD = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})
LANGUAGE_KEYS = ("language", "level")
LEVELS = ("A1", "A2", "B1", "B2", "C1", "C2", "Muttersprache")
NATIVE_WORDS = {"muttersprache", "muttersprachlich", "native", "mother tongue", "erstsprache"}
# Degree text -> level the extension matches against portal options ("Master's degree", "Bachelor of Science" ...).
DEGREE_LEVELS = (
    ("doctorate", r"\b(?:dr\.?|ph\.?\s?d\.?|doktor\w*|promotion|doctorate|doctor of)\b"),
    ("master", r"\b(?:m\.?\s?sc\.?|m\.?\s?a\.?|m\.?\s?eng\.?|m\.?\s?ed\.?|mba|ll\.?\s?m\.?|master\w*|magister|diplom\w*|staatsexamen)\b"),
    ("bachelor", r"\b(?:b\.?\s?sc\.?|b\.?\s?a\.?|b\.?\s?eng\.?|ll\.?\s?b\.?|bachelor\w*)\b"),
    ("high_school", r"\b(?:abitur|allgemeine hochschulreife|fachhochschulreife|fachabitur|high school|matura)\b"),
    ("vocational", r"\b(?:ausbildung|berufsausbildung|apprenticeship|vocational)\b"),
)
_MONTH_YEAR = re.compile(r"(?:(0?[1-9]|1[0-2])\s*[/.]\s*)?((?:19|20)\d{2})")


class CvDataError(ValueError):
    """The CV data file is missing or not valid; the message names every problem."""


def degree_level(degree: str) -> str:
    text = str(degree or "").casefold()
    for level, pattern in DEGREE_LEVELS:
        if re.search(pattern, text):
            return level
    return ""


def language_level(value: object) -> str:
    """Normalise a language level to A1..C2 or Muttersprache; empty when it is not one of them."""
    text = " ".join(str(value or "").split())
    if text.casefold() in NATIVE_WORDS:
        return "Muttersprache"
    match = re.fullmatch(r"([abcABC][12])(?:\s*\(.*\))?", text)
    return match.group(1).upper() if match else ""


def parse_month_year(value: object) -> tuple[int, int] | None:
    """MM/JJJJ -> (year, month); JJJJ alone -> (year, 0). None when the text is no such date."""
    match = _MONTH_YEAR.fullmatch(str(value or "").strip())
    if not match:
        return None
    return int(match.group(2)), int(match.group(1) or 0)


def _text(value: object) -> str:
    return " ".join(str(value if value is not None else "").split())


def slug(value: object) -> str:
    """Lowercase ASCII slug for derived station ids: "Beispiel Logistik GmbH" -> "beispiel-logistik-gmbh"."""
    text = _text(value).casefold().translate(_FOLD)
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def _station_ids(data: dict[str, Any], problems: list[str]) -> None:
    """Check the given ids and derive the missing ones; every work and education entry ends with a unique id."""
    seen: dict[str, str] = {}
    for section in ("work", "education"):
        for index, entry in enumerate(data[section], 1):
            where = f"{section} {index}"
            given = entry.get("id", "")
            if given and not STATION_ID.fullmatch(given):
                problems.append(f"{where}: id must be lowercase letters, digits, - or _ (for example beispiel-analyst), not {given!r}")
            if given and given in seen:
                problems.append(f"{where}: id {given} is used twice (also {seen[given]})")
            if given:
                seen.setdefault(given, where)
    for section in ("work", "education"):
        for index, entry in enumerate(data[section], 1):
            if entry.get("id"):
                continue
            if section == "work":
                base = slug(f"{entry['employer']} {entry['start'].replace('/', ' ')}")
            else:
                base = slug(f"{entry['school']} {entry['level'] or entry['degree']}")
            base = (base or section)[:44].strip("-")
            candidate, number = base, 2
            while candidate in seen:
                candidate, number = f"{base}-{number}", number + 1
            entry["id"] = candidate
            seen[candidate] = f"{section} {index}"


def stations(data: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Station id -> its work or education entry (with "section" set to work or education)."""
    found: dict[str, dict[str, Any]] = {}
    for section in ("work", "education"):
        for entry in data.get(section) or []:
            if isinstance(entry, Mapping) and entry.get("id"):
                found[str(entry["id"])] = {**entry, "section": section}
    return found


def _bool(value: object, where: str, problems: list[str]) -> bool:
    if isinstance(value, bool):
        return value
    text = _text(value).casefold()
    if text in {"", "no", "nein", "false"}:
        return False
    if text in {"yes", "ja", "true"}:
        return True
    problems.append(f"{where}: current must be yes or no")
    return False


def _unknown(entry: Mapping[str, Any], allowed: Iterable[str], where: str, problems: list[str]) -> None:
    extra = sorted(set(entry) - set(allowed))
    if extra:
        problems.append(f"{where}: unknown keys {', '.join(map(str, extra))}")


def _dates(entry: dict[str, Any], where: str, problems: list[str], *, current: bool, end_required: bool) -> None:
    start = parse_month_year(entry["start"]) if entry["start"] else None
    end = parse_month_year(entry["end"]) if entry["end"] else None
    # Stored as MM/JJJJ (or JJJJ when the person knows only the year): the extension splits it per field.
    for key, parsed in (("start", start), ("end", end)):
        if parsed:
            entry[key] = f"{parsed[1]:02d}/{parsed[0]}" if parsed[1] else str(parsed[0])
    if entry["start"] and not start:
        problems.append(f"{where}: start must be MM/JJJJ (or JJJJ), not {entry['start']!r}")
    if entry["end"] and not end:
        problems.append(f"{where}: end must be MM/JJJJ (or JJJJ), not {entry['end']!r}")
    if current and entry["end"]:
        problems.append(f"{where}: a current station has no end date")
    if end_required and not current and not entry["end"]:
        problems.append(f"{where}: end is missing (or set current: yes)")
    if start and end and (end[0], end[1] or 12) < (start[0], start[1] or 1):
        problems.append(f"{where}: end {entry['end']} is before start {entry['start']}")
    if start and current:
        today = date.today()
        if (start[0], start[1] or 1) > (today.year, today.month):
            problems.append(f"{where}: a current station cannot start in the future")


def validate_cv_data(raw: object, *, tier2_skills: Iterable[str] = (), profile: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Return the cleaned CV data or raise CvDataError with every problem found."""
    problems: list[str] = []
    if not isinstance(raw, Mapping):
        raise CvDataError("The file must contain the sections work, education, skills and languages.")
    _unknown(raw, TOP_KEYS, "file", problems)
    data: dict[str, Any] = {"work": [], "education": [], "skills": [], "languages": []}
    for index, item in enumerate(raw.get("work") or [], 1):
        where = f"work {index}"
        if not isinstance(item, Mapping):
            problems.append(f"{where}: must be a list entry with title, employer, ...")
            continue
        _unknown(item, WORK_KEYS, where, problems)
        entry = {key: _text(item.get(key)) for key in WORK_KEYS if key not in {"current", "description"}}
        entry["id"] = entry["id"].casefold()
        entry["current"] = _bool(item.get("current"), where, problems)
        bullets = item.get("description") or []
        if isinstance(bullets, str):
            bullets = [bullets]
        entry["description"] = [_text(bullet) for bullet in bullets if _text(bullet)]
        for key in ("title", "employer", "start"):
            if not entry[key]:
                problems.append(f"{where}: {key} is missing")
        _dates(entry, where, problems, current=entry["current"], end_required=True)
        data["work"].append(entry)
    if sum(1 for entry in data["work"] if entry["current"]) > 3:
        problems.append("work: more than three current stations")
    for index, item in enumerate(raw.get("education") or [], 1):
        where = f"education {index}"
        if not isinstance(item, Mapping):
            problems.append(f"{where}: must be a list entry with degree, school, ...")
            continue
        _unknown(item, EDUCATION_KEYS, where, problems)
        entry = {key: _text(item.get(key)) for key in EDUCATION_KEYS}
        entry["id"] = entry["id"].casefold()
        for key in ("degree", "school"):
            if not entry[key]:
                problems.append(f"{where}: {key} is missing")
        entry["level"] = degree_level(entry["degree"])
        _dates(entry, where, problems, current=False, end_required=False)
        data["education"].append(entry)
    seen: set[str] = set()
    basic = {str(skill).casefold() for skill in tier2_skills if str(skill).strip()}
    for skill in raw.get("skills") or []:
        name = _text(skill)
        if not name or name.casefold() in seen:
            continue
        if name.casefold() in basic:
            problems.append(f"skills: {name} is basic knowledge only (tier2_skills), not a form skill")
            continue
        seen.add(name.casefold())
        data["skills"].append(name)
    for index, item in enumerate(raw.get("languages") or [], 1):
        where = f"language {index}"
        if not isinstance(item, Mapping):
            problems.append(f"{where}: must be a list entry with language and level")
            continue
        _unknown(item, LANGUAGE_KEYS, where, problems)
        name, level = _text(item.get("language")), language_level(item.get("level"))
        if not name:
            problems.append(f"{where}: language is missing")
        if not level:
            problems.append(f"{where}: level must be one of {', '.join(LEVELS)}, not {item.get('level')!r}")
        data["languages"].append({"language": name, "level": level})
    # The form must never claim a language level the profile does not state.
    for key, names in (("german_level", {"deutsch", "german"}), ("english_level", {"englisch", "english"})):
        stated = language_level((profile or {}).get(key))
        for entry in data["languages"]:
            if entry["language"].casefold() in names and stated and entry["level"] and entry["level"] != stated:
                problems.append(f"languages: {entry['language']} {entry['level']} differs from {key} {stated} in the profile")
    if not any(data[key] for key in TOP_KEYS):
        problems.append("file: no work, education, skills or languages")
    _station_ids(data, problems)
    if problems:
        raise CvDataError("; ".join(problems))
    return data


def load_cv_data(path: str | Path, *, tier2_skills: Iterable[str] = (), profile: Mapping[str, Any] | None = None) -> dict[str, Any]:
    cv_path = Path(path)
    if not cv_path.is_file():
        raise CvDataError(f"CV data for forms not found: {cv_path}. Guide stage 6 writes it from the master CV, Teil A.")
    try:
        raw = yaml.safe_load(cv_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise CvDataError(f"{cv_path} is not valid YAML: {error}") from error
    try:
        return validate_cv_data(raw, tier2_skills=tier2_skills, profile=profile)
    except CvDataError as error:
        raise CvDataError(f"{cv_path}: {error}") from error


def cv_data_status(path: str | Path, *, tier2_skills: Iterable[str] = (), profile: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Machine-readable state for doctor --json: exists, valid, counts and the problems."""
    cv_path = Path(path)
    status: dict[str, Any] = {"path": str(cv_path), "exists": cv_path.is_file(), "valid": False, "error": "",
                              "work": 0, "education": 0, "skills": 0, "languages": 0}
    if not status["exists"]:
        status["error"] = "missing: guide stage 6 writes it"
        return status
    try:
        data = load_cv_data(cv_path, tier2_skills=tier2_skills, profile=profile)
    except CvDataError as error:
        status["error"] = str(error)[:600]
        return status
    status.update({"valid": True, **{key: len(data[key]) for key in TOP_KEYS}})
    return status
