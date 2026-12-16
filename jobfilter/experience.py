"""Years of experience, computed once (HQ 15 Dec, item 9; Codex review 4, findings 1, 2 and 4).

Writer B wrote "15 Jahre Berufserfahrung" in 8 of 10 letters: the stations were added up although they overlap, and
the sum was rounded to half years, possibly upwards. Here every calendar month counts once (the span from the first
start to the last end, without double counting and minus the gaps), nothing after today counts, and years are
rounded DOWN to half years, so a number is never more than her dates show.

Incomplete dates are handled explicitly and reported in ``warnings``:
- a start with a year only counts from December of that year, an end with a year only up to January (fewer months,
  never more);
- an end without "current" and without a date counts no months after the start month;
- an end before the start counts nothing;
- an end in the future counts up to today.
"""
from __future__ import annotations

import math
import re
from datetime import date
from typing import Any, Iterable, Mapping


def _parse(value: object, *, is_start: bool) -> tuple[tuple[int, int] | None, str]:
    text = str(value or "").strip()
    if not text:
        return None, "missing"
    found = re.match(r"^(\d{1,2})\s*[./-]\s*(\d{4})$", text) or re.match(r"^(\d{4})\s*[./-]\s*(\d{1,2})$", text)
    if found:
        first, second = int(found.group(1)), int(found.group(2))
        year, month = (second, first) if first <= 12 and second > 31 else (first, second)
        return (year, month), ""
    found = re.match(r"^(\d{4})$", text)
    if found:
        return ((int(found.group(1)), 12) if is_start else (int(found.group(1)), 1)), "year only"
    return None, "unreadable"


def months_of(entry: Mapping[str, Any], today: date) -> tuple[set[tuple[int, int]], list[str]]:
    """The calendar months of one station or study period, and what was incomplete about its dates."""
    warnings: list[str] = []
    name = str(entry.get("id") or entry.get("employer") or entry.get("title") or "?")
    start, why = _parse(entry.get("start"), is_start=True)
    if start is None:
        return set(), [f"{name}: start {why}; no months counted"]
    if why:
        warnings.append(f"{name}: start {why}, counted from December")
    now = (today.year, today.month)
    if entry.get("current"):
        end = now
    else:
        end, why = _parse(entry.get("end"), is_start=False)
        if end is None:
            warnings.append(f"{name}: end {why} and not marked current; only the start month counted")
            end = start
        elif why:
            warnings.append(f"{name}: end {why}, counted up to January")
    if end > now:
        warnings.append(f"{name}: end in the future; counted up to today")
        end = now
    if end < start:
        return set(), warnings + [f"{name}: end before start; no months counted"]
    months, (year, month) = set(), start
    while (year, month) <= end:
        months.add((year, month))
        month += 1
        if month > 12:
            month, year = 1, year + 1
    return months, warnings


def half_years_down(months: int) -> float:
    """Years rounded down to half years: 171 months are 14.0 years, never 14.5 or 15."""
    return math.floor(months / 6) / 2


def experience(work: Iterable[Mapping[str, Any]], today: date) -> dict[str, Any]:
    """Total experience over the union of her stations' months, and each station on its own."""
    union: set[tuple[int, int]] = set()
    stations, warnings, summed = [], [], 0
    for item in work or []:
        if not isinstance(item, Mapping):
            continue
        months, notes = months_of(item, today)
        warnings += notes
        union |= months
        summed += len(months)
        stations.append({"station": str(item.get("id") or ""), "employer": str(item.get("employer") or ""),
                         "months": len(months), "years": half_years_down(len(months))})
    return {"total": half_years_down(len(union)), "months": len(union), "months_summed": summed,
            "overlap_months": summed - len(union), "stations": stations, "warnings": warnings,
            "note": "total = distinct calendar months of all stations (overlaps once, gaps not counted), rounded "
                    "down to half years; this is all work together, not years in one field"}
