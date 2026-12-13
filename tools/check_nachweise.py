"""Check the evidence ledger for the app (Job App Docs/nachweise.yaml) with the app's own rules: every station id
exists in lebenslauf_daten.yaml, every T2 tool is in tier2_skills of the answer bank, every entry has a source,
every number has a provenance tag. With --attachments (the attachment index Job App Docs/anlagen.yaml): no entry
comes from an ID or residence document (Attachments chat, 2026-12-02: such documents are never evidence).

Usage: python tools/check_nachweise.py NACHWEISE_YAML --cv-data lebenslauf_daten.yaml [--profile bewerberprofil.yaml]
       [--answers antworten.yaml] [--tier2 "SAP, Power BI"] [--attachments anlagen.yaml]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jobfilter.cvdata import CvDataError, load_cv_data  # noqa: E402
from jobfilter.ledger import LedgerError, ledger_counts, load_ledger, rests_on_word  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("ledger", type=Path)
    parser.add_argument("--cv-data", type=Path, required=True)
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--answers", type=Path)
    parser.add_argument("--tier2", default="", help="comma-separated tier2_skills when no answer bank exists yet")
    parser.add_argument("--attachments", type=Path, help="the attachment index (Job App Docs/anlagen.yaml), if it exists")
    args = parser.parse_args(argv)
    import yaml
    profile = (yaml.safe_load(args.profile.read_text(encoding="utf-8")) or {}) if args.profile else {}
    answers = (yaml.safe_load(args.answers.read_text(encoding="utf-8")) or {}) if args.answers else {}
    tier2 = [*(answers.get("tier2_skills") or ()), *(item.strip() for item in args.tier2.split(",") if item.strip())]
    try:
        cv_data = load_cv_data(args.cv_data, tier2_skills=tier2, profile=profile)
    except CvDataError as error:
        print(f"Problems: lebenslauf_daten.yaml is not valid, so the stations cannot be checked: {error}")
        return 1
    try:
        ledger = load_ledger(args.ledger, cv_data=cv_data, tier2_skills=tier2)
    except LedgerError as error:
        print("Problems:")
        for problem in str(error).split("; "):
            print(f"  - {problem}")
        return 1
    if args.attachments is not None and args.attachments.is_file():
        from jobfilter.attachments import AttachmentError, load_index, restricted_sources
        try:
            index = load_index(args.attachments)
        except AttachmentError as error:
            print(f"Problems:\n  - {error}")
            return 1
        raw = (yaml.safe_load(args.ledger.read_text(encoding="utf-8")) or {}).get("entries") or []
        problems = restricted_sources([entry for entry in raw if isinstance(entry, dict)], index)
        if problems:
            print("Problems:")
            for problem in problems:
                print(f"  - {problem}")
            return 1
    counts = ledger_counts(ledger)
    print(f"OK: {counts['entries']} entries ({counts['t1']} T1, {counts['t2']} T2, {counts['u']} unclear), "
          f"{counts['confirmed']} confirmed ({counts['confirmed_in_list']} in the list the person read), "
          f"{counts['to_confirm']} to confirm, {counts['numbers']} numbers "
          f"({counts['estimates']} estimates, {counts['cannot_confirm']} never printed)")
    if counts["on_word"]:
        # A fact without a document is still the person's fact; they should be ready to explain it in an interview.
        print(f"Note: {counts['on_word']} applied fact(s) rest on the person's word only (no document): "
              + ", ".join(entry["id"] for entry in ledger["entries"] if entry["tier"] == "T1" and rests_on_word(entry)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
