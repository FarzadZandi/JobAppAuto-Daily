"""The order of the queue, the export and "Apply next" (setting ``queue_order``; Winnability chat, 2026-12-10).

One rule for every place that orders packages (app.py, applications.py, autofill.py), kept small so the idle app
does not load the package code:
- ``lists`` (default): the Excel list (PRIORITY, DE Required, INDUSTRY-PhD, REVIEW), then the relevance score;
- ``chance``: manual jobs first as today, then the chance of being invited: by band, inside a band the confident jobs
  before low-confidence ones (fewer than three must-haves read), then the score (``manifest["chance"]["score"]``,
  highest first), ties by deadline, then the newest; a package without a chance yet comes after the scored ones, in the
  list order. The lists stay in the Excel file as an overview.
Config.load sets the order (``configure``); a package itself never stores it.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Mapping

SHEETS = ("PRIORITY", "DE Required", "INDUSTRY-PhD", "REVIEW")
BANDS = ("Strong", "Good", "Stretch", "Long shot")
_ORDER = {"value": "lists"}


def configure(order: str) -> None:
    _ORDER["value"] = order if order in {"lists", "chance"} else "lists"


def current() -> str:
    return _ORDER["value"]


def _number(value: object) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _date(value: object) -> date | None:
    text = str(value or "").strip()[:10]
    for pattern in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            continue
    return None


def chance_score(manifest: Mapping[str, Any]) -> float | None:
    found = manifest.get("chance")
    if isinstance(found, Mapping) and isinstance(found.get("score"), (int, float)):
        return float(found["score"])
    return None


def chance_key(manifest: Mapping[str, Any], name: str = "", *, manual_first: bool = True) -> tuple[Any, ...]:
    """The sort key of one package manifest with ``queue_order: chance`` (``name``: its folder name, the last
    tie-break). With ``lists`` every place keeps its own key from before, unchanged."""
    manual = 0 if manual_first and str(manifest.get("board") or "").casefold() == "manual" else 1
    sheet = {sheet: index for index, sheet in enumerate(SHEETS)}.get(str(manifest.get("source_sheet") or ""), len(SHEETS))
    deadline = _date(manifest.get("deadline")) or date.max
    posted = -(_date(manifest.get("posted")) or date.min).toordinal()
    score = chance_score(manifest)
    if score is not None:
        found = manifest["chance"]
        band = BANDS.index(found.get("band")) if found.get("band") in BANDS else len(BANDS)
        # HQ (2026-12-10): inside a band, the jobs whose requirements could be read come before low-confidence ones.
        low = 0 if found.get("confident", True) else 1
        return (manual, 0, band, low, -score, deadline, posted, 0, 0.0, name.casefold())
    return (manual, 1, 0, 0, 0.0, date.max, 0, sheet, -_number(manifest.get("score")), name.casefold())


def brief(manifest: Mapping[str, Any]) -> dict[str, Any] | None:
    """What the person sees: "Chance 72 · Good" and up to three reasons (never in anything an employer sees)."""
    found = manifest.get("chance")
    if chance_score(manifest) is None or not isinstance(found, Mapping):
        return None
    low = "" if found.get("confident", True) else " (low confidence)"
    return {"score": int(found["score"]), "band": str(found.get("band") or ""),
            "confident": bool(found.get("confident", True)),
            "label": f"Chance {int(found['score'])} · {found.get('band') or ''}{low}".strip(),
            "reasons": [str(item) for item in found.get("reasons") or []][:3],
            "unbacked_must": [str(item) for item in found.get("unbacked_must") or []]}
