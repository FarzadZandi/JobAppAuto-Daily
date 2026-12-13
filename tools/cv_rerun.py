"""Write the letter and the CV of prepared jobs again with writer B, and compare the CV before and after.

HQ's CV review (2026-12-13): the CV in the ad's words. For each job id given, this tool
1. keeps the current CV (its text lines and PDF) in out/cv_review/<id>/before/,
2. runs one writer B session (Sonnet, her own Claude Code sign-in), as "Write again" does in the app,
3. converts the new letter and CV to PDF under the package's usual names,
4. builds the quality record and counts, with the new session's requirement list, how many of the ad's terms
   she has are in the CV before and after.
Nothing is opened, filled or sent. The report is out/cv_review/report.md (her folder; git ignores out/).

    python tools/cv_rerun.py 2676fc4d3832 1a6c12c6f1c2
"""
from __future__ import annotations

import json
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from jobfilter import agentwriter, quality  # noqa: E402
from jobfilter.config import Config  # noqa: E402


def _package(config, application_id: str) -> Path:
    found = sorted(Path(config.application_output_dir).glob(f"{application_id}_*"))
    if not found:
        raise SystemExit(f"No package for {application_id}")
    return found[0]


def _manifest(folder: Path) -> dict:
    return json.loads((folder / "application.json").read_text(encoding="utf-8-sig"))


def _cv_file(folder: Path, manifest: dict) -> Path | None:
    name = str(manifest.get("selected_cv") or "")
    path = folder / name if name else None
    if path and path.is_file():
        return path
    found = sorted(folder.glob("Lebenslauf*.docx"))
    return found[0] if found else None


def _pdf_pages(path: Path) -> int:
    try:
        from pypdf import PdfReader
        return len(PdfReader(str(path)).pages)
    except Exception:  # noqa: BLE001 - the count is only reported
        return 0


def _tokens(record: dict) -> dict:
    usage = record.get("usage") or {}
    first = (record.get("first_try") or {}).get("usage") or {}
    total = sum(int(part.get(key) or 0) for part in (usage, first)
                for key in ("input_tokens", "output_tokens", "cache_creation_input_tokens"))
    return {"tokens": total, "cache_reads": int(usage.get("cache_read_input_tokens") or 0)
            + int(first.get("cache_read_input_tokens") or 0), "seconds": record.get("seconds"),
            "model": record.get("model"), "sessions": 2 if record.get("first_try") else 1}


def rerun(config, application_id: str, report: Path) -> dict:
    folder = _package(config, application_id)
    manifest = _manifest(folder)
    keep = report.parent / application_id / "before"
    keep.mkdir(parents=True, exist_ok=True)
    before_cv = _cv_file(folder, manifest)
    before_lines = quality._docx_lines(before_cv) if before_cv else []
    if before_cv:
        shutil.copy2(before_cv, keep / before_cv.name)
    for pdf in folder.glob("Lebenslauf*.pdf"):
        shutil.copy2(pdf, keep / pdf.name)
    (keep / "cv.txt").write_text("\n".join(before_lines), encoding="utf-8")
    old = quality._json(folder / "quality.json") or {}

    started = time.perf_counter()
    try:
        result = agentwriter.write(folder, config, manifest)
    except agentwriter.WriterProblem as problem:
        return {"id": application_id, "error": f"{problem.kind}: {problem}", "before_lines": before_lines}
    manifest = _manifest(folder)
    manifest["cover_letter"] = result["cover_letter"]
    if result.get("cv_file"):
        manifest["selected_cv"] = result["cv_file"]
    manifest["letter_writer"] = "agent"
    (folder / "application.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    def pdf_name(prefix: str) -> Path:
        found = sorted(folder.glob(f"{prefix}*.pdf"))   # the package's own PDF name, as the export made it
        return found[0] if found else folder / f"{prefix}.pdf"
    cv_docx = folder / str(result.get("cv_file") or "")
    letter_docx = folder / str(result["cover_letter"])
    cv_pdf = pdf_name("Lebenslauf")
    pairs = [(letter_docx, pdf_name("Anschreiben"))]
    if cv_docx.is_file():
        pairs.append((cv_docx, cv_pdf))
    from jobfilter.officepdf import convert_to_pdf
    engine = convert_to_pdf(pairs, engine=str(getattr(config, "pdf_engine", "auto") or "auto"))
    seconds = round(time.perf_counter() - started)

    record = quality.build(folder, config)
    out = Path(result["out"])
    requirements = [item for item in (quality._json(out / "keywords.json") or {}).get("requirements") or []
                    if isinstance(item, dict)]
    has = [item for item in requirements if str(item.get("status") or "") in {"she has it", "partly"}]
    after_lines = quality._docx_lines(cv_docx) if cv_docx.is_file() else []
    before_terms = quality.cv_terms(has, before_lines)
    after_terms = quality.cv_terms(has, after_lines)
    applied = quality._json(out / "cv_applied.json") or {}
    trace = applied.get("trace") or []
    checks = (record or {}).get("checks") or {}
    return {
        "id": application_id, "title": manifest.get("title"), "employer": manifest.get("employer"),
        "seconds": seconds, "pdf_engine": engine, **_tokens(result.get("run") or {}),
        "before_lines": before_lines, "after_lines": after_lines,
        "terms": [str(item.get("term")) for item in has],
        "before_in_cv": sum(before_terms.values()), "after_in_cv": sum(after_terms.values()),
        "missing_after": [term for term, ok in after_terms.items() if not ok],
        "lacks": [str(item.get("term")) for item in requirements if str(item.get("status") or "") == "missing"],
        "trace_ok": sum(1 for item in trace if not item.get("problems")),
        "trace_failed": [item for item in trace if item.get("problems")],
        "pages": applied.get("pages") or {}, "pdf_pages": _pdf_pages(cv_pdf),
        "checks": {name: {"ok": value.get("ok"), "detail": value.get("detail")} for name, value in checks.items()},
        "old_keywords_used": (old.get("checks") or {}).get("keywords_used"),
    }


def main(ids: list[str]) -> int:
    config = Config.load(str(ROOT / "config.yaml"))
    report = ROOT / "out" / "cv_review" / "report.md"
    report.parent.mkdir(parents=True, exist_ok=True)
    results = []
    for application_id in ids:
        print(f"Writing {application_id} again (one to three minutes) ...", flush=True)
        try:
            results.append(rerun(config, application_id, report))
        except Exception as error:  # noqa: BLE001 - the next job still runs, the report says what failed
            results.append({"id": application_id, "error": f"{type(error).__name__}: {error}"})
        print("  " + (results[-1].get("error") or f"{results[-1]['after_in_cv']} of {len(results[-1]['terms'])} "
                      f"terms in the CV (before {results[-1]['before_in_cv']})"), flush=True)
    (report.parent / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# CV review rerun", ""]
    for item in results:
        lines += [f"## {item['id']} {item.get('title', '')}", ""]
        if item.get("error"):
            lines += [f"Failed: {item['error']}", ""]
            continue
        lines += [f"- Terms she has: {len(item['terms'])}; in the CV before {item['before_in_cv']}, after "
                  f"{item['after_in_cv']}; not in the CV: {', '.join(item['missing_after']) or 'none'}",
                  f"- Tokens {item['tokens']} ({item['sessions']} session(s)), {item['seconds']} s, PDF {item['pdf_engine']}",
                  f"- CV pages {item['pdf_pages']}; traced statements {item['trace_ok']}, failed {len(item['trace_failed'])}",
                  "", "### Before", "", *item["before_lines"], "", "### After", "", *item["after_lines"], ""]
    report.write_text("\n".join(lines), encoding="utf-8")
    print(f"Report: {report}")
    return 0 if all(not item.get("error") for item in results) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:] or ["2676fc4d3832", "1a6c12c6f1c2"]))
