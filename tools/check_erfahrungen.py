"""Check the experience bank (Job App Docs/erfahrungen.yaml) with the app's own rules: every sentence traces to
confirmed T1 entries of the evidence ledger (its numbers, tools and employer are theirs, it retells their words),
every text passes the evidence checker, the story has situation, task, action and result in 40 to 90 words, the
answers have 20 to 50 and 40 to 150 words, CV bullets have no "ich" and at most 180 characters.

Usage: python tools/check_erfahrungen.py ERFAHRUNGEN_YAML --ledger nachweise.yaml --cv-data lebenslauf_daten.yaml
       [--profile bewerberprofil.yaml] [--answers antworten.yaml] [--tier2 "SAP, Power BI"]
Prints OK and the counts, or every problem; exit 1 when a text cannot be used.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jobfilter import applicant, evidence  # noqa: E402
from jobfilter.cvdata import CvDataError, load_cv_data  # noqa: E402
from jobfilter.ledger import LedgerError, load_ledger  # noqa: E402
from jobfilter.storybank import BankError, check_bank, format_report, load_bank  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr, sys.stdin):  # German text also when Windows pipes the output
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("bank", type=Path)
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument("--cv-data", type=Path, required=True)
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--answers", type=Path)
    parser.add_argument("--tier2", default="", help="comma-separated tier2_skills when no answer bank exists yet")
    args = parser.parse_args(argv)
    import yaml
    profile = (yaml.safe_load(args.profile.read_text(encoding="utf-8")) or {}) if args.profile else {}
    answers = (yaml.safe_load(args.answers.read_text(encoding="utf-8")) or {}) if args.answers else {}
    tier2 = [*(answers.get("tier2_skills") or ()), *(item.strip() for item in args.tier2.split(",") if item.strip())]
    try:
        cv_data = load_cv_data(args.cv_data, tier2_skills=tier2, profile=profile or None)
        ledger = load_ledger(args.ledger, cv_data=cv_data, tier2_skills=tier2)
        stories = load_bank(args.bank)
    except (CvDataError, LedgerError, BankError) as error:
        print("Problems:")
        for problem in str(error).split("; "):
            print(f"  - {problem}")
        return 1
    bank = {**answers, "tier2_skills": tier2}
    applicant.configure(profile, bank)
    evidence.configure_data(cv_data=cv_data, ledger=ledger, profile=profile, bank=bank)
    tools = [*tier2, *(str(skill) for skill in cv_data.get("skills") or [])]
    report = check_bank(stories, ledger, cv_data, tools=tools)
    print(("OK" if report.ok else "Problems") + ": " + format_report(report, args.bank, stories))
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
