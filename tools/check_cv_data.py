"""Check the CV data for forms (Job App Docs/lebenslauf_daten.yaml) with the app's own rules: dates as MM/JJJJ,
current stations without an end date, no Grundkenntnisse as skills, language levels as in the profile.

Usage: python tools/check_cv_data.py CV_YAML [--profile bewerberprofil.yaml] [--answers antworten.yaml]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jobfilter.cvdata import CvDataError, load_cv_data  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("cv_data", type=Path)
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--answers", type=Path)
    args = parser.parse_args(argv)
    import yaml
    profile = (yaml.safe_load(args.profile.read_text(encoding="utf-8")) or {}) if args.profile else {}
    answers = (yaml.safe_load(args.answers.read_text(encoding="utf-8")) or {}) if args.answers else {}
    try:
        data = load_cv_data(args.cv_data, tier2_skills=answers.get("tier2_skills") or (), profile=profile)
    except CvDataError as error:
        print("Problems:")
        for problem in str(error).split("; "):
            print(f"  - {problem}")
        return 1
    print(f"OK: {len(data['work'])} stations, {len(data['education'])} degrees, {len(data['skills'])} skills, "
          f"{len(data['languages'])} languages")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
