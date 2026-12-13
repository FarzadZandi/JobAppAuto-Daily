"""Write a family's CV selection file (Job App Docs/lebenslauf_auswahl/B01.yaml) from its family CV of guide stage 6
(workspace/cv/B01.yaml) and check that the CV built from data is the same CV, line for line.

Problems (exit 1): the family CV has a role, station or language level that lebenslauf_daten.yaml does not have;
fix the CV data or the family CV first. Notes: wording the selection keeps as written (dates, degree, header).

Setup for anyone (2026-12-11): the app's CV keeps what the person's CV has. The photo of the family DOCX
(Job App Docs/*_01.docx, or --docx) is copied next to the selection file and used by every job's CV; the headline,
the work-permit line and the place of each station come along from the family CV. With the evidence ledger next to
the CV data (Job App Docs/nachweise.yaml, guide stage 11 step 3b) the CV is also checked as Prepare checks it, and
every problem says what is wrong, where, and the one thing to do.

Usage: python tools/cv_selection.py FAMILY_CV_YAML --cv-data lebenslauf_daten.yaml --profile bewerberprofil.yaml
       --out "Job App Docs/lebenslauf_auswahl/B01.yaml" [--family B01] [--answers antworten.yaml] [--docx FAMILY.docx]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import yaml  # noqa: E402

from jobfilter.cvbuild import (  # noqa: E402
    CvBuildError, EXAMPLE_NAME, cv_content, same_cv, selection_from_family, selection_yaml, validate_selection,
)
from jobfilter.cvdata import CvDataError, load_cv_data  # noqa: E402

HEADER = f"""# CV selection, written by tools/cv_selection.py from the family CV. Format and rules: {EXAMPLE_NAME}.
"""


def family_docx(out: Path, family: str) -> Path | None:
    """The family's DOCX as the app finds it: Job App Docs/*_NN.docx next to the selection folder."""
    documents = out.resolve().parent.parent
    found = sorted(documents.glob(f"*_{family.removeprefix('B')}.docx")) if documents.is_dir() else []
    return found[0] if found else None


def docx_photo(path: Path) -> tuple[bytes, str] | None:
    """The largest picture of a DOCX (a CV's photo) and its file ending, or None."""
    try:
        from docx import Document
        document = Document(str(path))
    except Exception:  # noqa: BLE001 - no python-docx or not a DOCX: no photo to take
        return None
    pictures = [(rel.target_part.blob, rel.target_part.partname.ext) for rel in document.part.rels.values()
                if "image" in rel.reltype and not rel.is_external]
    return max(pictures, key=lambda item: len(item[0])) if pictures else None


def keep_photo(selection: dict, family_cv: dict, source: Path, out: Path, docx: Path | None, family: str) -> str:
    """The photo the person's CV has, next to the selection file; returns a note or ""."""
    wanted = str(family_cv.get("photo") or "").strip()
    if wanted and wanted.casefold() not in {"false", "no", "nein"}:
        photo = Path(wanted) if Path(wanted).is_absolute() else source.parent / wanted
        if photo.is_file():
            target = out.parent / f"{family}_foto{photo.suffix.lower()}"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(photo.read_bytes())
            selection["photo"] = target.name
            return f"photo: {photo.name} copied to {target.name} for every job's CV"
    found = docx_photo(docx) if docx and docx.is_file() else None
    if found:
        blob, ending = found
        target = out.parent / f"{family}_foto.{ending}"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(blob)
        selection["photo"] = target.name
        return f"photo: taken from {docx.name} for every job's CV"
    return ""


def fact_check(selection: dict, cv_data: dict, profile: dict, args) -> list[str]:
    """The CV built from data, checked as Prepare checks it; each problem as: what, where, the one thing to do."""
    ledger = args.cv_data.parent / "nachweise.yaml"
    if not ledger.is_file():
        return []
    import shutil
    import tempfile
    from jobfilter import evidence
    from jobfilter.cvbuild import build_job_cv
    from jobfilter.cvmessages import explain_all
    keywords = Path("keywords.json")
    with tempfile.TemporaryDirectory() as folder:
        for other in sorted(args.out.parent.glob("B[0-9][0-9].yaml")) if args.out.parent.is_dir() else []:
            shutil.copy2(other, Path(folder) / other.name)
        (Path(folder) / f"{selection['family'] or args.out.stem}.yaml").write_text(selection_yaml(selection), encoding="utf-8")
        evidence.configure(cv_data_path=args.cv_data, ledger_path=ledger, profile=args.profile, bank=args.answers,
                           keywords_path=keywords if keywords.is_file() else None, selection_dir=Path(folder))
        if not evidence.ready():
            return []
        built = build_job_cv(cv_data, validate_selection(selection, cv_data), profile)
        evidence.reset()
    return explain_all(built["findings"], built["content"], family=selection.get("family") or args.out.stem)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("family_cv", type=Path)
    parser.add_argument("--cv-data", type=Path, required=True)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--family", default="")
    parser.add_argument("--answers", type=Path)
    parser.add_argument("--docx", type=Path, help="the family DOCX (default: Job App Docs/*_NN.docx next to --out)")
    args = parser.parse_args(argv)
    profile = yaml.safe_load(args.profile.read_text(encoding="utf-8")) or {}
    answers = (yaml.safe_load(args.answers.read_text(encoding="utf-8")) or {}) if args.answers else {}
    family_cv = yaml.safe_load(args.family_cv.read_text(encoding="utf-8")) or {}
    family = args.family or args.family_cv.stem
    try:
        cv_data = load_cv_data(args.cv_data, tier2_skills=answers.get("tier2_skills") or (), profile=profile)
    except CvDataError as error:
        print(f"Problems: lebenslauf_daten.yaml is not valid: {error}")
        return 1
    selection, notes, problems = selection_from_family(family_cv, cv_data, profile, family=family)
    for note in notes:
        print(f"Note: {note}")
    if problems:
        print("Problems (nothing written):")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    try:
        built = cv_content(cv_data, validate_selection(selection, cv_data), profile)
    except CvBuildError as error:
        print(f"Problems: {error}")
        return 1
    difference = same_cv(family_cv, built)
    if difference:
        print("The CV built from data differs from the family CV (nothing written):")
        print("\n".join(difference))
        return 1
    note = keep_photo(selection, family_cv, args.family_cv, args.out, args.docx or family_docx(args.out, family), family)
    if note:
        print(f"Note: {note}")
    found = fact_check(selection, cv_data, profile, args)
    if found:
        print("Problems (nothing written): the app would refuse this CV for every job")
        for line in found:
            print(f"  - {line}")
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(HEADER + selection_yaml(selection), encoding="utf-8", newline="\n")
    print(f"OK: wrote {args.out}; the CV built from data equals the family CV ({len(built['experience'])} stations)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
