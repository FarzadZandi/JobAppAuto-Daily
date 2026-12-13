"""Detail agent for guide stage 5b: the next question for the person, and their confirmed answers into the ledger.

The guide chat runs this tool and asks the questions itself, so the app spends no tokens. Rules and data only, no
model, no network (jobfilter/detail.py). Every answer the person confirms becomes a new entry of
Job App Docs/nachweise.yaml in its schema: a detail of an experience gets the experience's id, a hyphen and the
facet ("N04-result"); a new experience gets the next id of the ledger ("N17"). The file's comments stay.

  next     the one question to ask now (--json for the guide chat); "done" when nothing is left
  status   every experience: what covers each facet, what is missing, relevance to the ads, ready for a story
  add      write one confirmed answer: --seed ID --facet FACET --statement "..." [--tool NAME] [--number V|UNIT|PROV]
           [--answer-to long] [--unconfirmed]; a new experience: --new --station ID --statement "..." [--tier T2]
           [--gap KEY --gap-answer yes|similar|learned]. Nothing is written when a check fails.
  confirm  --id ID --yes (sets today's date as confirmed) or --no (stays unconfirmed, never printed, not deepened)
  skip     --seed ID --facet FACET [--reason "..."]: the person has nothing to add; --gap KEY: the person has not
           done it (never asked again, never added)

Common options: --ledger "Job App Docs/nachweise.yaml" --cv-data "Job App Docs/lebenslauf_daten.yaml"
[--answers "Job App Docs/antworten.yaml"] [--tier2 "SAP, Power BI"] [--profile "Job App Docs/bewerberprofil.yaml"]
[--vacancies workspace/market/vacancies] [--state workspace/evidence/detail_state.json]
Exit code 0 on success, 1 when something could not be done (the reason is printed).
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import yaml  # noqa: E402

from jobfilter import detail  # noqa: E402
from jobfilter.cvdata import CvDataError, load_cv_data, stations  # noqa: E402
from jobfilter.germantext import fold  # noqa: E402
from jobfilter.ledger import LedgerError, validate_ledger  # noqa: E402


def _yaml(path: Path | None) -> dict:
    if not path or not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) else {}


class Setup:
    """Everything one command needs: the files, the tier2 list and the checked ledger."""

    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.ledger_path = Path(args.ledger)
        self.raw = _yaml(self.ledger_path)
        answers = _yaml(Path(args.answers)) if args.answers else {}
        self.profile = _yaml(Path(args.profile)) if args.profile else {}
        listed = [str(item) for item in answers.get("tier2_skills") or [] if str(item).strip()]
        listed += [item.strip() for item in (args.tier2 or "").split(",") if item.strip()]
        # Before stage 11 there is no answer bank: the ledger's own T2 tools are basic knowledge by definition.
        for entry in self.raw.get("entries") or []:
            if isinstance(entry, dict) and str(entry.get("tier") or "").upper() == "T2":
                listed += [str(tool) for tool in entry.get("tools") or [] if str(tool).strip()]
        self.tier2 = list(dict.fromkeys(listed))
        self.bank = {"tier2_skills": self.tier2, **{key: answers[key] for key in ("allow_list", "forbidden_phrases",
                                                                                   "tools", "facts") if key in answers}}
        self.cv = load_cv_data(args.cv_data, tier2_skills=self.tier2, profile=self.profile or None)
        self.ledger = validate_ledger(self.raw, cv_data=self.cv, tier2_skills=self.tier2)
        self.state_path = Path(args.state) if args.state else None
        self.state = detail.load_state(self.state_path)
        self.tools = [*self.tier2, *(str(skill) for skill in self.cv.get("skills") or [])]

    def matrices(self) -> list:
        if not self.args.vacancies:
            return []
        from jobfilter import requirements
        from vacancy_io import load
        found = []
        for item in load(Path(self.args.vacancies), "main"):
            sections = item["sections"]
            text = sections.get("Anzeige") or "\n".join(f"{name}\n{body}" for name, body in sections.items()
                                                        if name != "Normalisiert")
            found.append(requirements.build(text, item["title"], str(item["meta"].get("company") or ""),
                                            tools=self.tools))
        return found

    def ids(self) -> list[str]:
        return [str(entry.get("id")) for entry in self.raw.get("entries") or [] if isinstance(entry, dict)]

    def save(self) -> None:
        detail.save_state(self.state_path, self.state)


def _print_question(question: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(question, ensure_ascii=False, indent=1))
        return
    if question["kind"] == "done":
        ready = ", ".join(question.get("ready") or []) or "none"
        print(f"Done: nothing left to ask. Experiences ready for a STAR story: {ready}")
        return
    print(f"Ask ({question['kind']}{', ' + question['facet'] if question.get('facet') else ''}): {question['question']}")
    print("Options: " + " / ".join(question.get("options") or []))
    if question.get("seed"):
        print(f"Experience {question['seed']} at {question.get('where') or 'no station'}; still missing: "
              + (", ".join(question.get("missing") or []) or "nothing"))
    if question.get("gap"):
        print(f"Gap {question['gap']['key']}: " + "; ".join(f"{key} -> {value}" for key, value in question["answers"].items()))
    if question.get("write_as"):
        print(question["write_as"])
        print(question["numbers"])


def cmd_next(setup: Setup) -> int:
    question = detail.next_question(setup.ledger, setup.cv, matrices=setup.matrices(), state=setup.state,
                                    tier2=setup.tier2, tools=setup.tools)
    _print_question(question, setup.args.json)
    return 0


def cmd_status(setup: Setup) -> int:
    found = detail.experiences(setup.ledger, setup.cv, setup.state)
    matrices = setup.matrices()
    merged = detail.rank(found, matrices, tools=setup.tools) if matrices else []
    rows = sorted(found, key=lambda item: (-item.relevance, item.id))
    if setup.args.json:
        gap_rows = detail.gaps(setup.ledger, setup.cv, merged, tier2=setup.tier2, tools=setup.tools) if merged else []
        print(json.dumps({"experiences": [item.as_dict() for item in rows], "gaps": gap_rows}, ensure_ascii=False,
                         indent=1))
        return 0
    for item in rows:
        state = "ready for a story" if item.story_ready() else ("not confirmed" if not item.confirmed else "")
        print(f"{item.id} ({item.tier}) at {item.where or 'no station'}, relevance {item.relevance}: "
              f"missing {', '.join(item.missing) or 'nothing'}; asked {', '.join(item.asked) or 'nothing'}"
              + (f"; {state}" if state else ""))
    if merged:
        for gap in detail.gaps(setup.ledger, setup.cv, merged, tier2=setup.tier2, tools=setup.tools):
            answer = setup.state.get("gaps", {}).get(gap["key"], "")
            print(f"Gap: {gap['term']} ({gap['kind']}, {gap['ads']} ads)" + (f": {answer}" if answer else ""))
    return 0


def cmd_add(setup: Setup) -> int:
    args = setup.args
    today = args.date or date.today().isoformat()
    if args.new:
        known = stations(setup.cv)
        station = (args.station or "").casefold()
        if station and station not in known:
            print(f"Not written: {station} is not a station id of {args.cv_data}")
            return 1
        tier = (args.tier or "T1").upper()
        if tier not in {"T1", "T2"}:
            print("Not written: a new entry is T1 (done by the person) or T2 (only learned)")
            return 1
        if tier == "T2":
            for tool in args.tool or []:
                if fold(tool) not in {fold(name) for name in setup.tier2}:
                    setup.tier2.append(tool)
                    print(f"Note: {tool} is basic knowledge now; stage 11 puts it into tier2_skills of the answer bank")
        entry_id, seed, facet = detail.new_seed_id(setup.ids()), "", ""
    else:
        seeds = {item.id: item for item in detail.experiences(setup.ledger, setup.cv, setup.state)}
        if args.seed not in seeds:
            print(f"Not written: {args.seed} is not an experience of the ledger (T1 or U, not a certificate or "
                  "basic knowledge)")
            return 1
        if args.facet not in detail.FACETS:
            print(f"Not written: --facet must be one of {', '.join(detail.FACETS)}")
            return 1
        seed, facet = args.seed, args.facet
        station, tier = seeds[seed].station, "T1"
        entry_id = detail.detail_id(seed, facet, setup.ids())
    entry = detail.build_entry(entry_id=entry_id, station=station, statement=args.statement, tools=args.tool or [],
                               tier=tier, numbers_given=args.number or [], confirmed=not args.unconfirmed, day=today,
                               source=args.source or "")
    entry, problems = detail.check_entry(entry, setup.raw, setup.cv, tier2=setup.tier2, profile=setup.profile,
                                         bank=setup.bank, facet=facet)
    if problems:
        print("Not written:")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    try:
        detail.append_entry(setup.ledger_path, entry, cv_data=setup.cv, tier2=setup.tier2)
    except detail.DetailError as error:
        print(f"Not written: {error}")
        return 1
    if args.new:
        detail.remember(setup.state, entry_id, "long")  # a new experience starts with the person's own account
        if args.gap:
            setup.state.setdefault("gaps", {})[args.gap] = f"{args.gap_answer or 'yes'}:{entry_id}"
    else:
        detail.remember(setup.state, seed, args.answer_to or facet)  # the question this answer belongs to
    setup.save()
    shown = "confirmed " + today if entry["confirmed"] else "NOT confirmed (never printed)"
    print(f"Added {entry_id} ({entry['tier']}, {shown}): {entry['statement']}")
    if entry.get("tools"):
        print("Tools: " + ", ".join(entry["tools"]))
    for number in entry.get("numbers") or []:
        print(f"Number: {number['value']} {number['unit']} ({number['provenance']})")
    return 0


def cmd_confirm(setup: Setup) -> int:
    args = setup.args
    entry = next((item for item in setup.ledger["entries"] if item["id"] == args.id), None)
    if entry is None:
        print(f"Not done: {args.id} is not in the ledger")
        return 1
    if args.no:
        detail.remember(setup.state, args.id, "confirm", declined=True)
        setup.save()
        print(f"{args.id} stays unconfirmed: it is never printed and not asked about again")
        return 0
    try:
        detail.set_confirmed(setup.ledger_path, args.id, args.date or date.today().isoformat(), cv_data=setup.cv,
                             tier2=setup.tier2)
    except detail.DetailError as error:
        print(f"Not done: {error}")
        return 1
    detail.remember(setup.state, args.id, "confirm")
    setup.save()
    print(f"{args.id} confirmed")
    return 0


def cmd_skip(setup: Setup) -> int:
    args = setup.args
    if args.gap:
        setup.state.setdefault("gaps", {})[args.gap] = "none"
        setup.save()
        print(f"Gap {args.gap}: the person has not done it; never asked again, never added")
        return 0
    if not args.seed or args.facet not in (*detail.FACETS, "long"):
        print("Not done: give --seed and --facet (one of the facets or long), or --gap")
        return 1
    detail.remember(setup.state, args.seed, args.facet, skipped=args.reason or "nothing to add")
    setup.save()
    print(f"{args.seed}: {args.facet} asked, {args.reason or 'nothing to add'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr, sys.stdin):  # German text also when Windows pipes the output
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("next", "status", "add", "confirm", "skip"))
    parser.add_argument("--ledger", required=True)
    parser.add_argument("--cv-data", required=True)
    parser.add_argument("--answers")
    parser.add_argument("--tier2", default="")
    parser.add_argument("--profile")
    parser.add_argument("--vacancies")
    parser.add_argument("--state")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--seed")
    parser.add_argument("--facet")
    parser.add_argument("--statement", default="")
    parser.add_argument("--tool", action="append")
    parser.add_argument("--number", action="append", help="value|unit|provenance, for example 4|Stunden|estimate")
    parser.add_argument("--answer-to", choices=("long", *detail.FACETS))
    parser.add_argument("--unconfirmed", action="store_true", help="the person cannot confirm it: never printed")
    parser.add_argument("--new", action="store_true")
    parser.add_argument("--station")
    parser.add_argument("--tier")
    parser.add_argument("--source")
    parser.add_argument("--gap")
    parser.add_argument("--gap-answer", choices=("yes", "similar", "learned"))
    parser.add_argument("--id")
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--no", action="store_true")
    parser.add_argument("--reason")
    parser.add_argument("--date", help="YYYY-MM-DD (default today)")
    args = parser.parse_args(argv)
    try:
        setup = Setup(args)
    except (CvDataError, LedgerError) as error:
        print(f"The files are not valid yet: {error}")
        return 1
    if args.command == "add" and not args.statement.strip():
        print("Not written: --statement is empty")
        return 1
    if args.command == "confirm" and args.yes == args.no:
        print("Not done: give --yes or --no")
        return 1
    return {"next": cmd_next, "status": cmd_status, "add": cmd_add, "confirm": cmd_confirm, "skip": cmd_skip}[args.command](setup)


if __name__ == "__main__":
    raise SystemExit(main())
