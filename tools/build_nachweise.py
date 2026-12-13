"""Convert the confirmed ledger of guide stage 2 (workspace/evidence/ledger.json) into the app's evidence ledger
(Job App Docs/nachweise.yaml), then check it with the app's rules.

Rows the audit marked UNSUPPORTED or CONTRADICTED are left out. AMBIGUOUS rows become tier U (never printed, shown
for confirmation). A row's station is its "station" id, or the work or education entry of lebenslauf_daten.yaml whose
employer (or school) and role match. A number in a claim without a provenance tag gets "cannot-confirm": it is
never printed until the person tags it. "confirmed" is the row's confirmed_by_person date.

When the output file exists, its entries that do not come from the stage 2 ledger (details the person confirmed in
guide stage 5b, tools/detail_agent.py, and entries written by hand) are kept after the converted ones. A detail
whose experience the audit left out is dropped with a note.

Usage: python tools/build_nachweise.py LEDGER_JSON --cv-data lebenslauf_daten.yaml --out nachweise.yaml
       [--answers antworten.yaml] [--tier2 "SAP, Power BI"]
"""
from __future__ import annotations

import re
import argparse
import json
import sys
from pathlib import Path
from typing import Any, Mapping

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jobfilter.cvdata import CvDataError, load_cv_data, stations  # noqa: E402
from jobfilter.germantext import fold, numbers  # noqa: E402
from jobfilter.ledger import LedgerError, ledger_counts, validate_ledger  # noqa: E402

DROPPED = {"UNSUPPORTED", "CONTRADICTED"}
HEADER = """\
# Evidence ledger for the app (Nachweise), written by tools/build_nachweise.py from workspace/evidence/ledger.json.
# Format and rules: nachweise.example.yaml. Change facts in the stage 2 ledger and convert again, or edit here and
# run python tools/check_nachweise.py. confirmed = the date the person confirmed the entry; empty = never printed.
"""


def _text(value: object) -> str:
    return " ".join(str(value if value is not None else "").split())


def match_station(row: Mapping[str, Any], known: Mapping[str, Mapping[str, Any]]) -> str:
    """The station id of a ledger row: its own "station", or the entry whose employer or school and role match."""
    given = _text(row.get("station")).casefold()
    if given:
        return given
    place = fold(row.get("employer_or_source"))
    role = fold(row.get("role_or_project"))
    if not place:
        return ""
    candidates = [key for key, entry in known.items()
                  if place in {fold(entry.get("employer")), fold(entry.get("school"))} - {""}]
    if len(candidates) > 1 and role:
        narrowed = [key for key in candidates if role and role in fold(known[key].get("title") or known[key].get("degree"))]
        candidates = narrowed or candidates
    return candidates[0] if len(candidates) == 1 else ""


def convert(rows: list[Mapping[str, Any]], cv_data: Mapping[str, Any] | None) -> tuple[dict[str, Any], list[str]]:
    """(ledger for nachweise.yaml, notes for the person)."""
    known = stations(cv_data) if cv_data else {}
    entries: list[dict[str, Any]] = []
    notes: list[str] = []
    for row in rows:
        entry_id = _text(row.get("evidence_id") or row.get("id"))
        audit = _text(row.get("audit_status")).upper()
        if audit in DROPPED:
            notes.append(f"{entry_id}: left out ({audit})")
            continue
        statement = _text(row.get("statement") or row.get("claim"))
        tier = "U" if audit == "AMBIGUOUS" else (_text(row.get("tier") or row.get("evidence_tier")).upper()[:2] or "U")
        station = match_station(row, known)
        if not station and _text(row.get("employer_or_source")) and _text(row.get("category")).casefold() not in {
                "certificate", "zertifikat", "course", "kurs", "language", "sprache"}:
            notes.append(f"{entry_id}: no station found for {_text(row.get('employer_or_source'))!r}; set its station id")
        tagged = [dict(item) for item in row.get("numbers") or [] if isinstance(item, Mapping)]
        for item in tagged:  # "200.000 €" is stored as value 200.000 with unit €
            item["unit"] = _text(item.get("unit")) or _unit(_text(item.get("value")))
            item["value"] = _bare(_text(item.get("value")))
        listed = {fold(_text(item.get("value"))) for item in tagged}
        for number in numbers(statement, words=False):
            raw = _bare(number.text)
            if fold(raw) not in listed:
                tagged.append({"value": raw, "unit": number.unit, "provenance": "cannot-confirm"})
                notes.append(f"{entry_id}: {number.shown} has no provenance tag: set to cannot-confirm (never printed)")
        source = _text(row.get("source"))
        if not source:
            source = ", ".join(part for part in (_text(row.get("source_file")), _text(row.get("source_location"))) if part)
        entry: dict[str, Any] = {"id": entry_id, "station": station, "statement": statement,
                                 "tools": [_text(tool) for tool in row.get("tools") or [] if _text(tool)],
                                 "tier": tier}
        if tagged:
            entry["numbers"] = [{"value": _text(item.get("value")), "unit": _text(item.get("unit")),
                                 "provenance": _text(item.get("provenance")).casefold()} for item in tagged]
        entry["source"] = source
        entry["confirmed"] = _text(row.get("confirmed_by_person") or row.get("confirmed"))
        how = _text(row.get("confirmed_in")).casefold()
        if entry["confirmed"] and how:
            entry["confirmed_in"] = how  # "list": the person read it in the one list and said it is right
        elif not entry["confirmed"] and _text(row.get("declined_by_person")):
            entry["confirmed_in"] = "not-sure"  # asked once, not sure: never printed, never asked again
        entries.append(entry)
    return {"entries": entries}, notes


_UNITS = re.compile(r"%|\bProzent\b|€|\$|£|\b(?:Euro|EUR|USD|CHF|GBP|Mio|Mrd|Tsd)\b\.?", re.I)


def _bare(value: str) -> str:
    """The number without its unit: '200.000 €' and '20 %' become '200.000' and '20'."""
    return _UNITS.sub("", value).strip()


def _unit(value: str) -> str:
    found = _UNITS.search(value)
    return found.group(0) if found else ""


def kept_entries(out: Path, rows: list[Mapping[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """Entries of an existing output file that the stage 2 ledger does not hold (stage 5b details, hand edits)."""
    import yaml
    from jobfilter.detail import parse_detail_id
    if not out.is_file():
        return [], []
    try:
        existing = yaml.safe_load(out.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError:
        return [], [f"{out.name} could not be read; it is written new from the stage 2 ledger"]
    entries = existing.get("entries") if isinstance(existing, Mapping) else existing
    from_ledger = {fold(_text(row.get("evidence_id") or row.get("id"))) for row in rows}
    dropped = {fold(_text(row.get("evidence_id") or row.get("id"))) for row in rows
               if _text(row.get("audit_status")).upper() in DROPPED}
    kept, notes = [], []
    for entry in entries or []:
        if not isinstance(entry, Mapping) or fold(_text(entry.get("id"))) in from_ledger:
            continue
        parsed = parse_detail_id(_text(entry.get("id")))
        if parsed and fold(parsed[0]) in dropped:
            notes.append(f"{entry.get('id')}: left out, its experience {parsed[0]} was left out by the audit")
            continue
        kept.append(dict(entry))
    if kept:
        notes.append(f"kept {len(kept)} entries that are not in the stage 2 ledger (stage 5b details or hand edits)")
    return kept, notes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("ledger_json", type=Path)
    parser.add_argument("--cv-data", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--answers", type=Path)
    parser.add_argument("--tier2", default="", help="comma-separated tier2_skills when no answer bank exists yet")
    args = parser.parse_args(argv)
    import yaml
    rows = json.loads(args.ledger_json.read_text(encoding="utf-8"))
    answers = (yaml.safe_load(args.answers.read_text(encoding="utf-8")) or {}) if args.answers else {}
    tier2 = [*(answers.get("tier2_skills") or ()), *(item.strip() for item in args.tier2.split(",") if item.strip())]
    try:
        cv_data = load_cv_data(args.cv_data, tier2_skills=tier2)
    except CvDataError as error:
        print(f"lebenslauf_daten.yaml is not valid, so stations cannot be matched: {error}")
        return 1
    ledger, notes = convert(rows if isinstance(rows, list) else [], cv_data)
    kept, more = kept_entries(args.out, rows if isinstance(rows, list) else [])
    ledger["entries"] += kept
    notes += more
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(HEADER + yaml.safe_dump(ledger, allow_unicode=True, sort_keys=False, width=110), encoding="utf-8", newline="\n")
    for note in notes:
        print(f"Note: {note}")
    try:
        counts = ledger_counts(validate_ledger(ledger, cv_data=cv_data, tier2_skills=tier2))
    except LedgerError as error:
        print(f"Wrote {args.out}, but it is not valid yet:")
        for problem in str(error).split("; "):
            print(f"  - {problem}")
        return 1
    print(f"Wrote {args.out}: {counts['entries']} entries, {counts['confirmed']} confirmed "
          f"({counts['confirmed_in_list']} of them in the list), {counts['to_confirm']} to confirm")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
