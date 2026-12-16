"""Experience library (HQ review 14 Dec 21:00, P2.9): per station of hers, the tasks, results, tools and German
wordings that could describe her work, each with a state:

- documented: a line of her CV data (her own words);
- confirmed: she said yes to it (a fact in nachweise.yaml), with her scope (a station, or general);
- transferable: the app's related name for a line of hers ("Kundenservice" for her customer care);
- proposed: what her profession, the ads or the letter writer suggest and she has not answered;
- rejected: she said no.

The writer picks only documented, confirmed and transferable items (writer_items). She reviews the proposed ones in
one sitting (My search, "Experience library"): yes makes a confirmed fact at that station, no a rejected item that is
never proposed again. Filled without a model from her files, the profession lists of jobfilter.enrichment, the
market list and the writer's proposals. Stored in Job App Docs/erfahrungsbibliothek.yaml. Nothing about one person
is written here.
"""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import Any, Mapping, Sequence

import yaml

FILE = "erfahrungsbibliothek.yaml"
STATES = ("documented", "confirmed", "transferable", "proposed", "rejected")
FOR_WRITER = {"documented", "confirmed", "transferable"}
GENERAL = "general"


def _yaml(path: Path) -> dict:
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


def _fold(text: object) -> str:
    from .enrichment import _fold as fold
    return fold(text)


def _kind(text: str) -> str:
    return "result" if re.search(r"\d|%|steiger|gewonnen|aufgebaut|eingeführt|eingefuehrt|reduziert", text, re.I) else "task"


def load(docs: Path) -> dict[str, Any]:
    data = _yaml(Path(docs) / FILE)
    data.setdefault("stations", {})
    return data


def save(docs: Path, data: Mapping[str, Any]) -> Path:
    path = Path(docs) / FILE
    path.write_text("# Erfahrungsbibliothek: was Ihre Stationen beschreiben kann (der Schreiber nimmt nur belegte, "
                    "bestätigte und übertragbare Einträge).\n"
                    + yaml.safe_dump(dict(data), allow_unicode=True, sort_keys=False, width=110), encoding="utf-8")
    return path


def build(folder: Path, docs: Path | None = None) -> dict[str, Any]:
    """Fills the library from her files and the proposals; an item she reviewed keeps its state."""
    from . import enrichment
    folder = Path(folder)
    docs = Path(docs or folder / "Job App Docs")
    data = load(docs)
    stations = data["stations"]
    known: dict[tuple[str, str], dict] = {}
    for station_id, entry in stations.items():
        for item in entry.get("items") or []:
            known[(station_id, _fold(item.get("text")))] = item
    cv = _yaml(docs / "lebenslauf_daten.yaml")
    numbers = {station_id: len(entry.get("items") or []) for station_id, entry in stations.items()}

    def put(station_id: str, text: str, state: str, source: str, kind: str = "", scope: str = "") -> None:
        text = " ".join(str(text or "").split())
        if not text:
            return
        key = (station_id, _fold(text))
        old = known.get(key)
        if old is not None:
            # her review and her files win over a new proposal; a proposal never lowers a reviewed state
            if old.get("state") == "proposed" and state != "proposed":
                old.update({"state": state, "source": source})
            return
        entry = stations.setdefault(station_id, {"title": "", "items": []})
        numbers[station_id] = numbers.get(station_id, 0) + 1
        item = {"id": f"{station_id[:24]}#{numbers[station_id]}", "kind": kind or _kind(text), "text": text,
                "state": state, "source": source}
        if scope:
            item["scope"] = scope
        entry.setdefault("items", []).append(item)
        known[key] = item

    for work in cv.get("work") or []:
        if not isinstance(work, Mapping) or not work.get("id"):
            continue
        station_id = str(work["id"])
        stations.setdefault(station_id, {"items": []})["title"] = f"{work.get('title') or ''} ({work.get('employer') or ''})"
        for line in work.get("description") or []:
            put(station_id, str(line), "documented", "her CV data")
    stations.setdefault(GENERAL, {"title": "Allgemein (keiner Station zugeordnet)", "items": []})
    for skill in cv.get("skills") or []:
        name = str(skill.get("name") if isinstance(skill, Mapping) else skill)
        put(GENERAL, name, "documented", "her CV data (skills)", kind="tool")
    for fact in _yaml(docs / "nachweise.yaml").get("entries") or []:
        if not isinstance(fact, Mapping) or not fact.get("confirmed"):
            continue
        station_id = str(fact.get("station") or "") or GENERAL
        state = "confirmed" if str(fact.get("tier") or "T1") == "T1" else "documented"
        put(station_id, str(fact.get("statement") or ""), state, f"her answer ({fact.get('id')})",
            scope="station" if fact.get("station") else "general")
    for station_id, names in _transferable(folder).items():
        for name in names:
            put(station_id, name, "transferable", "a related name for her own line", kind="wording")
    no = {_fold(item.get("topic")) for item in _yaml(docs / "profile_answers.yaml").get("answers") or []
          if isinstance(item, Mapping) and item.get("answer") == "no"}
    for question in _yaml(docs / "profile_questions.yaml").get("questions") or []:
        if not isinstance(question, Mapping) or question.get("kind") not in {"enrich", "result"}:
            continue
        for station_id in question.get("stations") or [GENERAL]:
            state = "rejected" if _fold(question.get("topic")) in no else "proposed"
            put(str(station_id), " ".join(str(term) for term in question.get("terms") or [question.get("topic")]),
                state, str(question.get("source") or "her profession"),
                kind="result" if question.get("kind") == "result" else "task")
    from .quality import WIDENING
    for phrase in WIDENING[::2]:   # HQ 15 Dec, item 8: the wordings that widen a fact are asked, never assumed
        put(GENERAL, phrase, "rejected" if _fold(phrase) in no else "proposed", "a wording that says more than her lines")
    for term, source in _writer_proposals(folder):
        put(GENERAL, term, "rejected" if _fold(term) in no else "proposed", source)
    for term, ads, kind in _market(folder):
        put(GENERAL, term, "rejected" if _fold(term) in no else "proposed",
            f"asked by {ads} eligible ad(s)", kind="tool" if kind == "tool" else "task")
    data["updated"] = date.today().isoformat()
    save(docs, data)
    return data


def _transferable(folder: Path) -> dict[str, list[str]]:
    """The app's related names of her stations' work (the derived facts of the keyword match), without a model."""
    found: dict[str, list[str]] = {}
    for path in sorted(Path(folder).glob("out/applications/*/ats_match.json"))[:60]:
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        rows = record.get("rows") or (record.get("match") or {}).get("rows") or []
        for row in rows:
            for backing in row.get("backings") or []:
                fact = str(backing.get("fact") or "")
                if fact.startswith("derived:") and backing.get("station") and fact != "derived:ms-office":
                    names = found.setdefault(str(backing["station"]), [])
                    if row.get("term") and str(row["term"]) not in names:
                        names.append(str(row["term"]))
    return found


def _writer_proposals(folder: Path) -> list[tuple[str, str]]:
    seen, found = set(), []
    for path in sorted(Path(folder).glob("out/applications/*/writer_runs/*/keywords.json")):
        try:
            proposals = json.loads(path.read_text(encoding="utf-8")).get("writer_proposals") or []
        except (OSError, ValueError, AttributeError):
            continue
        for item in proposals:
            term = str(item.get("term") or "")
            if term and item.get("writer_status") in {"she has it", "partly"} and _fold(term) not in seen:
                seen.add(_fold(term))
                found.append((term, "the letter writer thought her files show it"))
    return found


def _market(folder: Path, top: int = 30) -> list[tuple[str, int, str]]:
    try:
        from .marketskills import STORE, to_ask
        terms = json.loads((Path(folder) / STORE).read_text(encoding="utf-8")).get("terms") or {}
    except (OSError, ValueError, ImportError):
        return []
    return to_ask(terms)[:top]


def writer_items(docs: Path) -> list[dict[str, str]]:
    """What the writer may use: documented, confirmed and transferable items. A confirmed item is read from its fact
    in nachweise.yaml: her wording, her station, her scope; never the original proposal (HQ 15 Dec, item 6; Codex
    review 3, P0-2). A confirmed item whose fact is gone is left out."""
    data = load(docs)
    facts = {str(item.get("id")): item for item in _yaml(Path(docs) / "nachweise.yaml").get("entries") or []
             if isinstance(item, Mapping)}
    found = []
    for station_id, entry in data["stations"].items():
        for item in entry.get("items") or []:
            state = item.get("state")
            if state not in FOR_WRITER:
                continue
            if state == "confirmed" and item.get("fact"):
                fact = facts.get(str(item["fact"]))
                if fact is None:
                    continue
                found.append({"station": str(fact.get("station") or "") or GENERAL, "state": "confirmed",
                              "text": " ".join(str(fact.get("statement") or "").split()),
                              "scope": str(fact.get("scope") or ("station" if fact.get("station") else "general"))})
                continue
            found.append({"station": station_id, "state": state, "text": item.get("text"),
                          "scope": str(item.get("scope") or "")})
    return found


def to_review(docs: Path) -> list[dict[str, Any]]:
    """The proposed items, by station, for her one sitting."""
    data = load(docs)
    return [{"station": station_id, "title": entry.get("title") or station_id,
             "items": [item for item in entry.get("items") or [] if item.get("state") == "proposed"]}
            for station_id, entry in data["stations"].items()
            if any(item.get("state") == "proposed" for item in entry.get("items") or [])]


def review(folder: Path, item_id: str, choice: str, statement: str = "", station: str = "",
           docs: Path | None = None) -> dict[str, Any]:
    """Her answer to one proposed item: yes (a confirmed fact at its station, or the station she picks; her sentence
    or the item's wording), no (rejected, never proposed again)."""
    from .enrichment import _add_fact, stations as her_stations
    folder = Path(folder)
    docs = Path(docs or folder / "Job App Docs")
    data = load(docs)
    found = next(((station_id, item) for station_id, entry in data["stations"].items()
                  for item in entry.get("items") or [] if item.get("id") == item_id), None)
    if found is None:
        raise ValueError(f"No library item {item_id}")
    station_id, item = found
    if choice not in {"yes", "no"}:
        raise ValueError("The answer is yes or no")
    if item.get("state") != "proposed":
        raise ValueError(f"Only a proposed item is reviewed; this one is {item.get('state')}")
    if choice == "no":
        item["state"] = "rejected"
    else:
        target = station or ("" if station_id == GENERAL else station_id)
        if target and target not in {entry["id"] for entry in her_stations(docs)}:
            raise ValueError("The station must be one of hers")
        today = date.today().isoformat()
        fact = {"station": target, "statement": " ".join(str(statement or item["text"]).split()), "tier": "T1",
                "source": f"Auskunft der Person (Erfahrungsbibliothek {item_id}), {today}", "confirmed": today,
                "confirmed_in": "experience library", "terms": [item["text"]][:1]}
        if not target:
            fact["scope"] = "general"
        # The library keeps the proposal's wording only as history; the writer reads the fact (writer_items).
        item.update({"state": "confirmed", "fact": _add_fact(docs, fact), "scope": "station" if target else "general",
                     "proposed_text": item["text"], "confirmed_station": target or GENERAL,
                     "confirmed_text": fact["statement"]})
    save(docs, data)
    return {"id": item_id, "state": item["state"], "fact": item.get("fact", "")}
