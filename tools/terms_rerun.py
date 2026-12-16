"""Terms before and after (HQ 14 Dec afternoon, B.7): for each job, the requirement table's terms she has, in the CV,
in the letter (must-haves), and missing although she has them, for the letter and CV as they are, then writer B again
(with the table and up to two repair passes), then the same numbers. One Sonnet session per job (and its passes).

    python tools/terms_rerun.py <id> [<id> ...]
Writes out/terms_review.md and .json (her folder; git ignores out/).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from jobfilter import agentwriter, quality, reqtable  # noqa: E402
from jobfilter.config import Config  # noqa: E402
import cv_rerun  # noqa: E402


def numbers(folder: Path, config, table) -> dict:
    manifest = cv_rerun._manifest(folder)
    cv = cv_rerun._cv_file(folder, manifest)
    lines = quality._docx_lines(cv) if cv else []
    letter = agentwriter.current_letter(folder)
    return {**quality.term_counts(table, lines, letter), "coverage": quality.coverage(table, lines, letter)}


def main(ids: list[str]) -> int:
    config = Config.load(str(ROOT / "config.yaml"))
    report = ROOT / "out" / "cv_review" / "report.md"
    rows = []
    for application_id in ids:
        folder = cv_rerun._package(config, application_id)
        table = reqtable.build(folder, config)
        before = numbers(folder, config, table)
        print(f"{application_id}: before {before}", flush=True)
        result = cv_rerun.rerun(config, application_id, report)
        after = numbers(folder, config, table)
        record = quality._json(folder / "quality.json") or {}
        repair = record.get("repair") or {}
        rows.append({"id": application_id, "title": result.get("title"), "error": result.get("error"),
                     "before": before, "after": after, "needs_her": record.get("needs_her") or [],
                     "line": record.get("line"), "passes": repair.get("passes") or (1 if repair.get("tokens") else 0),
                     "tokens": result.get("tokens"), "repair_tokens": repair.get("tokens")})
        print(f"{application_id}: after {after}", flush=True)
    out = ROOT / "out" / "terms_review.json"
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    lines = ["# Terms before and after", "", "| Job | Classes (doc/conf/transf/infer/unknown) | Hers | CV by meaning "
             "before / after | CV exact wording before / after | Must-haves in letter before / after | Gap sentences "
             "before / after | Without a basis before / after | Needs her | Passes | Tokens |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for row in rows:
        b, a = row["before"], row["after"]
        c = a["classes"]
        lines.append(f"| {row['id']} | {c.get('documented', 0)}/{c.get('confirmed', 0)}/{c.get('transferable', 0)}/"
                     f"{c.get('inferred', 0)}/{c.get('unknown', 0)} | {a['has']} | {b['in_cv']} / {a['in_cv']} | "
                     f"{b['in_cv_exact']} / {a['in_cv_exact']} | {b['musts_in_letter']} / {a['musts_in_letter']} of "
                     f"{a['musts_has']} | {b['gap_sentences']} / {a['gap_sentences']} | {len(b['without_basis'])} / "
                     f"{len(a['without_basis'])} | {', '.join(row['needs_her'][:3]) or '-'} | {row['passes']} | "
                     f"{(row['tokens'] or 0) + int(row.get('repair_tokens') or 0)} |")
    lines += ["", "Coverage, before -> after (HQ 15:20: her terms, all of the ad's terms, must-haves; CV and letter apart):", ""]
    for row in rows:
        lines.append(f"- {row['id']}: before {quality.coverage_line(row['before']['coverage'])}; "
                     f"after {quality.coverage_line(row['after']['coverage'])}")
    (ROOT / "out" / "terms_review.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
