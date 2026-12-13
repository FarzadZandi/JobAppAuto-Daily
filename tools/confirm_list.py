"""The one confirmation list of guide stage 2 (Fast Setup, 2026-12-04): confirm by exception.

show    the list the person reads once, in plain parts: about you (workspace/facts.yaml), jobs, schools and dates
        (the CV data), what you did (the facts a document backs), basic knowledge, tools and skills with a default
        level each; then the box of at most four questions about it, and the questions to ask one by one: every number
        (where it comes from), every conflict between sources, every fact without any source, the profile questions
        that are not about a skill, and what the fact store still needs (facts no document stated). The documents
        themselves are confirmed in stage 1, before any of them is read for facts. --json for the guide chat.
accept  the person read the list and said it is right; their corrections: --wrong ID (a fact that is not right),
        --change "ITEM=applied|basic|no" (a tool or skill at another level), --fix "KEY=VALUE" (a detail about them).
        Every fact of the list is confirmed and marked confirmed_in: list; every tool shown with a proposed level gets
        it (or the change); the facts about the person are confirmed. A tool without a level in the documents is not
        set by this Ja: it is asked one by one (Setup for anyone, 2026-12-11).
level   the person's answer for one tool or skill without a level: --item NAME --answer applied|basic|no
number  the person's answer for one number: --id ID --value VALUE --answer verifiable|from-cv|estimate|cannot-confirm|wrong|unsure
fact    the person's answer for one fact without a source, or a conflict Claude settled: --id ID --answer yes|no|unsure
check   OK when nothing of the list or of the questions one by one is open

Usage:
  python3 tools/confirm_list.py show workspace/evidence/ledger.json --facts workspace/facts.yaml --cv-data "Job App Docs/lebenslauf_daten.yaml" --profiles workspace/sources/profiles --json
  python3 tools/confirm_list.py accept workspace/evidence/ledger.json --facts workspace/facts.yaml --cv-data "Job App Docs/lebenslauf_daten.yaml" --profiles workspace/sources/profiles
  python3 tools/confirm_list.py level workspace/evidence/ledger.json --item "<item>" --answer <applied, basic or no> --cv-data "Job App Docs/lebenslauf_daten.yaml" --profiles workspace/sources/profiles
  python3 tools/confirm_list.py number workspace/evidence/ledger.json --id <id> --value <value> --answer <answer>
  python3 tools/confirm_list.py fact workspace/evidence/ledger.json --id <id> --answer <yes, no or unsure>
  python3 tools/confirm_list.py check workspace/evidence/ledger.json --facts workspace/facts.yaml --cv-data "Job App Docs/lebenslauf_daten.yaml"
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402

from jobfilter import confirmlist as cl  # noqa: E402
from jobfilter import setupfacts as sf  # noqa: E402
from jobfilter.germantext import fold  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
except (AttributeError, ValueError):
    pass

class Files:
    """The ledger, the confirmations, the CV data, the fact store and the profile questions."""

    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.ledger = Path(args.ledger)
        self.rows = json.loads(self.ledger.read_text(encoding="utf-8")) if self.ledger.is_file() else []
        self.confirmations = self.ledger.with_name("confirmations.yaml")
        stored = (yaml.safe_load(self.confirmations.read_text(encoding="utf-8")) or {}) if self.confirmations.is_file() else {}
        self.stored: dict = dict(stored) if isinstance(stored, dict) else {}
        self.answered: dict = dict(self.stored.get("items") or {})
        self.stations: dict = dict(self.stored.get("stations") or {})
        self.cv_path = Path(args.cv_data) if getattr(args, "cv_data", None) else None
        self.cv = (yaml.safe_load(self.cv_path.read_text(encoding="utf-8")) or {}) if self.cv_path and self.cv_path.is_file() else None
        self.facts_path = Path(args.facts) if getattr(args, "facts", None) else None
        self.store = sf.load(self.facts_path) if self.facts_path else sf.empty()
        self.profiles = Path(args.profiles) / "questions.yaml" if getattr(args, "profiles", None) else None
        self.questions = ((yaml.safe_load(self.profiles.read_text(encoding="utf-8")) or {}).get("questions") or []) if self.profiles and self.profiles.is_file() else []

    def items(self) -> dict:
        return cl.tool_items(self.rows, self.cv, self.questions)

    def save(self) -> None:
        self.ledger.write_text(json.dumps(self.rows, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
        data = {**self.stored, "items": self.answered, **({"stations": self.stations} if self.stations else {})}
        self.confirmations.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8", newline="\n")
        if self.cv is not None and self.cv_path:
            self.cv_path.write_text(yaml.safe_dump(self.cv, allow_unicode=True, sort_keys=False, width=1000), encoding="utf-8", newline="\n")
        if self.facts_path:
            sf.save(self.facts_path, self.store)
        if self.profiles and self.questions:
            self.profiles.write_text(yaml.safe_dump({"questions": self.questions}, allow_unicode=True, sort_keys=False, width=1000), encoding="utf-8", newline="\n")


def build(files: Files) -> dict:
    """The list, its box of questions, and the questions to ask one by one."""
    parts = cl.split(files.rows)
    done = {fold(name) for name in files.answered}
    items = {name: item for name, item in files.items().items() if fold(name) not in done}
    about = sf.to_confirm(files.store)
    stations = cl.stations_open(files.cv, files.stations)
    listed = {
        "about_you": about,
        "stations": stations,
        "facts": [{"id": cl.row_id(row), "text": cl.statement(row), "source": "; ".join(cl.sources(row))}
                  for row in parts["list"] if str(row.get("tier")).upper() != "T2"],
        "basic": [{"id": cl.row_id(row), "text": cl.statement(row), "source": "; ".join(cl.sources(row))}
                  for row in parts["list"] if str(row.get("tier")).upper() == "T2"],
        # Setup for anyone (2026-12-11): each tool on its own line with its proposed level and the line it comes from;
        # a tool without a level the documents give is not in the list's Ja: it is asked one by one.
        "tools": [{"item": name, "default": item["default"], "level": cl.LEVEL_WORDS[item["default"]], "why": item["why"],
                   "source": item.get("source") or ""}
                  for name, item in items.items() if item["default"]],
        "unclear": [{"id": cl.row_id(row), "text": cl.statement(row)} for row in parts["unclear"]],
    }
    box = []
    if about or stations:
        box.append({"id": "details", **cl.LIST_QUESTIONS["details"], "items": len(about) + len(stations)})
    if listed["facts"] or listed["basic"]:
        box.append({"id": "facts", **cl.LIST_QUESTIONS["facts"], "items": len(listed["facts"]) + len(listed["basic"])})
    if listed["tools"]:
        box.append({"id": "tools", **cl.LIST_QUESTIONS["tools"], "items": len(listed["tools"])})
    single = []
    for row in parts["numbers"]:
        for number in cl.numbers_of(row):
            if not number["answered"]:
                single.append({"kind": "number", "id": cl.row_id(row), "value": number["value"], "fact": cl.statement(row),
                               "question": f"Where does '{(number['value'] + ' ' + number['unit']).strip()}' come from?",
                               **cl.NUMBER_QUESTION, "now": number["provenance"]})
    for name, item in items.items():
        if not item["default"]:
            single.append(cl.tool_question(name, item))
    for row in parts["conflicts"]:
        single.append({"kind": "conflict", "id": cl.row_id(row), "question": str(row.get("conflict")), "options": [], "example": ""})
    for row in parts["no_source"]:
        single.append({"kind": "fact", "id": cl.row_id(row), "question": f"Is this right: {cl.statement(row)}?", **cl.FACT_QUESTION})
    for question in files.questions:
        if question.get("kind") != "skill" and not question.get("answered"):
            single.append({"kind": "profile", "id": question["id"], "question": question["question"],
                           "options": question.get("options") or [], "example": question.get("example") or ""})
    for question in sf.open_questions(files.store, "about"):
        single.append({"kind": "fact_store", **question})
    return {"list": listed, "box": box, "one_by_one": single,
            "counts": {key: len(value) for key, value in parts.items()}}


def _print(result: dict) -> None:
    listed = result["list"]
    if listed["about_you"]:
        print("About you:")
        for item in listed["about_you"]:
            print(f"  {item['label']}: {item['value']}  ({item['source']})")
    if listed["stations"]:
        print("Jobs, schools and degrees:")
        for item in listed["stations"]:
            print(f"  {item['when']}  {item['what']}")
    if listed["facts"]:
        print("What you did:")
        for item in listed["facts"]:
            print(f"  {item['id']}: {item['text']}  ({item['source']})")
    if listed["basic"]:
        print("Basic knowledge (never told as experience):")
        for item in listed["basic"]:
            print(f"  {item['id']}: {item['text']}  ({item['source']})")
    if listed["tools"]:
        print("Tools and skills, each with its proposed level and the line it comes from (Angewandt / Grundkenntnisse / Nein):")
        for item in listed["tools"]:
            print(f"  {item['item']}: {item['level']}  ({item['why']}; from: {item['source']})")
    if listed["unclear"]:
        print("Left unclear (never used until you confirm them later): " + "; ".join(item["text"] for item in listed["unclear"]))
    print("Box (one answer each):")
    for item in result["box"]:
        print(f"  - {item['question']} ({' / '.join(item['options'])}; Beispiel: \"{item['example']}\")")
    if result["one_by_one"]:
        print(f"Then one by one ({len(result['one_by_one'])}):")
        for item in result["one_by_one"]:
            print(f"  - [{item['kind']}] {item['question']}")


def cmd_show(args) -> int:
    result = build(Files(args))
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=1))
    else:
        _print(result)
    return 0


def _pairs(values, flag) -> dict[str, str]:
    found = {}
    for item in values or []:
        key, sep, given = item.partition("=")
        if not sep:
            raise cl.ConfirmError(f"{flag} needs KEY=VALUE, not {item!r}")
        found[key.strip()] = given.strip()
    return found


def cmd_accept(args) -> int:
    files = Files(args)
    today = date.today().isoformat()
    confirmed, notes = cl.accept_facts(files.rows, wrong=args.wrong or [], day=today)
    changes = {fold(name): level for name, level in _pairs(args.change, "--change").items()}
    bad = sorted({level for level in changes.values() if level not in cl.LEVELS})
    if bad:
        raise cl.ConfirmError(f"--change takes applied, basic or no, not {', '.join(bad)}")
    done = {fold(name) for name in files.answered}
    items = {name: item for name, item in files.items().items() if fold(name) not in done}
    unknown = sorted(set(changes) - {fold(name) for name in items})
    if unknown:
        raise cl.ConfirmError(f"not a tool or skill of the list: {', '.join(unknown)}")
    open_lines = []
    asked = []
    for name, item in items.items():
        if not item["default"] and fold(name) not in changes:
            asked.append(name)  # no level from the documents: never set by the list's Ja, asked one by one
            continue
        level = changes.get(fold(name), item["default"])
        how = "list" if fold(name) not in changes else "changed in the list"
        _set_level(files, name, item, level, how=how, day=today, notes=notes, open_lines=open_lines)
    fixes = _pairs(args.fix, "--fix")
    if fixes:
        notes += sf.add(files.store, fixes, how="answer", day=today)
    facts = sf.confirm(files.store, day=today)
    cl.record_stations(files.stations, files.cv, how="list", day=today)
    files.save()
    print(f"Confirmed in the list: {confirmed} fact(s), {len(items) - len(asked)} tool(s) and skill(s), {facts} detail(s) about the person"
          + (f"; corrected: {len(args.wrong or []) + len(changes) + len(fixes)}" if args.wrong or changes or fixes else ""))
    if asked:
        print("Ask one by one (no level in the documents): " + ", ".join(asked))
    for note in notes:
        print(f"Note: {note}")
    for name in open_lines:
        print(f"Ask one by one: \"Where did you use {name}?\" (a job, an internship or a project); write the answer as a fact of that "
              "station (tools/profiles.py answer for a profile skill) or set it to basic")
    return 0


def _set_level(files: Files, name: str, item: dict, level: str, *, how: str, day: str, notes: list[str],
               open_lines: list[str]) -> None:
    """One tool's level, as the person gave or accepted it: the ledger, the CV data and the profile question follow."""
    if item["profile"]:
        question = next(entry for entry in files.questions if entry["id"] == item["profile"])
        question["answered"] = level
    source = "Lebenslauf (Kenntnisse)" if item["in_cv"] else ("Profil" if item["profile"] else "")
    changed = cl.apply_level(files.rows, files.cv, name, level, source=source, day=day)
    if level == "applied" and not item["facts"] and not item["in_cv"] and not item.get("levels"):
        open_lines.append(name)
    files.answered[name] = {"answer": level, "date": day, "how": how}
    if changed:
        notes.append(f"{name}: {cl.LEVEL_WORDS[level]}; changed {', '.join(changed)}")


def cmd_level(args) -> int:
    """The person's answer for one tool or skill the list asked one by one (no level in the documents)."""
    files = Files(args)
    if args.answer not in cl.LEVELS:
        raise cl.ConfirmError("--answer takes applied, basic or no")
    items = files.items()
    name = next((key for key in items if fold(key) == fold(args.item)), None)
    if name is None:
        raise cl.ConfirmError(f"not a tool or skill of the list: {args.item}")
    today = date.today().isoformat()
    notes: list[str] = []
    open_lines: list[str] = []
    _set_level(files, name, items[name], args.answer, how="question", day=today, notes=notes, open_lines=open_lines)
    files.save()
    print(f"{name}: {cl.LEVEL_WORDS[args.answer]} (the person's answer)")
    for note in notes:
        print(f"Note: {note}")
    for item in open_lines:
        print(f"Ask one by one: \"Where did you use {item}?\" (a job, an internship or a project); write the answer as a fact of that "
              "station or set it to basic")
    return 0


def cmd_number(args) -> int:
    files = Files(args)
    print(cl.answer_number(files.rows, args.id, args.value, args.answer))
    files.save()
    return 0


def cmd_fact(args) -> int:
    files = Files(args)
    print(cl.answer_fact(files.rows, args.id, args.answer))
    files.save()
    return 0


def cmd_check(args) -> int:
    files = Files(args)
    problems = cl.check(files.rows, files.items(), files.answered)
    problems += [f"about you: {problem}" for problem in sf.check(files.store) if "not confirmed" in problem]
    if problems:
        print("Problems:")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    parts = cl.split(files.rows)
    in_list = sum(1 for row in parts["done"] if row.get("confirmed_in") == "list")
    print(f"OK: {len(parts['done'])} facts settled ({in_list} confirmed in the list, the others one by one or not sure), "
          f"{len(files.answered)} tools and skills with a level, {len(parts['unclear'])} unclear (never printed)")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("show", "accept", "level", "number", "fact", "check"):
        command = sub.add_parser(name)
        command.add_argument("ledger", help="workspace/evidence/ledger.json")
        if name in ("show", "accept", "level", "check"):
            command.add_argument("--facts", help="workspace/facts.yaml")
            command.add_argument("--cv-data", help='"Job App Docs/lebenslauf_daten.yaml"')
            command.add_argument("--profiles", help="workspace/sources/profiles (the profile questions)")
        if name == "level":
            command.add_argument("--item", required=True)
            command.add_argument("--answer", required=True)
        if name == "show":
            command.add_argument("--json", action="store_true")
        if name == "accept":
            command.add_argument("--wrong", action="append", help="a fact of the list that is not right")
            command.add_argument("--change", action="append", help="ITEM=applied|basic|no")
            command.add_argument("--fix", action="append", help="KEY=VALUE: a detail about the person, corrected")
        if name in ("number", "fact"):
            command.add_argument("--id", required=True)
            command.add_argument("--answer", required=True)
        if name == "number":
            command.add_argument("--value", required=True)
    args = parser.parse_args(argv)
    commands = {"show": cmd_show, "accept": cmd_accept, "level": cmd_level, "number": cmd_number, "fact": cmd_fact,
                "check": cmd_check}
    try:
        return commands[args.command](args)
    except (cl.ConfirmError, sf.SetupFactsError) as error:
        print(f"Problem: {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
