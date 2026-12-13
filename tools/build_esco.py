"""Build the app's small ESCO table from the official ESCO CSV files (ATS Match chat, 2026-12-05).

    python tools/build_esco.py --de imports/esco/ESCO-dataset-v1.2.1-classification-de-csv.zip \
                               --en imports/esco/ESCO-dataset-v1.2.1-classification-en-csv.zip

Each argument is the downloaded ZIP (ESCO portal: Classification, CSV, one language) or its skills_<lang>.csv. The
table keeps only what the keyword matcher needs: for each released skill or knowledge concept its id (the last part
of the concept URI), its kind (skill, knowledge, or soft for transversal skills) and its preferred and alternative
labels in German and English, joined by the concept URI. Output: jobfilter/data/esco_skills.tsv.gz (tab separated,
alternative labels joined with "|"), with the ESCO version and the attribution in its first lines.

ESCO is published by the European Commission under CC BY 4.0; THIRD_PARTY_NOTICES.md names the version and the
attribution. No network: the files are read from disk. The downloads themselves stay outside git (imports/, *.zip).
"""
from __future__ import annotations

import argparse
import csv
import gzip
import io
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "jobfilter" / "data" / "esco_skills.tsv.gz"
ATTRIBUTION = ("ESCO classification, European Commission, CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/); "
               "selected columns (concept id, kind, preferred and alternative labels in German and English), "
               "joined by concept URI by tools/build_esco.py")
MAX_WORDS = 6
MAX_CHARS = 60


def _rows(path: Path, language: str) -> list[dict[str, str]]:
    if path.suffix.casefold() == ".zip":
        with zipfile.ZipFile(path) as archive:
            names = [name for name in archive.namelist()
                     if re.search(rf"(?:^|/)skills_{language}\.csv$", name, re.IGNORECASE)]
            if not names:
                raise SystemExit(f"{path.name}: no skills_{language}.csv inside (is this the {language} download?)")
            text = archive.read(names[0]).decode("utf-8-sig")
    else:
        text = path.read_text(encoding="utf-8-sig")
    return list(csv.DictReader(io.StringIO(text)))


def _labels(value: str) -> list[str]:
    out = []
    for label in re.split(r"[\n|]", value or ""):
        label = " ".join(label.split())
        if label and len(label) <= MAX_CHARS and len(label.split()) <= MAX_WORDS and "\t" not in label:
            out.append(label)
    return list(dict.fromkeys(out))


def build(german: Path, english: Path, target: Path = TARGET, version: str = "") -> dict[str, int]:
    concepts: dict[str, dict[str, object]] = {}
    for language, path in (("de", german), ("en", english)):
        for row in _rows(path, language):
            uri = (row.get("conceptUri") or "").strip()
            if not uri or (row.get("status") or "released").strip() != "released":
                continue
            kind = "knowledge" if (row.get("skillType") or "").strip() == "knowledge" else "skill"
            if (row.get("reuseLevel") or "").strip() == "transversal":
                kind = "soft"
            entry = concepts.setdefault(uri, {"kind": kind, "de": "", "en": "", "de_alt": [], "en_alt": []})
            preferred = _labels(row.get("preferredLabel") or "")
            entry[language] = preferred[0] if preferred else ""
            entry[f"{language}_alt"] = [label for label in _labels(row.get("altLabels") or "")
                                        if label != entry[language]]
    if not version:
        match = re.search(r"v\d+(?:\.\d+)+", f"{german.name} {english.name}")
        version = match.group(0) if match else "unknown"
    target.parent.mkdir(parents=True, exist_ok=True)
    kept = 0
    with gzip.open(target, "wt", encoding="utf-8", newline="\n", compresslevel=9) as handle:
        handle.write(f"# {ATTRIBUTION}\n# version: ESCO {version}\n")
        handle.write("id\tkind\tde\ten\tde_alt\ten_alt\n")
        for uri in sorted(concepts):
            entry = concepts[uri]
            if not entry["de"] and not entry["en"]:
                continue
            concept_id = uri.rstrip("/").rsplit("/", 1)[-1]
            handle.write("\t".join([concept_id, str(entry["kind"]), str(entry["de"]), str(entry["en"]),
                                    "|".join(entry["de_alt"]), "|".join(entry["en_alt"])]) + "\n")
            kept += 1
    return {"concepts": kept, "bytes": target.stat().st_size}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--de", required=True, type=Path, help="German download (ZIP) or skills_de.csv")
    parser.add_argument("--en", required=True, type=Path, help="English download (ZIP) or skills_en.csv")
    parser.add_argument("--version", default="", help="ESCO version, e.g. v1.2.1 (read from the file name if left out)")
    parser.add_argument("--out", type=Path, default=TARGET)
    args = parser.parse_args(argv)
    for path in (args.de, args.en):
        if not path.is_file():
            parser.error(f"not found: {path}")
    result = build(args.de, args.en, args.out, args.version)
    print(f"{result['concepts']} concepts, {result['bytes'] / 1e6:.2f} MB: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
