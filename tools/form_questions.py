"""The questions the application forms of the last days asked beyond name, contact and uploads (HQ 14 Dec, C.9).

Sources (her folder, no model): the form results (form_result.json and send_result.json: "questions", and
"fields_open" of older runs) and the form sessions' logs (out/form_session_*.log: the field names Claude in Chrome
read on each page). For each question: its kind (jobfilter.formquestions.kind_of), how often it was seen, and the
answer path the app now has for it.

    python tools/form_questions.py --days 3
Writes out/form_questions.md and .json.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

FIELD = re.compile(r'\b(textbox|combobox|radio|checkbox|listbox|spinbutton|textarea|radiogroup)\s+"([^"]{3,140})"')
CONTACT = re.compile(r"vorname|nachname|name\b|e-?mail|telefon|phone|mobil|stra(?:ß|ss)e|hausnummer|plz|postleitzahl|"
                     r"\bort\b|wohnort|stadt|land\b|country|anrede|titel|geburts|lebenslauf|anschreiben|upload|datei|"
                     r"dokument|anlage|zeugnis|foto|passwort|password|datenschutz|einwilligung|consent|captcha|suche|"
                     r"search|cookie|newsletter|linkedin|xing", re.I)
PATHS = {"salary": "her stored answer (person.salary)", "start": "her start date (person.start_date)",
         "notice": "her notice period (person.notice_period)", "work_permit": "her work permit (person.work_authorisation_text)",
         "language": "her language levels (profile)", "relocation": "her answer on relocation (person.relocation)",
         "travel": "her travel answer (person.travel_willingness)", "licence": "her driving licence (person.driving_licence)",
         "source": "the job's real source (person.source)", "why": "writer B's free text 'warum' (answers.json)",
         "qualification": "writer B's free text 'qualifikation' (answers.json)",
         "hours": "her job format (person / My search)", "other": "an answer given before, else waits for her with the reason"}


def collect(folder: Path, days: int) -> dict:
    from jobfilter.formquestions import kind_of, key
    since = time.time() - days * 86400
    seen: Counter = Counter()
    labels: dict[str, str] = {}
    open_required: Counter = Counter()
    for path in list((folder / "out" / "applications").glob("*/form_result.json")) + \
            list((folder / "out" / "applications").glob("*/send_result.json")):
        if path.stat().st_mtime < since:
            continue
        try:
            result = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for item in result.get("questions") or []:
            if isinstance(item, dict) and item.get("label"):
                seen[key(item["label"])] += 1
                labels.setdefault(key(item["label"]), str(item["label"]))
        for label in result.get("fields_open") or []:
            seen[key(label)] += 1
            open_required[key(label)] += 1
            labels.setdefault(key(label), str(label))
    for log in (folder / "out").glob("form_session_*.log"):
        if log.stat().st_mtime < since:
            continue
        for match in FIELD.finditer(log.read_text(encoding="utf-8", errors="replace").replace('\\"', '"')):
            label = match.group(2).strip()
            if CONTACT.search(label) or len(label.split()) > 20:
                continue
            seen[key(label)] += 1
            labels.setdefault(key(label), label)
    rows = []
    for name, count in seen.most_common():
        label = labels[name]
        if CONTACT.search(label):
            continue
        kind = kind_of(label)
        rows.append({"question": label, "kind": kind, "seen": count, "left_open_before": open_required.get(name, 0),
                     "answer_path": PATHS.get(kind, PATHS["other"])})
    return {"days": days, "questions": rows, "kinds": dict(Counter(row["kind"] for row in rows))}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--days", type=int, default=3)
    parser.add_argument("--folder", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    report = collect(args.folder, args.days)
    out = args.folder / "out"
    (out / "form_questions.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    lines = [f"# Form questions of the last {args.days} days", "", f"{len(report['questions'])} different questions; "
             f"kinds: {report['kinds']}", "", "| Question | Kind | Seen | Left open before | Answer path |", "|---|---|---|---|---|"]
    lines += [f"| {row['question']} | {row['kind']} | {row['seen']} | {row['left_open_before']} | {row['answer_path']} |"
              for row in report["questions"]]
    (out / "form_questions.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({"questions": len(report["questions"]), "kinds": report["kinds"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
