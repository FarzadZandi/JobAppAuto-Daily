"""Check the app's paragraph bank (Job App Docs/anschreiben_bausteine.yaml) with the app's own rules:
exactly two proof paragraphs of 40–90 words per configured family, no banned phrases, no Tier 2 skills,
no German level above the profile, no dashes as connectors.

With --ledger and --cv-data the evidence checker also checks every paragraph against the evidence ledger
(Job App Docs/nachweise.yaml): a detail the person has not confirmed is listed under CONFIRM.

Usage: python tools/validate_bank.py BANK_YAML --keywords keywords.json [--answers antworten.yaml] [--profile bewerberprofil.yaml]
       [--ledger nachweise.yaml --cv-data lebenslauf_daten.yaml]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jobfilter import applicant, evidence  # noqa: E402
from jobfilter.paragraph_bank import check_paragraph_bank, format_bank_report  # noqa: E402
from jobfilter.scoring import family_codes, load_keywords  # noqa: E402


def strict_mode(config: Path) -> bool:
    """Strict paragraph bank: config.yaml decides by its own line; without config.yaml or without the line, not
    strict (the default for everyone again since the fix round of 2026-12-12)."""
    import yaml
    if not config.is_file():
        return False
    data = yaml.safe_load(config.read_text(encoding="utf-8")) or {}
    return bool(data.get("strict_paragraph_bank", False)) if isinstance(data, dict) else False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("bank", type=Path)
    parser.add_argument("--keywords", type=Path, required=True)
    parser.add_argument("--answers", type=Path)
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--ledger", type=Path)
    parser.add_argument("--cv-data", type=Path)
    parser.add_argument("--cv-selection", type=Path,
                        help="the family CVs (default: lebenslauf_auswahl next to --cv-data); their bullets are facts too")
    parser.add_argument("--config", type=Path, default=Path("config.yaml"),
                        help="strict_paragraph_bank is read from it (default false)")
    args = parser.parse_args(argv)
    from jobfilter import paragraph_bank
    paragraph_bank.configure(strict=strict_mode(args.config))
    applicant.configure(args.profile, args.answers)
    if args.ledger:
        selection = args.cv_selection or (args.cv_data.parent / "lebenslauf_auswahl" if args.cv_data else None)
        evidence.configure(cv_data_path=args.cv_data, ledger_path=args.ledger, profile=args.profile, bank=args.answers,
                           selection_dir=selection)
        state = evidence.status()
        print("Evidence ledger: " + (f"{state['entries']} entries, every paragraph is checked against it" if state["ready"]
                                    else f"not used ({state['error'] or 'missing'})"))
    families = family_codes(load_keywords(args.keywords))
    import yaml
    tier2 = tuple((yaml.safe_load(args.answers.read_text(encoding="utf-8")) or {}).get("tier2_skills") or ()) if args.answers else ()
    report = check_paragraph_bank(args.bank, families=families, tier2_skills=tier2, german_level=applicant.german_level())
    print(format_bank_report(report, args.bank))
    print("Mode: " + ("strict: a paragraph that fails must be reworded until it passes; the setup cannot finish before"
                      if paragraph_bank.strict() else "not strict: a paragraph the fact check questions is a warning"))
    return 1 if report.errors or report.missing or report.confirm else 0


if __name__ == "__main__":
    raise SystemExit(main())
