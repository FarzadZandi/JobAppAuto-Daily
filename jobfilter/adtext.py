"""Ads the app cannot read, and the ad text the person pastes instead (fix round, 2026-12-12).

A real run packaged an ad whose stored text was a stub (a title and a button text) and another whose text was only
page code. Keywords, chance, CV and letter then ran on nothing. ``problem`` tells such a text apart; the package row
and the keyword window show "Paste the ad text" with a text box, and ``paste`` stores the person's text with the
package (``ad_pasted.txt``, the letter brief and the manifest), so every later step reads it.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Mapping

PASTED = "ad_pasted.txt"
MIN_WORDS = 25          # short real ads have 30 words and more (tools/personas/*/labelled_ads.yaml); stubs a dozen
_WORD = re.compile(r"[A-Za-zÄÖÜäöüß][A-Za-zÄÖÜäöüß-]+")
_CODE = re.compile(r"function\s*\(|=>|\bvar\s|\bconst\s|\blet\s|window\.|document\.|</?(?:div|span|script|style)\b|"
                   r"\{\s*\"|\"\s*:\s*[\"{\[]|@media|\w+\s*:\s*[^;{}]+;|\bnull\b|\bundefined\b|\.js\b|\.css\b")
_PROSE = frozenset("""und oder der die das ein eine einer eines mit für von zu zur zum im in auf bei als wir sie ihr ihre
unser unsere uns sind ist wird werden haben hast hat and the of to for with you your we our are is be an a in on as
at by this that will""".split())
REASONS = {
    "stub": "The app could read only a few words of this ad",
    "code": "The app read only page code from this ad",
}


def problem(text: object) -> str:
    """"" for an ad the app can read; "stub" for a text of a few words; "code" for a text that is page code."""
    value = str(text or "")
    words = _WORD.findall(value)
    if len(words) < MIN_WORDS:
        return "stub"
    prose = sum(1 for word in words if word.casefold() in _PROSE)
    code = len(_CODE.findall(value))
    symbols = sum(value.count(char) for char in "{}<>;=")
    if prose / len(words) < 0.05 or code >= 8 and code * 6 > len(words) or symbols > len(value) * 0.04:
        return "code"
    return ""


def _read(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def ad_of(folder: str | Path) -> str:
    """The ad text every step of this package reads (the letter brief, else the manifest)."""
    folder = Path(folder)
    brief = _read(folder / "letter_brief.json")
    manifest = _read(folder / "application.json")
    return str(brief.get("ad_text_full") or brief.get("ad_text") or manifest.get("full_text") or "")


def unreadable(folder: str | Path) -> dict[str, str] | None:
    """{"kind", "reason"} when this package's ad cannot be read and nothing was pasted; else None."""
    folder = Path(folder)
    if (folder / PASTED).is_file():
        return None
    kind = problem(ad_of(folder))
    return {"kind": kind, "reason": REASONS[kind]} if kind else None


def paste(folder: str | Path, text: str, config=None) -> dict[str, Any]:
    """Store the ad text the person pasted with the package; every later step reads it. Returns {"words",
    "chance"}. Raises ValueError for a text that is itself no readable ad."""
    from .applications import FULL_AD_MAX_CHARS, _repair_text
    from .safeio import atomic_write_json
    folder = Path(folder)
    value = _repair_text(text).strip()
    kind = problem(value)
    if kind == "stub":
        raise ValueError(f"This text has fewer than {MIN_WORDS} words: paste the whole ad, from the title to the end.")
    if kind == "code":
        raise ValueError("This text looks like page code, not the ad: copy the ad's text as you read it on the page.")
    manifest = _read(folder / "application.json")
    if not manifest:
        raise ValueError("The package could not be read.")
    if str(manifest.get("submission_status") or "") == "submitted":
        raise ValueError("The application is submitted: its documents stay as they were sent.")
    value = value[:FULL_AD_MAX_CHARS].rstrip()
    (folder / PASTED).write_text(value + "\n", encoding="utf-8")
    brief = _read(folder / "letter_brief.json")
    brief.update({"ad_text": value, "ad_text_full": value, "ad_text_full_source": "pasted"})
    atomic_write_json(folder / "letter_brief.json", brief)
    manifest["full_text"] = value
    manifest["ad_pasted"] = True
    chance = _chance(manifest, config)
    if chance is not None:
        manifest["chance"] = chance
    atomic_write_json(folder / "application.json", manifest)
    return {"words": len(_WORD.findall(value)), "chance": chance}


def _chance(manifest: Mapping[str, Any], config) -> dict[str, Any] | None:
    """The chance again on the pasted text, when the package has one or the queue is ordered by chance."""
    if config is None:
        return None
    from . import queueorder
    if "chance" not in manifest and queueorder.current() != "chance":
        return None
    try:
        from . import chance
        return chance.for_job(manifest, chance.context(config))
    except Exception:  # noqa: BLE001 - the chance never stops the pasted text from being used
        return None
