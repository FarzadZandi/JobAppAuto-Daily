"""What a website needs before a form can be filled (Track B, HQ 2026-12-13), one note per domain in
out/site_notes.json: a cookie banner with only "accept all", a CAPTCHA, a login, an account. A job on such a domain
goes straight to FOR HER with that reason and gets no form session (no tokens). The notes come from the form
results themselves (a form that stopped there); none is written into the code. A note is trusted for 30 days, then
the site is tried again.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlsplit

NEEDS = {"cookie": "a cookie banner that offers only „accept all“", "captcha": "a CAPTCHA",
         "login": "a login", "account": "an account"}
DAYS = 30


def domain(url: object) -> str:
    host = urlsplit(str(url or "")).netloc.casefold().split("@")[-1].split(":")[0]
    return host[4:] if host.startswith("www.") else host


def _path(folder: Path) -> Path:
    return Path(folder) / "out" / "site_notes.json"


def load(folder: Path) -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(_path(folder).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(folder: Path, notes: Mapping[str, Any]) -> None:
    from .agentwriter import write_json
    _path(folder).parent.mkdir(parents=True, exist_ok=True)
    write_json(_path(folder), dict(sorted(notes.items())))


def note_from(result: Mapping[str, Any], url: str = "") -> tuple[str, dict[str, Any]] | None:
    """(domain, note) from one form result that stopped at something only the person can do; None otherwise."""
    need = str(result.get("stopped_at") or "")
    if need not in NEEDS:
        return None
    where = domain(result.get("url") or url)
    if not where:
        return None
    return where, {"need": need, "why": str(result.get("why") or NEEDS[need])[:200], "seen": time.strftime("%Y-%m-%d")}


def record(folder: Path, results: Mapping[str, Mapping[str, Any]], links: Mapping[str, str] | None = None) -> list[str]:
    """Notes from this run's form results; returns the domains noted."""
    notes = load(folder)
    found = []
    for application_id, result in results.items():
        pair = note_from(result, (links or {}).get(application_id, ""))
        if pair and not result.get("skipped"):
            notes[pair[0]] = {**pair[1], "job": application_id}
            found.append(pair[0])
    if found:
        save(folder, notes)
    return found


def backfill(folder: Path) -> list[str]:
    """Notes from the form results already in her packages (the runs before the notes existed)."""
    notes = load(folder)
    found = []
    for path in sorted((Path(folder) / "out" / "applications").glob("*/form_result.json")):
        try:
            result = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        pair = note_from(result)
        if pair and not result.get("skipped") and pair[0] not in notes:
            notes[pair[0]] = {**pair[1], "seen": time.strftime("%Y-%m-%d", time.localtime(path.stat().st_mtime)),
                              "job": _job_id(path.parent)}
            found.append(pair[0])
    if found:
        save(folder, notes)
    return found


def lookup(folder: Path, url: object, today: float | None = None) -> dict[str, Any] | None:
    """The note for this link's domain while it is fresh (30 days), else None."""
    note = load(folder).get(domain(url))
    if not note or note.get("need") == "cookie":   # cookie banners are accepted since 2026-12-17: never a reason to skip
        return None
    try:
        age = ((today or time.time()) - time.mktime(time.strptime(str(note.get("seen")), "%Y-%m-%d"))) / 86400
    except ValueError:
        age = 0
    return note if age <= DAYS else None


def _job_id(folder: Path) -> str:
    """The application ID of a package folder, from its application.json (folders are named "Company - Job")."""
    try:
        return str(json.loads((Path(folder) / "application.json").read_text(encoding="utf-8-sig")).get("application_id") or "")
    except (OSError, ValueError):
        return Path(folder).name.split("_")[0]
