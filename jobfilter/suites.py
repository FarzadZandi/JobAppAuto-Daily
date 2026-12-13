"""Tool suites (Setup for anyone, 2026-12-11): a suite is backed when its parts are.

"MS Office" in a CV line rests on the person's facts for Excel, PowerPoint and Word; the CV build must not refuse it
as "a tool that is not in the facts". A suite counts as backed when at least two of its parts are applied facts of
the person (a skill of the CV data, a tool of the answer bank, a confirmed T1 entry of the ledger) and none of its
parts is basic knowledge only (Grundkenntnisse): then the suite would claim more than the parts do.

The rule sits beside the evidence checker (jobfilter/evidence.py is not changed here): ``extra_lines`` gives the
backed suites as text the checker treats as already checked (``evidence.facts(extra=...)``), the way it treats the
family CV. Rules and data only: no model, no network.
"""
from __future__ import annotations

import re
from typing import Any, Iterable, Mapping

from .germantext import fold

# (name, other spellings, parts)
SUITES: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...] = (
    # Spellings with a version number ("Office 365") are left out: their number would become a fact of its own.
    ("MS Office", ("Microsoft Office", "MS-Office", "Office-Paket"),
     ("Excel", "PowerPoint", "Word", "Outlook", "Access", "OneNote")),
    ("Google Workspace", ("G Suite", "Google Suite"),
     ("Google Docs", "Google Sheets", "Google Slides", "Gmail", "Google Drive")),
    ("Adobe Creative Cloud", ("Adobe CC", "Creative Cloud", "Adobe Creative Suite"),
     ("Photoshop", "Illustrator", "InDesign", "Premiere Pro", "After Effects", "Lightroom")),
)
MIN_PARTS = 2
_VENDOR = re.compile(r"^(?:microsoft|ms|adobe|google)\s+")


def _key(name: object) -> str:
    """"Microsoft Excel", "MS Excel" and "Excel" are the same part."""
    return _VENDOR.sub("", " ".join(fold(name).replace("-", " ").split()))


def backed(applied: Iterable[str], basic: Iterable[str] = ()) -> list[tuple[str, tuple[str, ...], list[str]]]:
    """The suites the facts back: (name, other spellings, the parts that back it)."""
    have = {_key(name): str(name) for name in applied if str(name).strip()}
    low = {_key(name) for name in basic if str(name).strip()}
    found = []
    for name, spellings, parts in SUITES:
        mine = [have[_key(part)] for part in parts if _key(part) in have]
        if len(mine) >= MIN_PARTS and not any(_key(part) in low for part in parts):
            found.append((name, spellings, mine))
    return found


def configured_names(facts: Mapping[str, Any]) -> tuple[list[str], list[str]]:
    """Applied and basic tool names of the configured facts (``evidence.configured()``)."""
    cv = facts.get("cv") or {}
    ledger = facts.get("ledger") or {}
    bank = facts.get("bank") or {}
    applied = [str(skill) for skill in cv.get("skills") or []]
    for item in bank.get("tools") or []:
        if isinstance(item, Mapping) and item.get("name"):
            applied += [str(item["name"]), *[str(alias) for alias in item.get("aliases") or []]]
    basic = [str(item) for item in bank.get("tier2_skills") or []]
    for entry in ledger.get("entries") or []:
        if entry.get("tier") == "T1" and entry.get("confirmed"):
            applied += [str(tool) for tool in entry.get("tools") or []]
        elif entry.get("tier") == "T2":
            basic += [str(tool) for tool in entry.get("tools") or []]
    return applied, basic


def extra_lines(facts: Mapping[str, Any] | None = None) -> list[str]:
    """Each backed suite as a line the checker treats as checked: "MS Office (Excel, PowerPoint, Word)" and each other
    spelling of it. Empty when no evidence ledger is configured."""
    if facts is None:
        from . import evidence
        if not evidence.ready():
            return []
        facts = evidence.configured()
    applied, basic = configured_names(facts)
    lines = []
    for name, spellings, parts in backed(applied, basic):
        lines.append(f"{name} ({', '.join(parts)})")
        lines += list(spellings)
    return lines
