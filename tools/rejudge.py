"""Re-judge the packages of one daily run with the current check (HQ Monday test 14 Dec, "Test and report").

For every package of the run file: the old verdict (the run's list and its fit_check.json) and the new one.
--rules-only (default): her settings and the rules in code only, no model and no tokens; a stored model verdict is
re-read through the quote check where it carries a quote, and listed as "model check needed" where the new check
would ask again (every model verdict made under the old rules). --haiku: the full check, one Haiku request per
package whose verdict is out of date (tokens).

    python tools/rejudge.py out/daily/run_20261214-141444.json [--haiku] [--out out/rejudge]
Writes out/rejudge/report.md and report.json (git ignores out/).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _old_lists(run: dict[str, Any]) -> dict[str, tuple[str, str]]:
    found = {}
    for name in ("ready", "for_her", "failed", "sent", "next", "not_today"):
        for item in run.get(name) or []:
            found[str(item.get("id"))] = (name, str(item.get("why") or ""))
    return found


def judge(run_file: Path, *, haiku: bool = False) -> list[dict[str, Any]]:
    from jobfilter import fitcheck
    from jobfilter.agentwriter import ad_text
    from jobfilter.config import Config
    from jobfilter.daily import _package_dirs
    config = Config.load(ROOT / "config.yaml")
    run = json.loads(Path(run_file).read_text(encoding="utf-8"))
    lists = _old_lists(run)
    dirs = _package_dirs(ROOT)
    rows = []
    for application_id in run.get("jobs") or []:
        folder = dirs.get(application_id)
        if folder is None:
            rows.append({"id": application_id, "old": lists.get(application_id, ("", ""))[0], "new": "package gone"})
            continue
        manifest = json.loads((folder / "application.json").read_text(encoding="utf-8-sig"))
        earlier = {}
        try:
            earlier = json.loads((folder / "fit_check.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        old_list, old_why = lists.get(application_id, ("unlisted", ""))
        old = "out" if earlier.get("skip") else "in"
        old_reason = str(earlier.get("knockout") or earlier.get("reason") or "")[:160]
        text, _ = ad_text(folder)
        cv = fitcheck._yaml(Path(config.cv_data_path))
        rule = fitcheck.rule_skip(config, str(manifest.get("title") or ""), str(manifest.get("employer") or ""), text,
                                  str(manifest.get("primary_cv_family") or ""), cv) \
            or fitcheck.knockout_rule(config, text) or fitcheck.distance_rule(config, str(manifest.get("location") or ""))
        if haiku:
            verdict = fitcheck.check(folder, config)
            # HQ 15 Dec, item 10: PASS (in), REVIEW (visible, waits for her) and STOP (out)
            decision = str(verdict.get("decision") or ("stop" if verdict.get("skip") else "pass"))
            new = {"stop": "out", "review": "review", "pass": "in"}.get(decision, "in")
            new_reason, how = str(verdict.get("knockout") or verdict.get("reason") or ""), verdict.get("by")
            if verdict.get("overruled"):
                new_reason = f"model stop overruled: {verdict['overruled']}"
        elif rule:
            new, new_reason, how = ("review" if rule.startswith("review:") else "out"), rule, "rule"
        elif earlier.get("by") == "haiku" and (earlier.get("knockout") or earlier.get("skip")):
            quote = str(earlier.get("quote") or "")
            if quote:
                held, why = fitcheck.quote_holds(text, quote, str(earlier.get("knockout")))
                new, new_reason, how = ("out", old_reason, "stored model verdict") if held else ("in", why, "quote check")
            else:
                new, new_reason, how = "?", "model check needed (the stored stop has no quote)", "pending"
        elif earlier.get("by") == "rule" and earlier.get("skip"):
            new, new_reason, how = "in", "the old rule no longer applies", "rule"
        elif earlier.get("by") not in {"haiku", "writer", "rule"} or earlier.get("key") != fitcheck.verdict_key(
                text, str(manifest.get("title") or ""), str(manifest.get("employer") or ""), fitcheck.profile_summary(config)):
            new, new_reason, how = "?", "model check needed (no verdict under the current check)", "pending"
        else:
            new, new_reason, how = old, "unchanged" if old == "in" else old_reason, "unchanged"
        rows.append({"id": application_id, "employer": manifest.get("employer"), "title": manifest.get("title"),
                     "chance": (manifest.get("chance") or {}).get("score") if isinstance(manifest.get("chance"), dict)
                     else manifest.get("chance"), "old_list": old_list, "old": old, "old_reason": old_reason,
                     "new": new, "new_reason": new_reason[:200], "by": how})
    return rows


def markdown(rows: list[dict[str, Any]], run_file: Path, haiku: bool) -> str:
    changed = [row for row in rows if row.get("new") != row.get("old")]
    lines = [f"# Re-judge of {Path(run_file).name} ({'full check' if haiku else 'rules only, no model'})", "",
             f"{len(rows)} packages; {len(changed)} changed; "
             f"{sum(1 for row in rows if row.get('new') == '?')} need the model check; "
             f"now in {sum(row.get('new') == 'in' for row in rows)}, review {sum(row.get('new') == 'review' for row in rows)}, "
             f"out {sum(row.get('new') == 'out' for row in rows)}.", "",
             "| Job | Chance | Old list | Old | New | Why (new) |", "|---|---|---|---|---|---|"]
    for row in sorted(rows, key=lambda item: (item.get("new") == item.get("old"), str(item.get("id")))):
        lines.append(f"| {row.get('id')} {row.get('employer') or ''}: {row.get('title') or ''} | {row.get('chance')} | "
                     f"{row.get('old_list')} | {row.get('old')} | {row.get('new')} | {row.get('new_reason')} |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("run_file", type=Path)
    parser.add_argument("--haiku", action="store_true")
    parser.add_argument("--out", type=Path, default=ROOT / "out" / "rejudge")
    args = parser.parse_args(argv)
    rows = judge(args.run_file, haiku=args.haiku)
    args.out.mkdir(parents=True, exist_ok=True)
    name = "report_haiku" if args.haiku else "report"
    (args.out / f"{name}.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    (args.out / f"{name}.md").write_text(markdown(rows, args.run_file, args.haiku), encoding="utf-8")
    print(json.dumps({"packages": len(rows), "changed": sum(1 for row in rows if row.get("new") != row.get("old"))}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
