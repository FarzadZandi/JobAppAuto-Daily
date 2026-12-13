"""Evidence ledger for the app: ``Job App Docs/nachweise.yaml``, one entry per fact about the applicant.

The setup guide writes it from the confirmed ledger of stage 2 (``tools/build_nachweise.py``, guide stage 11);
``nachweise.example.yaml`` shows the format with a fictional person. Each entry says what is true (``statement``),
where it happened (``station``: an id of ``lebenslauf_daten.yaml``, or empty for facts such as a certificate),
which tools it shows and at which tier (T1 applied, T2 basic knowledge, U unclear), every number with a
provenance tag, the source, and whether the person confirmed it (a date) or not yet.

Provenance tags come from leansii/vouch-skills (MIT, design only; THIRD_PARTY_NOTICES.md). In this app:
verifiable and from-cv numbers may be printed, an estimate only as an estimate (rund, etwa, circa), cannot-confirm
never. The evidence checker (``jobfilter/evidence.py``) reads this file through ``load_ledger``. Nothing here
calls a network service or a model.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable, Mapping

import yaml

from .germantext import fold, number_of, numbers, same_value, unit_factor

EXAMPLE_NAME = "nachweise.example.yaml"
TIERS = ("T1", "T2", "U")
PROVENANCES = ("verifiable", "estimate", "from-cv", "cannot-confirm")
# Most cautious last: a fact may only become more cautious on its way to the page (vouch-skills).
CAUTION = {name: index for index, name in enumerate(PROVENANCES)}
ENTRY_KEYS = ("id", "station", "statement", "tools", "tier", "numbers", "source", "confirmed", "confirmed_in")
# How the person confirmed an entry (Fast Setup, 2026-12-04): "list" = in the one list they read once and corrected,
# "question" = on its own; empty = before Fast Setup or not said. Both count as confirmed by the person. "not-sure"
# (with an empty confirmed): the person was asked and was not sure; it is never printed and never asked again.
CONFIRMED_IN = ("", "list", "question", "not-sure")
NUMBER_KEYS = ("value", "unit", "provenance")
ENTRY_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}")
_NO = {"", "no", "nein", "false", "offen", "open"}


class LedgerError(ValueError):
    """The ledger file is missing or not valid; the message names every problem."""


def _text(value: object) -> str:
    return " ".join(str(value if value is not None else "").split())


def _confirmed(value: object, where: str, problems: list[str]) -> str:
    """Confirmation date as YYYY-MM-DD, or "" when the person has not confirmed the entry yet."""
    if value is None or value is False:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = _text(value)
    if text.casefold() in _NO:
        return ""
    for pattern in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(text, pattern).date().isoformat()
        except ValueError:
            pass
    problems.append(f"{where}: confirmed must be the date the person confirmed it (YYYY-MM-DD) or empty, not {text!r}")
    return ""


def _number(item: object, where: str, problems: list[str]) -> dict[str, Any] | None:
    if not isinstance(item, Mapping):
        problems.append(f"{where}: each number needs value, unit and provenance")
        return None
    extra = sorted(set(map(str, item)) - set(NUMBER_KEYS))
    if extra:
        problems.append(f"{where}: unknown keys {', '.join(extra)}")
    value = _text(item.get("value"))
    provenance = _text(item.get("provenance")).casefold()
    unit = _text(item.get("unit"))
    if "%" in value and not unit:
        unit = "%"
    # "2,5" with unit "Mio." is 2,500,000; "3,66" with "Mio. €", or "3,66 Mio. €" alone, is one number with its unit
    # (Setup for anyone, 2026-12-11); "zwei" is 2.
    parsed, kind = number_of(value, unit)
    if parsed is None:
        problems.append(f"{where}: value must be a number such as 12, 1.200 or 35, not {value!r}")
    if provenance not in PROVENANCES:
        problems.append(f"{where}: provenance must be one of {', '.join(PROVENANCES)}, not {item.get('provenance')!r}")
    if not kind:
        kind = unit_factor(unit)[0]
    return {"value": value.replace("%", "").strip(), "number": parsed, "unit": unit, "unit_kind": kind,
            "provenance": provenance}


def _tools(value: object, where: str, problems: list[str]) -> list[str]:
    if value in (None, ""):
        return []
    items = [value] if isinstance(value, str) else value
    if not isinstance(items, list):
        problems.append(f"{where}: tools must be a list of names")
        return []
    names: list[str] = []
    for item in items:
        name = _text(item)
        if name and name.casefold() not in {existing.casefold() for existing in names}:
            names.append(name)
    return names


def validate_ledger(
    raw: object, *, cv_data: Mapping[str, Any] | None = None, tier2_skills: Iterable[str] = (),
) -> dict[str, Any]:
    """Return the cleaned ledger ``{"entries": [...]}`` or raise LedgerError with every problem found.

    ``cv_data`` is the validated ``lebenslauf_daten.yaml`` (``jobfilter.cvdata.load_cv_data``): every station id
    must exist there. ``tier2_skills`` comes from the answer bank: every T2 tool must be listed there, and no T1
    entry may list one of them.
    """
    problems: list[str] = []
    if isinstance(raw, list):
        raw = {"entries": raw}
    if not isinstance(raw, Mapping):
        raise LedgerError("The file must contain the list entries (id, station, statement, tools, tier, numbers, source, confirmed).")
    extra = sorted(set(map(str, raw)) - {"entries"})
    if extra:
        problems.append(f"file: unknown keys {', '.join(extra)}")
    from .cvdata import stations
    known_stations = stations(cv_data) if cv_data else {}
    basic = {fold(skill): _text(skill) for skill in tier2_skills if _text(skill)}
    entries: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(raw.get("entries") or [], 1):
        label = f"entry {index}"
        if not isinstance(item, Mapping):
            problems.append(f"{label}: must be a list entry with id, station, statement, ...")
            continue
        entry_id = _text(item.get("id"))
        where = f"entry {entry_id or index}"
        unknown = sorted(set(map(str, item)) - set(ENTRY_KEYS))
        if unknown:
            problems.append(f"{where}: unknown keys {', '.join(unknown)}")
        if not entry_id:
            problems.append(f"{label}: id is missing")
        elif not ENTRY_ID.fullmatch(entry_id):
            problems.append(f"{where}: id must be letters, digits, - or _ (for example N01), not {entry_id!r}")
        elif entry_id.casefold() in seen:
            problems.append(f"{where}: id is used twice")
        seen.add(entry_id.casefold())
        station = _text(item.get("station")).casefold()
        if station and cv_data is None:
            problems.append(f"{where}: station {station} cannot be checked without a valid lebenslauf_daten.yaml")
        elif station and station not in known_stations:
            problems.append(f"{where}: station {station} is not an id in lebenslauf_daten.yaml")
        statement = _text(item.get("statement"))
        if not statement:
            problems.append(f"{where}: statement is missing")
        tier = _text(item.get("tier")).upper()
        if tier not in TIERS:
            problems.append(f"{where}: tier must be T1, T2 or U, not {item.get('tier')!r}")
        tools = _tools(item.get("tools"), where, problems)
        if tier == "T2":
            for tool in tools:
                if fold(tool) not in basic:
                    problems.append(f"{where}: T2 tool {tool} is not in tier2_skills of the answer bank")
        elif tier == "T1":
            for tool in tools:
                if fold(tool) in basic:
                    problems.append(f"{where}: {tool} is basic knowledge (tier2_skills) and cannot be a T1 tool")
        raw_numbers = item.get("numbers") or []
        if not isinstance(raw_numbers, list):
            problems.append(f"{where}: numbers must be a list")
            raw_numbers = []
        parsed = [number for position, value in enumerate(raw_numbers, 1)
                  if (number := _number(value, f"{where} number {position}", problems))]
        listed = [number["number"] for number in parsed if number["number"] is not None]
        for found in numbers(statement, words=False):
            if not any(same_value(found.value, value) or abs(found.value - value) < 1e-9 for value in listed):
                problems.append(f"{where}: the number {found.shown} in the statement has no provenance under numbers")
        # Setup for anyone (2026-12-11): a number word ("zwei") is a number like its digits. One the stage 2 ledger did
        # not tag is part of the statement the person confirmed, in their own words: it counts as from-cv, so the
        # checker knows it ("zwei Großkunden" in a CV line is this fact, not an invented number).
        for found in numbers(statement, words=True):
            if found.word and not any(same_value(found.value, value) for value in listed):
                parsed.append({"value": found.text, "number": found.value, "unit": "", "unit_kind": "",
                               "provenance": "from-cv", "implicit": True})
                listed.append(found.value)
        source = _text(item.get("source"))
        if not source:
            problems.append(f"{where}: source is missing (document, page or 'Auskunft der Person, <Datum>')")
        confirmed_in = _text(item.get("confirmed_in")).casefold()
        if confirmed_in not in CONFIRMED_IN:
            problems.append(f"{where}: confirmed_in must be list, question or not-sure, not {item.get('confirmed_in')!r}")
        entries.append({
            "id": entry_id, "station": station, "statement": statement, "tools": tools, "tier": tier,
            "numbers": parsed, "source": source, "confirmed": _confirmed(item.get("confirmed"), where, problems),
            "confirmed_in": confirmed_in,
        })
    if not entries and not problems:
        problems.append("file: no entries")
    if problems:
        raise LedgerError("; ".join(problems))
    return {"entries": entries}


def load_ledger(
    path: str | Path, *, cv_data: Mapping[str, Any] | None = None, tier2_skills: Iterable[str] = (),
) -> dict[str, Any]:
    ledger_path = Path(path)
    if not ledger_path.is_file():
        raise LedgerError(f"Evidence ledger not found: {ledger_path}. Guide stage 11 writes it from the confirmed ledger of stage 2.")
    try:
        raw = yaml.safe_load(ledger_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise LedgerError(f"{ledger_path} is not valid YAML: {error}") from error
    try:
        return validate_ledger(raw, cv_data=cv_data, tier2_skills=tier2_skills)
    except LedgerError as error:
        raise LedgerError(f"{ledger_path}: {error}") from error


_WORD_ONLY = re.compile(r"^(?:auskunft der person|angabe der person|laut person)|(?:linkedin|xing)-profil|^github\b",
                        re.IGNORECASE)


def rests_on_word(entry: Mapping[str, Any]) -> bool:
    """True when no document backs the fact: its source is only the person's word ("Auskunft der Person, <date>"),
    perhaps with their own online profile (Setup for Everyone, 2026-12-02). Works for a stage 2 ledger row
    (source, source_file) and for an entry of nachweise.yaml (source)."""
    parts = [part.strip() for field in ("source_file", "source") for part in re.split(r";", _text(entry.get(field)))]
    parts = [part for part in parts if part]
    return not any(not _WORD_ONLY.search(part) for part in parts)


def ledger_counts(ledger: Mapping[str, Any]) -> dict[str, int]:
    entries = list(ledger.get("entries") or [])
    all_numbers = [number for entry in entries for number in entry["numbers"]]
    return {
        "entries": len(entries),
        "t1": sum(entry["tier"] == "T1" for entry in entries),
        "t2": sum(entry["tier"] == "T2" for entry in entries),
        "u": sum(entry["tier"] == "U" for entry in entries),
        "confirmed": sum(bool(entry["confirmed"]) for entry in entries),
        "confirmed_in_list": sum(bool(entry["confirmed"]) and entry.get("confirmed_in") == "list" for entry in entries),
        "to_confirm": sum(not entry["confirmed"] for entry in entries),
        "numbers": len(all_numbers),
        "estimates": sum(number["provenance"] == "estimate" for number in all_numbers),
        "cannot_confirm": sum(number["provenance"] == "cannot-confirm" for number in all_numbers),
        "on_word": sum(entry["tier"] == "T1" and rests_on_word(entry) for entry in entries),
    }


def ledger_status(
    path: str | Path, *, cv_data: Mapping[str, Any] | None = None, cv_error: str = "", tier2_skills: Iterable[str] = (),
) -> dict[str, Any]:
    """Machine-readable state for doctor --json: exists, valid, counts and the problems."""
    ledger_path = Path(path)
    status: dict[str, Any] = {"path": str(ledger_path), "exists": ledger_path.is_file(), "valid": False, "error": "",
                              **{key: 0 for key in ("entries", "t1", "t2", "u", "confirmed", "to_confirm",
                                                     "numbers", "estimates", "cannot_confirm")}}
    if not status["exists"]:
        status["error"] = "missing: guide stage 11 writes it; until then the old checks run alone"
        return status
    try:
        ledger = load_ledger(ledger_path, cv_data=cv_data, tier2_skills=tier2_skills)
    except LedgerError as error:
        detail = str(error)
        if cv_error and cv_data is None:
            detail += f" (lebenslauf_daten.yaml: {cv_error})"
        status["error"] = detail[:600]
        return status
    status.update({"valid": True, **ledger_counts(ledger)})
    return status
