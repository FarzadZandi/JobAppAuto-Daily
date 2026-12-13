"""Build an ATS-safe German CV (DOCX) and a plain-text twin from a CV YAML file (templates/cv_content.schema.yaml).

Layout: A4, 2 cm margins, Calibri, one column, contact data in the body (not in header or footer), standard
German headings, real list bullets, dates right-aligned with a tab stop. No layout tables, text boxes or images
(an optional photo is the only image). Option --pdf converts with LibreOffice when available and prints the
page count (target: two pages).

Usage: python tools/build_cv_docx.py CV_YAML OUTPUT_DOCX [--pdf]
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jobfilter.cvbuild import HEADINGS, render_docx  # noqa: E402,F401  (the renderer the app uses too)


def build(source: Path, output: Path) -> list[str]:
    """Render one CV YAML (templates/cv_content.schema.yaml) to DOCX and its .txt twin."""
    data = yaml.safe_load(source.read_text(encoding="utf-8")) or {}
    return render_docx(data, output, source.parent)


def to_pdf(docx: Path) -> int | None:
    try:
        from jobfilter.osutil import soffice_path
        office = soffice_path()
    except ImportError:
        office = shutil.which("soffice")
    if not office:
        print("LibreOffice not found: open the DOCX in Word and check that it fits on two pages.")
        return None
    with tempfile.TemporaryDirectory() as scratch:
        subprocess.run([office, "--headless", "--convert-to", "pdf", "--outdir", scratch, str(docx)],
                       check=True, capture_output=True, timeout=180)
        produced = Path(scratch) / (docx.stem + ".pdf")
        target = docx.with_suffix(".pdf")
        shutil.move(str(produced), target)
    from pypdf import PdfReader
    pages = len(PdfReader(str(target)).pages)
    print(f"PDF: {target} ({pages} page(s))")
    return pages


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--pdf", action="store_true")
    args = parser.parse_args(argv)
    lines = build(args.source, args.output)
    words = sum(len(line.split()) for line in lines)
    print(f"Wrote {args.output} ({words} words; at most about 950, a short history stays short)")
    if args.pdf:
        pages = to_pdf(args.output)
        if pages and pages > 2:
            print("More than two pages: shorten low-relevance bullets (guide/06).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
