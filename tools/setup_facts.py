"""One fact store for the whole setup (Fast Setup, 2026-12-04): workspace/facts.yaml.

A fact given once, by the person's answer, a document (the old CV) or a profile, is stored here with its source and
never asked again. The guide asks only what `ask` lists; stage 11 writes the profile, the answer bank, config.yaml and
the intake from the store (`write`), so it asks nothing a document or an earlier stage answered.

keys      the facts a document may state, with their keys (record each with `add --source`)
ask       the questions of a step that are still open, in boxes of four (--json for the guide chat); steps: start
          (the first box), about (what no document stated), more (what no document and no default can answer)
add       store facts: --answer (the person said it), --source "<document and page>" (read from a document or
          profile: confirmed later in the list), --list (the person accepted it in a list), --lookup (looked up from a
          confirmed fact: the coordinates of the home town); --en KEY=TEXT adds an English wording for forms
list      the facts read from documents or profiles that the person has not confirmed yet
confirm   the person said the list is right: every listed fact is confirmed (--except KEY for one they corrected)
settings  the settings list: each open setting with its proposal; --accept stores them all (--change KEY=VALUE for
          the ones the person changed)
write     fill --intake, --profile, --answers and --config from the confirmed facts (other content stays)
check     OK when every required fact is stored and confirmed
reuse     start from the files of an earlier setup (--from FOLDER, "." for this folder): copy the person's files this
          folder lacks (never overwriting one), take every fact that setup settled into the store (how: earlier) and
          print what is still to ask (Fast Setup, step 5)

Usage:
  python3 tools/setup_facts.py ask workspace/facts.yaml --step start --json
  python3 tools/setup_facts.py add workspace/facts.yaml --answer --fact <key>=<value>
  python3 tools/setup_facts.py add workspace/facts.yaml --source "<document and page>" --fact <key>=<value>
  python3 tools/setup_facts.py list workspace/facts.yaml
  python3 tools/setup_facts.py confirm workspace/facts.yaml
  python3 tools/setup_facts.py settings workspace/facts.yaml --accept
  python3 tools/setup_facts.py write workspace/facts.yaml --intake workspace/intake.yaml
  python3 tools/setup_facts.py check workspace/facts.yaml
  python3 tools/setup_facts.py reuse workspace/facts.yaml --from "<earlier folder>"
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from jobfilter import confirmlist as cl  # noqa: E402
from jobfilter import setupfacts as sf  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
except (AttributeError, ValueError):
    pass


def _pairs(values: list[str] | None, flag: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for item in values or []:
        key, sep, given = item.partition("=")
        if not sep or not key.strip():
            raise sf.SetupFactsError(f"{flag} needs KEY=VALUE, not {item!r}")
        found[key.strip()] = given.strip()
    return found


def _print_question(item: dict) -> None:
    print(f"  - {item['question']}" + (f" ({' / '.join(item['options'])})" if item["options"] else "")
          + f"  Beispiel: \"{item['example']}\"  -> {', '.join(item['keys'])}")


def cmd_keys(args) -> int:
    print("Facts a document may state (record each with: add --source \"<document and page>\" --fact KEY=VALUE):")
    for key in sf.KEYS:
        if key.document:
            print(f"  {key.name}: {key.label}")
    print("Also from the documents, as proposals the person confirms in the list: applicant_status (enrolled, graduating, exams_done, "
          "graduated or professional), seniority (Berufseinstieg, Professional or Senior), graduation_date (MM/JJJJ).")
    return 0


def cmd_ask(args) -> int:
    store = sf.load(args.store)
    questions = sf.open_questions(store, args.step)
    if args.json:
        print(json.dumps({"step": args.step, "questions": questions, "boxes": sf.boxes(questions)}, ensure_ascii=False, indent=1))
        return 0
    if not questions:
        print(f"Nothing to ask in step {args.step}: every fact of it is stored.")
        return 0
    for number, box in enumerate(sf.boxes(questions), start=1):
        print(f"Box {number}:")
        for item in box:
            _print_question(item)
    return 0


def cmd_add(args) -> int:
    store = sf.load(args.store)
    how = "answer" if args.answer else "list" if args.list else "lookup" if args.lookup else "document"
    if how == "document" and not args.source:
        print("Problem: a fact from a document needs --source \"<document and page>\"; the person's answer needs --answer")
        return 1
    facts = _pairs(args.fact, "--fact")
    notes = sf.add(store, facts, how=how, source=args.source or "", english=_pairs(args.en, "--en"))
    sf.save(args.store, store)
    shown = {"answer": "the person's answer", "list": "accepted in a list", "lookup": "looked up"}.get(
        how, f"from {args.source}, to confirm in the list")
    print(f"Stored {len(facts)} fact(s) ({shown}): " + ", ".join(f"{key}={given}" for key, given in facts.items()))
    for note in notes:
        print(f"Note: {note}")
    return 0


def cmd_list(args) -> int:
    store = sf.load(args.store)
    items = sf.to_confirm(store)
    if args.json:
        print(json.dumps({"facts": items, "question": sf.LIST_QUESTION}, ensure_ascii=False, indent=1))
        return 0
    if not items:
        print("Nothing to confirm: every stored fact is confirmed.")
        return 0
    print("About you, from your documents (read once; the person corrects what is wrong):")
    for item in items:
        print(f"  {item['label']}: {item['value']}  ({item['source']})")
    return 0


def cmd_confirm(args) -> int:
    store = sf.load(args.store)
    count = sf.confirm(store, except_keys=args.except_key or [])
    sf.save(args.store, store)
    print(f"Confirmed in the list: {count} fact(s)" + (f"; still open: {', '.join(args.except_key)}" if args.except_key else ""))
    return 0


def cmd_settings(args) -> int:
    store = sf.load(args.store)
    if args.accept:
        notes = sf.accept_settings(store, _pairs(args.change, "--change"))
        sf.save(args.store, store)
        print("Settings stored" + (f"; changed: {', '.join(_pairs(args.change, '--change'))}" if args.change else ""))
        for note in notes:
            print(f"Note: {note}")
        return 0
    items = sf.settings_list(store)
    if args.json:
        print(json.dumps({"settings": items, "question": sf.SETTINGS_QUESTION}, ensure_ascii=False, indent=1))
        return 0
    if not items:
        print("No open setting: every one is stored.")
        return 0
    print("Settings (one yes or change for the whole list):")
    for item in items:
        print(f"  {item['label']}: {item['value']}")
    return 0


def cmd_write(args) -> int:
    store = sf.load(args.store)
    written = sf.write_files(store, root=Path.cwd(), intake=args.intake, profile=args.profile, answers=args.answers,
                             config=args.config)
    sf.save(args.store, store)
    print("Wrote " + ", ".join(f"{name} ({count} fact(s))" for name, count in written.items()))
    open_facts = [item["key"] for item in sf.to_confirm(store)]
    if open_facts:
        print("Left out until the person confirms them: " + ", ".join(open_facts))
    if args.profile:
        target = Path(args.profile) if Path(args.profile).is_absolute() else Path.cwd() / args.profile
        profile = yaml.safe_load(target.read_text(encoding="utf-8")) if target.is_file() else {}
        loose = sf.unsourced(store, profile if isinstance(profile, dict) else {})
        if loose:
            print("Problems: profile values without a source (leave them empty, ask the person later):")
            for line in loose:
                print(f"  - {line}")
            return 1
    return 0


def cmd_check(args) -> int:
    store = sf.load(args.store)
    problems = sf.check(store)
    if problems:
        print("Problems:")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print(f"OK: {len(store['facts'])} facts stored and confirmed; nothing is asked twice")
    points = sf.open_points(store)
    if points:
        # Setup for anyone (2026-12-11): never a reason to stop; the person hears it once.
        print("Open points (never a reason to stop): " + ", ".join(f"{item['label']} ({item['state']})" for item in points)
              + ". Forms leave these fields to the person; when they know them, store them with setup_facts.py add --answer.")
    return 0


def _stations_from_earlier(root: Path, earlier: Path) -> int:
    """The jobs, schools and degrees of CV data that an earlier setup approved (its family CVs exist) count as
    confirmed there: the list of stage 2 does not show them again (confirmations.yaml, stations)."""
    confirmations = root / "workspace" / "evidence" / "confirmations.yaml"
    cv_path = root / "Job App Docs" / "lebenslauf_daten.yaml"
    if not cv_path.is_file() or not list((earlier / "Job App Docs").glob("Lebenslauf_*.docx")):
        return 0
    data = (yaml.safe_load(confirmations.read_text(encoding="utf-8")) or {}) if confirmations.is_file() else {}
    if not isinstance(data, dict) or data.get("stations"):
        return 0
    recorded: dict = {}
    count = cl.record_stations(recorded, yaml.safe_load(cv_path.read_text(encoding="utf-8")) or {}, how="earlier",
                               day=date.today().isoformat())
    data["stations"] = recorded
    confirmations.parent.mkdir(parents=True, exist_ok=True)
    confirmations.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8", newline="\n")
    return count


def cmd_reuse(args) -> int:
    earlier = Path(args.source)
    if not earlier.is_dir():
        print(f"Problem: {earlier} is not a folder (the folder of the earlier setup, or . for this one)")
        return 1
    root = Path(args.store).resolve().parents[1]
    copied = sf.copy_earlier(earlier, root)
    store = sf.load(args.store)
    found = sf.import_earlier(store, earlier)
    sf.save(args.store, store)
    stations = _stations_from_earlier(root, earlier)
    if earlier.resolve() == root:
        print("The earlier setup is this folder: nothing to copy.")
    else:
        print(f"Copied {len(copied)} file(s) of the earlier setup that this folder lacked; none overwritten.")
    print(f"Took {len(found['earlier'])} fact(s) the earlier setup settled into the store; they are never asked again."
          + (f" {len(found['document'])} read from a document go into the list of stage 2." if found["document"] else ""))
    if stations:
        print(f"{stations} job(s), school(s) and degree(s) of the CVs approved there count as confirmed.")
    still = [item["question"] for step in sf.STEPS for item in sf.open_questions(store, step)]
    settings = sf.settings_list(store)
    if settings:
        still.append("the settings list in sitting 2: " + ", ".join(item["label"] for item in settings))
    print("Still to ask: " + ("; ".join(still) if still else "nothing"))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("keys")
    for name in ("ask", "add", "list", "confirm", "settings", "write", "check", "reuse"):
        command = sub.add_parser(name)
        command.add_argument("store", help="workspace/facts.yaml")
        if name in ("ask", "list", "settings"):
            command.add_argument("--json", action="store_true")
        if name == "ask":
            command.add_argument("--step", required=True, choices=sf.STEPS)
        if name == "add":
            kind = command.add_mutually_exclusive_group()
            kind.add_argument("--answer", action="store_true", help="the person said it")
            kind.add_argument("--list", action="store_true", help="the person accepted it in a list")
            kind.add_argument("--lookup", action="store_true", help="looked up from a confirmed fact (home_coordinates)")
            command.add_argument("--source", help="the document and page it comes from")
            command.add_argument("--fact", action="append", required=True, help="KEY=VALUE")
            command.add_argument("--en", action="append", help="KEY=English wording for forms")
        if name == "confirm":
            command.add_argument("--except", dest="except_key", action="append", help="a key the person corrected")
        if name == "settings":
            command.add_argument("--accept", action="store_true")
            command.add_argument("--change", action="append", help="KEY=VALUE the person changed")
        if name == "write":
            for option in ("--intake", "--profile", "--answers", "--config"):
                command.add_argument(option)
        if name == "reuse":
            command.add_argument("--from", dest="source", required=True, help="the folder of the earlier setup (. for this one)")
    args = parser.parse_args(argv)
    commands = {"keys": cmd_keys, "ask": cmd_ask, "add": cmd_add, "list": cmd_list, "confirm": cmd_confirm,
                "settings": cmd_settings, "write": cmd_write, "check": cmd_check, "reuse": cmd_reuse}
    try:
        return commands[args.command](args)
    except sf.SetupFactsError as error:
        print(f"Problem: {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
