"""Which jobs of the last days are in and which are out under the rule "only hard reasons stop a job" (HQ 14 Dec
afternoon, Farzad's priority A). No model: the list scoring, her settings' rules, the knock-out rules and the chance.

For every package of the last ``--days`` days and every job the search dropped in that time (Stellenarchiv index,
status "dropped"; its ad is read again from its public page, robots.txt respected), it writes one line: in (chance at
or above the floor, no hard reason) or out, with the hard reason in one line. A verdict of the old cheap check (which
also judged general fit) is listed as "old model verdict" and does not count as a hard reason here: the new check
asks only for hard stops.

    python tools/filter_review.py --days 3 [--floor 30] [--no-fetch] [--sample 20]

Writes out/filter_review/report.md and report.json, and the ad text of a sample of the jobs still out to
out/filter_review/ads/ (her folder; git ignores out/).
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import random
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from jobfilter.config import Config  # noqa: E402

# Hard by the rule of 14 Dec: a qualification or profession she lacks and cannot replace, a language level above hers
# that the ad requires, or a wish of hers the ad breaks (format, travel, field sales, level, a profession or field she
# excluded). The list gates below are her own setup's wishes or professions.
HARD_STAGES = {
    "employment_gate": "a job format she did not choose",
    "title_exclusion": "a thesis or student project",
    "seniority_gate": "a level above hers (her setting)",
    "excluded_title_gate": "a profession she excluded in her setup",
    "commercial_role_gate": "a role type she excluded in her setup",
    "technical_support_gate": "a role type she excluded in her setup",
    "pure_it_title_gate": "a role type she excluded in her setup",
    "profession_gate": "requires a profession she does not have",
    "split_gate": "the other side of her field",
    "wrong_profession": "a profession she excluded in her setup",
    "employer_blacklist": "an employer excluded in her setup",
}


def _recent(path: Path, since: float) -> bool:
    try:
        return path.stat().st_mtime >= since
    except OSError:
        return False


def _hard(config, title: str, employer: str, ad: str, location: str, family: str) -> str:
    from jobfilter import fitcheck
    from jobfilter.cvdata import load_cv_data
    try:
        cv = load_cv_data(config.cv_data_path)
    except Exception:  # noqa: BLE001
        cv = {}
    knock = fitcheck.knockout_rule(config, ad)
    knock = "" if knock.startswith("review:") else knock   # a review is visible to her, not a hard reason
    return (fitcheck.rule_skip(config, title, employer, ad, family, cv) or knock
            or fitcheck.distance_rule(config, location))


def judge(config, context, keywords, background, job: dict, floor: int) -> dict:
    """One job: the list band (and its gate), her rules, the chance; in or out with the hard reason."""
    from jobfilter import chance
    from jobfilter.scoring import score_text
    title, ad = str(job.get("title") or ""), str(job.get("full_text") or "")
    result = score_text(title, ad, keywords, dict(config.thresholds), employment_type=str(job.get("employment_type") or ""),
                        employer=str(job.get("employer") or ""), person=background)
    line = {"id": job.get("id"), "title": title, "employer": job.get("employer"), "location": job.get("location"),
            "url": job.get("url"), "band": result.band, "stage": result.drop_stage, "list_reason": result.reason or ""}
    if result.band == "DROP":
        why = HARD_STAGES.get(result.drop_stage or "")
        line.update({"in": False, "hard": f"{why} ({result.drop_stage}: {result.matched_term or result.reason})"
                     if why else "", "soft_drop": "" if why else f"{result.drop_stage}: {result.reason}"})
        if why:
            return line
    rule = _hard(config, title, str(job.get("employer") or ""), ad, str(job.get("location") or ""),
                 str(job.get("primary_cv_family") or result.primary_cv_family or ""))
    found = chance.for_job({**job, "score": result.score}, context) or {}
    score = found.get("score")
    caps = [str(cap.get("reason") or cap.get("kind") or "") for cap in found.get("caps") or [] if isinstance(cap, dict)]
    line.update({"chance": score, "chance_band": found.get("band"), "cap": "; ".join(caps)})
    if rule:
        line.update({"in": False, "hard": rule})
    elif result.band == "DROP":
        line.update({"in": False, "hard": "", "note": "dropped by a list gate that is not a hard reason"})
    elif isinstance(score, (int, float)) and score < floor:
        line.update({"in": False, "hard": "", "note": f"chance {score} below {floor}: {line['cap'] or 'low fit'}"})
    else:
        line["in"] = True
    return line


def packages(config, since: float) -> list[dict]:
    from jobfilter.chance import package_ad
    found = []
    for manifest_path in sorted(Path(config.application_output_dir).glob("*/application.json")):
        folder = manifest_path.parent
        if not (_recent(folder / "stellenanzeige.txt", since) or _recent(manifest_path, since)):
            continue
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        verdict = {}
        try:
            verdict = json.loads((folder / "fit_check.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        found.append({**manifest, "id": manifest.get("application_id"), "full_text": package_ad(folder),
                      "employment_type": manifest.get("employment_format") or "", "old_verdict": verdict,
                      "folder": str(folder)})
    return found


def dropped(config, since: float, fetch: bool) -> list[dict]:
    index = Path(config.jd_archive_dir) / "index.csv"
    try:
        rows = list(csv.DictReader(io.StringIO(index.read_text(encoding="utf-8-sig"))))
    except OSError:
        return []
    cutoff = datetime.fromtimestamp(since)
    rows = [row for row in rows if row.get("status") == "dropped" and row.get("url")
            and str(row.get("archived_at") or "") >= cutoff.isoformat(timespec="seconds")]
    unique = {}
    for row in rows:
        unique.setdefault(row["url"], row)
    jobs = []
    fetcher = None
    if fetch:
        from jobfilter.fetch import Fetcher
        fetcher = Fetcher(config)
    from jobfilter.adapters import adapter_for_url
    for row in unique.values():
        job = {"id": row.get("application_id") or row["url"][-24:], "title": row.get("title"),
               "employer": row.get("employer"), "url": row["url"], "location": row.get("location") or "",
               "drop_reason": row.get("reason"), "full_text": ""}
        if fetcher is not None:
            try:
                adapter = adapter_for_url(row["url"])
                ad = adapter.parse_detail(fetcher.get(row["url"]).text, row["url"])
                job.update({"full_text": ad.full_text, "location": ad.location or job["location"],
                            "employment_type": ad.employment_type, "title": ad.title or job["title"],
                            "employer": ad.employer or job["employer"]})
            except Exception as error:  # noqa: BLE001 - an ad gone offline stays listed as unread
                job["read_problem"] = f"{type(error).__name__}: {str(error)[:120]}"
        jobs.append(job)
    return jobs


def ad_file_name(job_id: object) -> str:
    """A file name for one ad: an id of the Arbeitsagentur ("il/12688-REG-...") holds a slash."""
    import re
    return (re.sub(r"[^\w.-]+", "_", str(job_id or "job")).strip("._") or "job")[:90] + ".txt"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    parser.add_argument("--days", type=int, default=3)
    parser.add_argument("--floor", type=int)
    parser.add_argument("--no-fetch", action="store_true", help="do not read the dropped jobs' ads again")
    parser.add_argument("--sample", type=int, default=20)
    args = parser.parse_args(argv)
    config = Config.load(args.config)
    floor = int(args.floor if args.floor is not None else getattr(config, "daily_min_chance", 30) or 30)
    since = time.time() - args.days * 86400
    from jobfilter import chance
    from jobfilter.fitgate import background_from_config
    from jobfilter.scoring import load_keywords
    context, keywords, background = chance.context(config), load_keywords(config.keywords_path), background_from_config(config)
    out = Path(config.output_dir) / "filter_review"
    (out / "ads").mkdir(parents=True, exist_ok=True)
    lines = []
    for source, jobs in (("package", packages(config, since)), ("dropped", dropped(config, since, not args.no_fetch))):
        for job in jobs:
            if not str(job.get("full_text") or "").strip():
                lines.append({"source": source, "id": job.get("id"), "title": job.get("title"), "url": job.get("url"),
                              "in": None, "hard": "", "note": job.get("read_problem") or "no ad text"})
                continue
            line = judge(config, context, keywords, background, job, floor)
            old = job.get("old_verdict") or {}
            if old.get("skip"):
                line["old_model_verdict"] = str(old.get("knockout") or old.get("reason") or "")[:200]
            line.update({"source": source, "drop_reason_then": job.get("drop_reason") or ""})
            lines.append(line)
            if line.get("in") is False:
                (out / "ads" / ad_file_name(line['id'])).write_text(
                    f"{line['title']} | {job.get('employer')} | {job.get('location')}\n{job.get('url')}\n"
                    f"OUT: {line.get('hard') or line.get('note')}\n\n{job['full_text']}", encoding="utf-8")
    still_out = [line for line in lines if line.get("in") is False]
    random.Random(14).shuffle(sample := list(still_out))
    summary = {"time": datetime.now().isoformat(timespec="seconds"), "days": args.days, "floor": floor,
               "packages": sum(1 for line in lines if line["source"] == "package"),
               "dropped": sum(1 for line in lines if line["source"] == "dropped"),
               "in": sum(1 for line in lines if line.get("in")), "out": len(still_out),
               "unread": sum(1 for line in lines if line.get("in") is None),
               "out_hard": sum(1 for line in still_out if line.get("hard")),
               "out_low_chance": sum(1 for line in still_out if not line.get("hard")),
               "sample": [line["id"] for line in sample[:args.sample]]}
    (out / "report.json").write_text(json.dumps({"summary": summary, "jobs": lines}, ensure_ascii=False, indent=1,
                                                default=str), encoding="utf-8")
    text = [f"# Filter review ({summary['time']}, last {args.days} days, chance floor {floor})", "",
            f"Packages {summary['packages']}, dropped by the search {summary['dropped']}: in {summary['in']}, "
            f"out {summary['out']} (hard reason {summary['out_hard']}, below the floor {summary['out_low_chance']}), "
            f"unread {summary['unread']}.", "", "## Still out", ""]
    for line in still_out:
        text.append(f"- {line['id']} {line['title']} ({line.get('employer')}): {line.get('hard') or line.get('note')}"
                    + (f"; old model verdict: {line['old_model_verdict']}" if line.get("old_model_verdict") else ""))
    (out / "report.md").write_text("\n".join(text) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
