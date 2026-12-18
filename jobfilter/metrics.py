"""Small append-only usage and timing logs used by the local app."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Mapping


def append_jsonl(path: str | Path, record: Mapping[str, object]) -> None:
    from .safeio import append_jsonl as safe_append
    safe_append(path, record)


def usage_record(
    answer: Mapping[str, object], *, purpose: str, jobs: int, model: str,
    fields: int | None = None, chars_out: int = 0,
) -> dict[str, object]:
    usage = answer.get("usage") if isinstance(answer.get("usage"), dict) else {}
    result: dict[str, object] = {
        "time": datetime.now().astimezone().isoformat(timespec="seconds"),
        "purpose": purpose, "jobs": max(0, int(jobs)), "model": model,
        "fields": max(0, int(jobs if fields is None else fields)),
        "chars_out": max(0, int(chars_out)),
    }
    for key in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"):
        result[key] = int(usage.get(key) or answer.get(key) or 0)
    for key in ("total_cost_usd", "duration_ms"):
        value = answer.get(key)
        if value is not None:
            result[key] = float(value)
    # Counts that explain a high token number: how many turns the command line took for one request.
    if answer.get("num_turns") is not None:
        result["num_turns"] = int(answer.get("num_turns") or 0)
    return result


def usage_summary(path: str | Path) -> dict[str, object]:
    """The app's token line (rewritten 2026-12-18: it counted only the old request log, 3,251 per letter and 0 per
    form while one application took about 20,000 to write and 50,000 to fill). It reads the three logs next to
    ``path``: usage.jsonl (older short requests), writer_usage.jsonl (one Claude Code session per job, every attempt)
    and form_usage.jsonl (the form sessions). Tokens are new tokens: input, cache writes and output; cache reads are
    counted apart because they cost about a tenth. Per application: all writing sessions of one job summed, then the
    mean over the jobs; the same for forms."""
    folder = Path(path).parent
    now = datetime.now().astimezone()
    today, week = now.date(), now - timedelta(days=7)
    totals = {"today_tokens": 0, "week_tokens": 0, "today_cache_reads": 0, "week_cache_reads": 0}
    writing: dict[str, dict[str, float]] = {}
    filling: dict[str, dict[str, float]] = {}

    def rows(name: str):
        try:
            lines = (folder / name).read_text(encoding="utf-8").splitlines()
        except OSError:
            return
        for line in lines:
            try:
                row = json.loads(line)
                when = datetime.fromisoformat(str(row.get("time")))
            except (ValueError, TypeError):
                continue
            if when.tzinfo is None:
                when = when.astimezone()
            yield row, when

    def count(when, new: int, reads: int) -> None:
        if when.date() == today:
            totals["today_tokens"] += new
            totals["today_cache_reads"] += reads
        if when >= week:
            totals["week_tokens"] += new
            totals["week_cache_reads"] += reads

    for row, when in rows("usage.jsonl"):
        new = sum(int(row.get(key) or 0) for key in ("input_tokens", "output_tokens", "cache_creation_input_tokens"))
        count(when, new, int(row.get("cache_read_input_tokens") or 0))
    for row, when in rows("writer_usage.jsonl"):
        usage = row.get("usage") if isinstance(row.get("usage"), dict) else {}
        new = sum(int(usage.get(key) or 0) for key in ("input_tokens", "output_tokens", "cache_creation_input_tokens"))
        reads = int(usage.get("cache_read_input_tokens") or 0)
        count(when, new, reads)
        job = writing.setdefault(str(row.get("application_id") or "?"), {"tokens": 0, "reads": 0, "usd": 0.0})
        job["tokens"] += new
        job["reads"] += reads
        job["usd"] += float(row.get("cost_usd") or 0)
    for row, when in rows("form_usage.jsonl"):
        new, reads = int(row.get("tokens") or 0), int(row.get("cache_reads") or 0)
        count(when, new, reads)
        job = filling.setdefault(str(row.get("application_id") or "?"), {"tokens": 0, "reads": 0, "runs": 0})
        job["tokens"] += new
        job["reads"] += reads
        job["runs"] += 1

    def mean(jobs: Mapping[str, Mapping[str, float]], key: str) -> int:
        return round(sum(job[key] for job in jobs.values()) / len(jobs)) if jobs else 0

    return {**totals,
            "per_letter": mean(writing, "tokens"), "per_letter_cache_reads": mean(writing, "reads"),
            "per_letter_usd": round(sum(job["usd"] for job in writing.values()) / len(writing), 3) if writing else 0,
            "letters": len(writing),
            # Forms per run: a job filled again (after a fix, a lost upload) is one more run, not a dearer form.
            "per_form": round(sum(job["tokens"] for job in filling.values()) / max(1, sum(job["runs"] for job in filling.values()))),
            "forms": int(sum(job["runs"] for job in filling.values()))}
