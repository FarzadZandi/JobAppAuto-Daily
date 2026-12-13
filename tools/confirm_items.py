"""Honest, short confirmation of tools, methods and skills (guide stage 2 Gate A and stage 6 step 7).

Every tool, method and skill is confirmed on its own: "Angewandt" (used in a job, an internship or a project),
"Grundkenntnisse" (only learned) or "Nein". The boxes hold at most four items, each its own question; there is never
one answer for a whole group. Facts without any document behind them are listed as resting on the person's word.

list   the items still to confirm, in boxes of at most four (--json for the guide chat), and the facts that rest on
       the person's word only
set    the person's answer for one item: applied keeps it; basic turns the facts that claim it as used into unclear
       ones (never printed) and adds one basic-knowledge fact; no does the same without the basic-knowledge fact.
       With --cv-data, basic and no also take the item out of the skills of lebenslauf_daten.yaml.
check  OK when every item has an answer

Answers are kept in confirmations.yaml next to the ledger. Usage:
  python3 tools/confirm_items.py list workspace/evidence/ledger.json [--cv-data "Job App Docs/lebenslauf_daten.yaml"] [--json]
  python3 tools/confirm_items.py set workspace/evidence/ledger.json --item "<item>" --answer <applied, basic or no>
          [--cv-data "Job App Docs/lebenslauf_daten.yaml"]
  python3 tools/confirm_items.py check workspace/evidence/ledger.json [--cv-data "Job App Docs/lebenslauf_daten.yaml"]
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

from jobfilter.germantext import fold  # noqa: E402
from jobfilter.ledger import rests_on_word  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
except (AttributeError, ValueError):
    pass

BOX = 4  # the question tool shows at most four questions at once
OPTIONS = ["Angewandt", "Grundkenntnisse", "Nein"]
ANSWERS = {"applied": "Angewandt", "basic": "Grundkenntnisse", "no": "Nein"}


def _items(value) -> list[str]:
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    return [str(part).strip() for part in value or [] if str(part).strip()]


def _paths(args) -> tuple[Path, Path]:
    ledger = Path(args.ledger)
    return ledger, ledger.with_name("confirmations.yaml")


def _load(args):
    ledger, store = _paths(args)
    rows = json.loads(ledger.read_text(encoding="utf-8")) if ledger.is_file() else []
    answers = (yaml.safe_load(store.read_text(encoding="utf-8")) or {}) if store.is_file() else {}
    cv = yaml.safe_load(Path(args.cv_data).read_text(encoding="utf-8")) if getattr(args, "cv_data", None) else None
    return rows, answers.get("items") or {}, cv


def collect(rows: list[dict], cv: dict | None) -> tuple[dict[str, dict], list[str]]:
    """The items to confirm (name -> the facts that claim it as used) and the basic-knowledge items of the ledger."""
    items: dict[str, dict] = {}
    basic: list[str] = []
    for row in rows:
        names = _items(row.get("tools")) + _items(row.get("method")) + _items(row.get("skills"))
        tier = str(row.get("tier") or "")
        if tier == "T2":
            basic += [name for name in names if fold(name) not in {fold(item) for item in basic}]
            continue
        if tier != "T1" or str(row.get("audit_status") or "") in {"UNSUPPORTED", "CONTRADICTED", "AMBIGUOUS"}:
            continue
        for name in names:
            key = next((item for item in items if fold(item) == fold(name)), name)
            entry = items.setdefault(key, {"facts": [], "documents": []})
            entry["facts"].append(str(row.get("evidence_id") or ""))
            if not rests_on_word(row):
                entry["documents"].append(str(row.get("source_file") or row.get("source") or "").split(";")[0])
    for skill in (cv or {}).get("skills") or []:
        key = next((item for item in items if fold(item) == fold(str(skill))), str(skill))
        items.setdefault(key, {"facts": [], "documents": []})["in_cv"] = True
    return items, basic


def question(name: str, entry: dict) -> dict:
    where = (f"from your documents ({', '.join(dict.fromkeys(entry['documents']))})" if entry["documents"]
             else "only from what you told me, no document shows it" if entry["facts"]
             else "from the skills of your CV, no document shows it")
    return {"item": name, "question": f"{name}: how did you use it? Applied means in a job, an internship or a project; "
                                      f"basic means you only learned it. Known {where}.",
            "options": OPTIONS, "example": "Angewandt", "facts": entry["facts"], "document": bool(entry["documents"])}


def cmd_list(args) -> int:
    rows, answered, cv = _load(args)
    items, basic = collect(rows, cv)
    open_items = [question(name, entry) for name, entry in items.items() if fold(name) not in {fold(key) for key in answered}]
    boxes = [open_items[start:start + BOX] for start in range(0, len(open_items), BOX)]
    word = [str(row.get("evidence_id") or "") for row in rows if row.get("tier") == "T1" and rests_on_word(row)]
    if args.json:
        print(json.dumps({"boxes": boxes, "basic": basic, "on_word": word}, ensure_ascii=False, indent=1))
        return 0
    if not boxes:
        print(f"Nothing to confirm: every tool, method and skill has an answer ({len(answered)}).")
    for number, box in enumerate(boxes, start=1):
        print(f"Box {number} (one answer per line: {' / '.join(OPTIONS)}):")
        for item in box:
            print(f"  - {item['question']}")
    if basic:
        print("Basic knowledge (Grundkenntnisse) by the documents, never told as experience: " + ", ".join(basic))
    print(f"Facts that rest on the person's word only (no document): {len(word)}" + (f" ({', '.join(word)})" if word else ""))
    return 0


def cmd_set(args) -> int:
    ledger, store = _paths(args)
    rows, answered, cv = _load(args)
    items, _ = collect(rows, cv)
    name = next((item for item in items if fold(item) == fold(args.item)), None)
    if name is None:
        print(f"Problem: '{args.item}' is not a tool, method or skill of the facts" + (" or the CV data" if cv else ""))
        return 1
    today = date.today().isoformat()
    changed = []
    if args.answer in ("basic", "no"):
        for row in rows:
            names = [fold(item) for item in _items(row.get("tools")) + _items(row.get("method")) + _items(row.get("skills"))]
            if row.get("tier") == "T1" and fold(name) in names:
                row["audit_status"] = "AMBIGUOUS"
                row["notes"] = (str(row.get("notes") or "") + f" The person said {ANSWERS[args.answer]} for {name} on "
                                f"{today}: reword without it or leave it out.").strip()
                changed.append(str(row.get("evidence_id")))
        if args.answer == "basic":
            ids = [str(row.get("evidence_id") or "") for row in rows]
            prefix = next((value.rstrip("0123456789") for value in ids if value and "-" not in value), "E")
            numbers = [int(value[len(prefix):]) for value in ids if value.startswith(prefix) and value[len(prefix):].isdigit()]
            width = max((len(value) - len(prefix) for value in ids if value.startswith(prefix)), default=3)
            rows.append({"evidence_id": f"{prefix}{(max(numbers) + 1) if numbers else 1:0{width}d}", "station": "",
                         "claim": f"Grundkenntnisse in {name}.", "tier": "T2", "tools": [name], "numbers": [],
                         "source": f"Auskunft der Person, {today}", "audit_status": "VERIFIED",
                         "confirmed_by_person": today})
        ledger.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
        if cv is not None and any(fold(str(skill)) == fold(name) for skill in cv.get("skills") or []):
            cv["skills"] = [skill for skill in cv["skills"] if fold(str(skill)) != fold(name)]
            Path(args.cv_data).write_text(yaml.safe_dump(cv, allow_unicode=True, sort_keys=False, width=1000), encoding="utf-8", newline="\n")
            changed.append("skills of the CV data")
    answered[name] = {"answer": args.answer, "date": today}
    kept = (yaml.safe_load(store.read_text(encoding="utf-8")) or {}) if store.is_file() else {}
    kept = dict(kept) if isinstance(kept, dict) else {}
    store.write_text(yaml.safe_dump({**kept, "items": answered}, allow_unicode=True, sort_keys=False), encoding="utf-8", newline="\n")
    print(f"{name}: {ANSWERS[args.answer]}" + (f"; changed: {', '.join(changed)}" if changed else ""))
    return 0


def cmd_check(args) -> int:
    rows, answered, cv = _load(args)
    items, _ = collect(rows, cv)
    missing = [name for name in items if fold(name) not in {fold(key) for key in answered}]
    word = [str(row.get("evidence_id") or "") for row in rows if row.get("tier") == "T1" and rests_on_word(row)]
    if missing:
        print("Problem: still to confirm, one answer each: " + ", ".join(missing))
        return 1
    print(f"OK: {len(items)} tools, methods and skills confirmed one by one; {len(word)} facts rest on the person's word only")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("list", "set", "check"):
        command = sub.add_parser(name)
        command.add_argument("ledger")
        command.add_argument("--cv-data")
        if name == "list":
            command.add_argument("--json", action="store_true")
        if name == "set":
            command.add_argument("--item", required=True)
            command.add_argument("--answer", required=True, choices=sorted(ANSWERS))
    args = parser.parse_args(argv)
    return {"list": cmd_list, "set": cmd_set, "check": cmd_check}[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
