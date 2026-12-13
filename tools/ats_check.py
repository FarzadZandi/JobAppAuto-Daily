"""ATS keyword check per CV family.

For each family: the 40 terms that appear in most of that family's vacancies (title, tasks, requirements, tools,
methods). Each term is: present (already in the CV), add (backed by T1 evidence but missing from the CV),
basic (only Tier 2 evidence: Grundkenntnisse line at most) or gap (no evidence: never add).

Usage: python tools/ats_check.py VACANCY_DIR CV_TXT LEDGER_JSON OUT_MD [--family B01] [--top 40]
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vacancy_io import load, ngrams, normalize, term_text  # noqa: E402


def evidence_text(ledger: Path, cv_data: Path | None = None) -> tuple[str, str]:
    """T1 and T2 evidence as normalised text. ``ledger`` is the stage-2 ledger (JSON rows with tier and claim) or
    the app's evidence ledger nachweise.yaml (T1 counts only when the person confirmed it; tier U never). With
    ``cv_data`` (lebenslauf_daten.yaml) its skills and station descriptions count as T1 too."""
    if ledger.suffix.lower() in {".yaml", ".yml"}:
        import yaml
        raw = yaml.safe_load(ledger.read_text(encoding="utf-8")) or {}
        entries = raw.get("entries", raw) if isinstance(raw, dict) else raw
        def joined(entry: dict) -> str:
            return " ".join([str(entry.get("statement") or ""), *map(str, entry.get("tools") or [])])
        t1 = [joined(entry) for entry in entries if str(entry.get("tier")).upper() == "T1" and entry.get("confirmed")]
        t2 = [joined(entry) for entry in entries if str(entry.get("tier")).upper() == "T2"]
        if cv_data is not None:
            data = yaml.safe_load(cv_data.read_text(encoding="utf-8")) or {}
            t1 += [str(skill) for skill in data.get("skills") or []]
            t1 += [str(line) for entry in data.get("work") or [] for line in entry.get("description") or []]
        # One break between two facts, so no term is made of the end of one fact and the start of the next.
        return f" {' ### '.join(normalize(text) for text in t1)} ", f" {' ### '.join(normalize(text) for text in t2)} "
    rows = json.loads(ledger.read_text(encoding="utf-8"))
    rows = rows.get("rows", rows) if isinstance(rows, dict) else rows
    def flat(row: dict) -> str:
        return " ".join(str(v) if not isinstance(v, list) else " ".join(map(str, v)) for k, v in row.items()
                        if k not in {"evidence_id", "source_file", "source_location", "audit_status", "confidence"})
    t1 = " ".join(flat(r) for r in rows if str(r.get("tier") or r.get("evidence_tier") or "").upper().startswith("T1"))
    t2 = " ".join(flat(r) for r in rows if str(r.get("tier") or r.get("evidence_tier") or "").upper().startswith("T2"))
    return f" {normalize(t1)} ", f" {normalize(t2)} "


def verdict(term: str, cv_text: str, t1: str, t2: str) -> str:
    """present (in the CV), add (T1 evidence, missing from the CV), basic (T2 only) or gap (no evidence)."""
    padded = f" {term} "
    if padded in cv_text:
        return "present"
    if padded in t1:
        return "add"
    if padded in t2:
        return "basic"
    return "gap"


def family_coverage(
    vacancies: Path, cv: Path, ledger: Path, family: str | None = None, top: int | None = 40,
) -> dict[str, dict]:
    """Per family: number of vacancies, the terms with their verdicts, and the coverage of supported terms.

    ``top`` limits the list to the most frequent terms (the report). ``top=None`` checks every term that occurs
    often enough, without merging words into phrases: the benchmark in tools/bench/cv_coverage.py.
    """
    items = load(vacancies, "main")
    groups: dict[str, list] = {}
    for item in items:
        key = item["family"] or "unlabelled"
        if family and key != family:
            continue
        groups.setdefault(key, []).append(item)
    cv_text = f" {normalize(cv.read_text(encoding='utf-8'))} "
    t1, t2 = evidence_text(ledger)
    result: dict[str, dict] = {}
    for key in sorted(groups):
        members = groups[key]
        counts = Counter(term for item in members for term in ngrams(term_text(item)))
        minimum = 2 if len(members) >= 5 else 1
        # Most frequent first; on a tie the longer phrase, then alphabetical. Ties used to follow set order,
        # which changes with PYTHONHASHSEED, so the coverage changed from run to run.
        terms = [t for t in sorted(counts, key=lambda t: (-counts[t], -len(t.split()), t)) if counts[t] >= minimum]
        kept: list[str] = terms if top is None else []
        if top is not None:
            # Prefer longer phrases: drop a single word that only occurs inside a kept phrase with the same count.
            for term in terms:
                if any(f" {term} " in f" {other} " and counts[other] == counts[term] for other in kept):
                    continue
                kept.append(term)
                if len(kept) == top:
                    break
        rows = [(term, counts[term], verdict(term, cv_text, t1, t2)) for term in kept]
        supported = sum(v in {"present", "add"} for _, _, v in rows)
        present = sum(v == "present" for _, _, v in rows)
        result[key] = {
            "vacancies": len(members), "rows": rows, "present": present, "supported": supported,
            "coverage": present / supported if supported else None,
        }
    return result


def check(vacancies: Path, cv: Path, ledger: Path, family: str | None, top: int) -> str:
    lines = ["# ATS check", "", f"CV: {cv.name}", ""]
    for key, entry in family_coverage(vacancies, cv, ledger, family, top).items():
        coverage, present, supported = entry["coverage"] or 0.0, entry["present"], entry["supported"]
        lines += [f"## {key} ({entry['vacancies']} vacancies)", "",
                  f"Coverage of supported terms: {coverage:.0%} ({present} of {supported}). Target: at least 80 %.", "",
                  "| Term | Vacancies | Verdict |", "|---|---:|---|"]
        lines += [f"| {t} | {c} | {v} |" for t, c, v in entry["rows"]]
        lines += ["", "add = backed by T1 evidence, put it in the CV naturally; basic = Grundkenntnisse line only; "
                  "gap = no evidence, never add.", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("vacancies", type=Path)
    parser.add_argument("cv", type=Path, help="plain-text twin written by build_cv_docx.py")
    parser.add_argument("ledger", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--family")
    parser.add_argument("--top", type=int, default=40)
    args = parser.parse_args(argv)
    report = check(args.vacancies, args.cv, args.ledger, args.family, args.top)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(report, encoding="utf-8", newline="\n")
    print(f"Wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
