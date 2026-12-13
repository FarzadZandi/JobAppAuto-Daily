"""Online profiles as sources (guide stage 1 step 6 and stage 2 step 3): LinkedIn, Xing, GitHub.

links    checks the person's profile links and writes them into workspace/intake.yaml (stage 11 copies them into
         the profile, where forms and the CV header take them). A person without a profile gives none.
read-pdf reads a LinkedIn or Xing profile the person saved as PDF (never sign in, never create an account).
github   reads the public GitHub profile and the person's own public repositories (two requests, no key);
         --from-json DIR reads user.json and repos.json instead (tests, or a copy the person saved).
compare  sets every profile against the CV facts and writes one question per difference (plain words, options, an
         example answer), with the ledger row each answer would write.
answer   writes the person's answer to one question into the stage 2 ledger, with the profile as source:
         applied or yes -> T1, basic -> T2 (Grundkenntnisse), no -> nothing.

Usage:
  python3 tools/profiles.py links workspace/intake.yaml [--linkedin URL] [--xing URL] [--github URL]
  python3 tools/profiles.py read-pdf workspace/sources/LinkedIn.pdf --kind linkedin --out workspace/sources/profiles
  python3 tools/profiles.py github https://github.com/USER --out workspace/sources/profiles [--from-json DIR]
  python3 tools/profiles.py compare workspace/sources/profiles --ledger workspace/evidence/ledger.json
  python3 tools/profiles.py answer workspace/sources/profiles --id P03 --answer applied --ledger workspace/evidence/ledger.json
          [--station ID] [--statement "..."]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402

from jobfilter import profiles as pf  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
except (AttributeError, ValueError):
    pass

QUESTIONS = "questions.yaml"


def _write_yaml(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=1000), encoding="utf-8", newline="\n")


def cmd_links(args) -> int:
    target = Path(args.file)
    data = (yaml.safe_load(target.read_text(encoding="utf-8")) or {}) if target.is_file() else {}
    links = dict(data.get("profiles") or {})
    for kind in pf.KINDS:
        value = getattr(args, kind)
        if value is None:
            continue
        if not value.strip():
            links[kind] = ""
            continue
        try:
            links[kind] = pf.check_link(kind, value)
        except pf.ProfileError as error:
            print(f"Problem: {error}")
            return 1
    data["profiles"] = {kind: links.get(kind, "") for kind in pf.KINDS}
    _write_yaml(target, data)
    shown = ", ".join(f"{kind} {value}" for kind, value in data["profiles"].items() if value) or "none (the person has no profile)"
    print(f"Profile links in {target}: {shown}")
    return 0


def cmd_read_pdf(args) -> int:
    try:
        profile = pf.read_pdf(args.pdf, args.kind)
    except pf.ProfileError as error:
        print(f"Problem: {error}")
        return 1
    out = Path(args.out) / f"{args.kind}.yaml"
    _write_yaml(out, profile)
    print(f"Read {args.pdf}: {len(profile['entries'])} entries, {len(profile['skills'])} skills, "
          f"{len(profile['languages'])} languages -> {out}")
    return 0


def cmd_github(args) -> int:
    try:
        user = pf.github_user(args.link) if "/" in args.link else args.link
        if args.from_json:
            folder = Path(args.from_json)
            profile = pf.github_profile(json.loads((folder / "user.json").read_text(encoding="utf-8")),
                                        json.loads((folder / "repos.json").read_text(encoding="utf-8")))
        else:
            profile = pf.read_github(user)
    except (pf.ProfileError, OSError, ValueError) as error:
        print(f"Problem: {error}")
        return 1
    out = Path(args.out) / "github.yaml"
    _write_yaml(out, profile)
    print(f"Read GitHub {profile['user'] or user}: {len(profile['repos'])} own public repositories -> {out}")
    return 0


def _stations_from_ledger(rows) -> dict:
    """The stations of the stage 2 ledger, for a comparison before lebenslauf_daten.yaml exists."""
    stations: dict[str, dict] = {}
    for row in rows or []:
        key = str(row.get("station") or "")
        if not key:
            continue
        item = stations.setdefault(key, {"id": key, "employer": "", "title": "", "start": "", "end": "", "current": False})
        for field, name in (("employer", "employer_or_source"), ("title", "role_or_project"), ("start", "start_date"),
                            ("end", "end_date")):
            if not item[field] and row.get(name):
                item[field] = str(row[name])
        if str(row.get("end_date") or "").casefold() in ("heute", "present", "current"):
            item["current"], item["end"] = True, ""
    work = [item for item in stations.values() if not item.get("education")]
    return {"work": work, "education": [], "skills": [], "languages": []}


def _intake_languages(intake: dict) -> list[dict]:
    """German, English and the other languages of the intake, as the CV data writes them."""
    given = intake.get("languages") or {}
    found = [{"language": name, "level": str(given.get(code) or "")} for code, name in (("de", "Deutsch"), ("en", "Englisch"))
             if given.get(code)]
    for other in given.get("others") or []:
        if isinstance(other, dict):
            found.append({"language": str(other.get("language") or ""), "level": str(other.get("level") or "")})
        else:  # "Französisch B1"
            name, _, level = str(other).partition(" ")
            found.append({"language": name, "level": level})
    return found


def cmd_compare(args) -> int:
    folder = Path(args.folder)
    profiles = [pf.load(folder / f"{kind}.yaml") for kind in pf.KINDS]
    profiles = [item for item in profiles if item]
    if not profiles:
        print("No profile read yet: the person has none, or read-pdf / github was not run. Nothing to compare.")
        _write_yaml(folder / QUESTIONS, {"questions": []})
        return 0
    rows = pf.load(args.ledger) if args.ledger else []
    cv = pf.load(args.cv_data) if args.cv_data else None
    if not cv:
        cv = _stations_from_ledger(rows)
    if args.intake and not cv.get("languages"):
        cv["languages"] = _intake_languages(pf.load(args.intake) or {})
    tools = [tool for row in rows or [] for tool in row.get("tools") or []]
    text = " ".join(str(row.get("claim") or row.get("statement") or "") for row in rows or [])
    questions = pf.compare(profiles, cv, known_tools=tools, ledger_text=text)
    _write_yaml(folder / QUESTIONS, {"questions": questions})
    print(f"{len(questions)} question(s) for the person -> {folder / QUESTIONS}")
    for item in questions:
        print(f"  {item['id']} ({item['kind']}, {item['source']}): {item['question']}")
        print(f"      Options: {' / '.join(item['options'])}   Example: {item['example']}")
    return 0


def _next_id(rows) -> str:
    numbers = []
    prefix = "E"
    for row in rows:
        value = str(row.get("evidence_id") or "")
        head = value.rstrip("0123456789")
        tail = value[len(head):]
        if head and tail and "-" not in value:
            prefix = head
            numbers.append(int(tail))
    width = max((len(str(row.get("evidence_id") or "")) - len(prefix) for row in rows), default=3)
    return f"{prefix}{(max(numbers) + 1) if numbers else 1:0{max(width, 2)}d}"


def _remember_skill(ledger_path: Path, skill: str, answer: str) -> None:
    """Ask once (Fast Setup): the person said how they used a skill of their profile; the tool confirmation of the
    ledger (tools/confirm_items.py, confirmations.yaml next to the ledger) never asks it again."""
    from datetime import date
    store = ledger_path.with_name("confirmations.yaml")
    data = (yaml.safe_load(store.read_text(encoding="utf-8")) or {}) if store.is_file() else {}
    items = data.get("items") or {}
    if not any(str(name).casefold() == skill.casefold() for name in items):
        items[skill] = {"answer": answer, "date": date.today().isoformat(), "how": "profile question"}
    _write_yaml(store, {**(data if isinstance(data, dict) else {}), "items": items})


def cmd_answer(args) -> int:
    folder = Path(args.folder)
    questions = (pf.load(folder / QUESTIONS) or {}).get("questions") or []
    question = next((item for item in questions if item["id"] == args.id), None)
    if question is None:
        print(f"Problem: no question {args.id} in {folder / QUESTIONS} (run compare first)")
        return 1
    ledger_path = Path(args.ledger)
    rows = json.loads(ledger_path.read_text(encoding="utf-8")) if ledger_path.is_file() else []
    try:
        row = pf.ledger_row(question, args.answer, evidence_id=_next_id(rows), station=args.station or "",
                            statement=args.statement or "")
    except pf.ProfileError as error:
        print(f"Problem: {error}")
        return 1
    question["answered"] = args.answer
    _write_yaml(folder / QUESTIONS, {"questions": questions})
    if question.get("kind") == "skill" and args.answer in ("applied", "basic", "no"):
        _remember_skill(ledger_path, str(question.get("skill") or question["row"]["claim"]), args.answer)
    if row is None:
        print(f"{args.id}: answer '{args.answer}' recorded; nothing written to the ledger "
              + ("(the person said no)" if args.answer == "no" else "(settle it in the CV data and the ledger)"))
        return 0
    rows.append(row)
    ledger_path.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    print(f"{args.id}: added {row['evidence_id']} ({row['tier']}, source: {row['source']}): {row['claim']}")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    links = sub.add_parser("links")
    links.add_argument("file")
    for kind in pf.KINDS:
        links.add_argument(f"--{kind}")
    read = sub.add_parser("read-pdf")
    read.add_argument("pdf")
    read.add_argument("--kind", required=True, choices=("linkedin", "xing"))
    read.add_argument("--out", required=True)
    github = sub.add_parser("github")
    github.add_argument("link")
    github.add_argument("--out", required=True)
    github.add_argument("--from-json")
    compare = sub.add_parser("compare")
    compare.add_argument("folder")
    compare.add_argument("--ledger")
    compare.add_argument("--cv-data")
    compare.add_argument("--intake", help="workspace/intake.yaml: the languages the person gave")
    answer = sub.add_parser("answer")
    answer.add_argument("folder")
    answer.add_argument("--id", required=True)
    answer.add_argument("--answer", required=True, choices=sorted(pf.ANSWERS))
    answer.add_argument("--ledger", required=True)
    answer.add_argument("--station")
    answer.add_argument("--statement")
    args = parser.parse_args(argv)
    return {"links": cmd_links, "read-pdf": cmd_read_pdf, "github": cmd_github, "compare": cmd_compare,
            "answer": cmd_answer}[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
