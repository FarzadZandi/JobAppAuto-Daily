"""Field check (guide stages 3, 4 and 9): search terms, families and keywords come from the person's own field.

The package's examples are for one fictional analytics profile (templates/example_families.md,
templates/example_persona/keywords.json, templates/letter_baukasten.example.yaml and the analytics dictionary). This
check flags every term of those examples that stands in the person's seeds, family definitions or keyword dictionary
but nowhere in the person's own material: the evidence ledger, the CV data, the intake and the person's market corpus.
Such a term was carried over from the example and does not describe this person's work.

Usage:
  python3 tools/field_check.py workspace/market/seeds.md --ledger workspace/evidence/ledger.json --intake workspace/intake.yaml
          --vacancies workspace/market/vacancies [--cv-data "Job App Docs/lebenslauf_daten.yaml"]
  (the same for workspace/families/families.md, workspace/families/role_families.json or keywords.json)
Exit 0 and "OK" when nothing is borrowed; exit 1 with the borrowed terms otherwise.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import yaml  # noqa: E402

from vacancy_io import STOP, load, normalize  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
except (AttributeError, ValueError):
    pass

EXAMPLES = ("templates/example_persona/keywords.json", "templates/keywords_example_analytics.json")
# The person-specific sections of a keyword dictionary; the generic ones (formats, German level, seniority, regex)
# are the template's and the same for everyone.
KEYWORD_SECTIONS = ("cv_families", "priority_title_evidence", "title_boost", "analysis_task", "methods", "tools_strong",
                    "tools_basic_or_adjacent", "context_bonus", "marketing_talking_exclusion", "soft_flag")
CORE = ("sql", "python", "tableau", "power bi", "dashboard", "dashboards", "datenanalyse", "data science", "data analyst",
        "analytics", "business intelligence", "pandas", "scikit-learn", "machine learning", "datenqualitaet",
        "datenvisualisierung", "reporting", "kennzahlen", "controlling", "statistik", "datensaetze", "analyst",
        "prognose", "absatzprognosen", "forecasting", "etl", "data warehouse", "bi")


NOT_TERMS = {"reason", "rule", "flag", "weight", "value", "drop_reason", "field", "prefer", "max_gap", "enabled"}


def _strings(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [item for key, part in value.items() if not str(key).startswith("_") and str(key) not in NOT_TERMS
                for item in _strings(part)]
    if isinstance(value, list):
        return [item for part in value for item in _strings(part)]
    return []


def _template_generic() -> set[str]:
    """Terms of the empty keyword template: generic, never borrowed."""
    data = json.loads((ROOT / "templates" / "keywords.template.json").read_text(encoding="utf-8"))
    return {normalize(term) for term in _strings(data)}


def vocabulary() -> set[str]:
    """Terms of the analytics examples: the person-specific terms of the example dictionaries, and core analytics words
    (the family labels and the example families' titles are among the dictionary terms)."""
    terms: set[str] = set(CORE)
    for name in EXAMPLES:
        path = ROOT / name
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            for section in KEYWORD_SECTIONS:
                terms |= {normalize(term) for term in _strings(data.get(section)) if 3 <= len(normalize(term)) <= 40}
    generic = _template_generic() | STOP
    return {term for term in terms if term and term not in generic and not term.isdigit() and not re.fullmatch(r"b\d\d\w*", term)}


def own_text(args) -> str:
    parts: list[str] = []
    if args.ledger and Path(args.ledger).is_file():
        rows = json.loads(Path(args.ledger).read_text(encoding="utf-8"))
        parts += [" ".join(_strings(row)) for row in rows]
    for name in (args.cv_data, args.intake):
        if name and Path(name).is_file():
            parts += _strings(yaml.safe_load(Path(name).read_text(encoding="utf-8")) or {})
    if args.vacancies and Path(args.vacancies).is_dir():
        parts += [item["title"] + " " + item["body"] for item in load(Path(args.vacancies))]
    return " " + normalize(" ".join(parts)) + " "


def checked_text(path: Path) -> list[str]:
    if path.suffix == ".json":
        data = json.loads(path.read_text(encoding="utf-8"))
        if "employment_gate" in data:  # a keyword dictionary: only the person-specific sections
            data = {section: data.get(section) for section in (*KEYWORD_SECTIONS, "kill_conditional", "hard_exclusion")}
            data["kill_conditional"] = {key: value for key, value in (data["kill_conditional"] or {}).items()
                                        if key != "thesis_trainee_title"}
            data["hard_exclusion"] = {"excluded_title_roles": (data["hard_exclusion"] or {}).get("excluded_title_roles")}
        return [normalize(item) for item in _strings(data)]
    return [normalize(path.read_text(encoding="utf-8"))]


def borrowed(path: Path, own: str, terms: set[str]) -> list[str]:
    texts = [" " + text + " " for text in checked_text(path)]
    found = []
    for term in sorted(terms):
        pattern = f" {term} "
        if any(pattern in text for text in texts) and pattern not in own:
            found.append(term)
    return found


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="+")
    parser.add_argument("--ledger")
    parser.add_argument("--intake")
    parser.add_argument("--vacancies")
    parser.add_argument("--cv-data")
    args = parser.parse_args(argv)
    own = own_text(args)
    terms = vocabulary()
    problems = 0
    for name in args.files:
        path = Path(name)
        if not path.is_file():
            print(f"Problem: {path} does not exist")
            problems += 1
            continue
        found = borrowed(path, own, terms)
        if found:
            problems += 1
            print(f"Problem: {path} has terms of the analytics example that are nowhere in the person's facts, intake "
                  f"or ads: {', '.join(found)}. Take the terms from the person's own field.")
        else:
            print(f"OK: {path}: every term of the analytics examples it uses is in the person's own material")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
