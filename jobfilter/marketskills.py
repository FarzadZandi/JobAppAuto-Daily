"""Skills the market asks for (HQ 14 Dec 18:30, item 4).

While setup reads the ads and forms the CV families, and after every daily run, the app collects the skills, tools,
methods and tasks the ads of her families ask for. Each term is kept once per family in out/market_skills.json with
the ad's own wording, the number of ads, the first and last day it was seen, her status, the station of her answer,
and in how many of her CVs and letters it was used. The same list is written to the tracker on its own sheet
("Marktbegriffe"); it grows with every run and nothing in it is ever removed.

A term her files do not back becomes one profile question in the same question store as the enrichment proposals
(profile_questions.yaml): one list, no question twice. She answers "used in a job" (at which station, one sentence),
"basic knowledge" or "no". In the setup chat she can later explain how she had a term (``explain``): that goes into
her files like an answer, and the families that ask for the term are marked for a CV and letter update
(out/families_to_update.json), which setup rebuilds.

No model; nothing about one person in this file.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable, Mapping

import yaml

STORE = "out/market_skills.json"
UPDATES = "out/families_to_update.json"
SHEET = "Marktbegriffe"
HEADERS = ("Begriff (Wortlaut der Anzeige)", "Familie", "Anzeigen gefunden", "davon jetzt geeignet", "jemals geeignet",
           "davon vorbereitet", "Erstmals gesehen", "Zuletzt gesehen", "Ihr Status", "Station", "In Lebensläufen",
           "In Anschreiben", "Art")
WIDTHS = (44, 30, 12, 12, 12, 12, 14, 14, 22, 30, 14, 14, 10)
KINDS = {"task", "tool", "skill", "method"}
MIN_ADS = 2          # a term asked by fewer ads is kept in the list but not asked yet
STATUS = {"backed": "in ihren Unterlagen", "basic": "Grundkenntnisse", "yes": "eingesetzt", "no": "nein",
          "open": "gefragt", "missing": "offen"}


def _fold(text: object) -> str:
    return re.sub(r"[\s\-_/]+", " ", str(text or "").casefold()).strip()


def _rows(record: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The keyword rows of an ats_match.json (both its old flat shape and the current one under "match")."""
    rows = record.get("rows")
    if not rows and isinstance(record.get("match"), Mapping):
        rows = record["match"].get("rows")
    return [row for row in rows or [] if isinstance(row, Mapping)]


def _day(manifest: Mapping[str, Any], path: Path) -> str:
    for name in ("confirmed_at", "status_updated_at"):
        value = str(manifest.get(name) or "")
        if re.match(r"\d{4}-\d{2}-\d{2}", value):
            return value[:10]
    try:
        return datetime.fromtimestamp(path.stat().st_mtime).date().isoformat()
    except OSError:
        return date.today().isoformat()


def _texts(package: Path) -> tuple[str, str]:
    """The folded text of the package's CV and letter (empty when there is none)."""
    cv, letter = "", ""
    try:
        from .autofill import docx_paragraphs
    except Exception:  # noqa: BLE001 - without the reader nothing is counted as used
        return cv, letter
    for path in sorted(package.glob("*.docx")):
        try:
            text = _fold(" ".join(docx_paragraphs(path)))
        except Exception:  # noqa: BLE001 - an unreadable file counts as not used
            continue
        if path.name.casefold().startswith("lebenslauf"):
            cv += " " + text
        elif path.name.casefold().startswith("anschreiben"):
            letter += " " + text
    return cv, letter


def _used(term: str, text: str) -> bool:
    key = _fold(term)
    return bool(key) and re.search(r"(?<!\w)" + re.escape(key) + r"(?!\w)", text) is not None


def _yaml(path: Path) -> dict:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


def her_answers(docs: Path) -> dict[str, dict[str, str]]:
    """Folded term -> {status, station} from her answers and open questions (an answer wins over a question)."""
    found: dict[str, dict[str, str]] = {}
    for item in _yaml(Path(docs) / "profile_questions.yaml").get("questions") or []:
        if isinstance(item, Mapping) and str(item.get("status") or "open") == "open":
            for term in item.get("terms") or []:
                found.setdefault(_fold(term), {"status": "open", "station": ""})
    for item in _yaml(Path(docs) / "profile_answers.yaml").get("answers") or []:
        if not isinstance(item, Mapping):
            continue
        for term in item.get("terms") or [item.get("topic")]:
            if term:
                found[_fold(term)] = {"status": str(item.get("answer") or ""), "station": str(item.get("station") or "")}
    return found


FOUND_CACHE = "out/market_found_cache.json"
SETS = ("found", "eligible", "prepared")


def _found_ads(folder: Path, config) -> list[dict[str, Any]]:
    """Every relevant ad the search kept (the job lists' rows with their full text): url, family, day, text."""
    if config is None:
        return []
    from openpyxl import load_workbook
    from .applications import application_workbooks
    ads = []
    for path in application_workbooks(getattr(config, "application_workbook", folder / "out" / "jobs_vollzeit.xlsx")):
        if not Path(path).is_file():
            continue
        try:
            book = load_workbook(str(path), read_only=True, data_only=True)
        except Exception:  # noqa: BLE001 - an unreadable list adds nothing
            continue
        for sheet in book.worksheets:
            rows = sheet.iter_rows(values_only=True)
            header = [str(cell or "") for cell in next(rows, [])]
            if "full_text" not in header or "url" not in header:
                continue
            at = {name: header.index(name) for name in header}
            for row in rows:
                get = lambda name: row[at[name]] if name in at and at[name] < len(row) else None  # noqa: E731
                url, text = str(get("url") or ""), str(get("full_text") or "")
                if url and text.strip():
                    ads.append({"url": url, "family": str(get("primary_cv_family") or ""), "title": str(get("title") or ""),
                                "employer": str(get("employer") or ""), "day": str(get("fetched_date") or "")[:10],
                                "text": text})
        book.close()
    return ads


def _found_rows(folder: Path, config, ads: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The keyword rows of each found ad (no model: the ad's keywords matched to her facts), cached by url and
    made again when her facts change."""
    import hashlib
    from . import atsmatch, chance, keywords
    context = chance.context(config)
    facts = context.get("facts") or []
    signature = hashlib.sha1("|".join(sorted(f"{fact.id}:{fact.text}" for fact in facts)).encode("utf-8")).hexdigest()[:16]
    path = Path(folder) / FOUND_CACHE
    try:
        cache = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    if cache.get("signature") != signature:
        cache = {"signature": signature, "ads": {}}
    cv_data = context.get("cv_data") or {}
    tools = [str(skill) for skill in cv_data.get("skills") or []]
    for ad in ads:
        if ad["url"] in cache["ads"]:
            continue
        try:
            extraction = keywords.extract(ad["text"], ad["title"], ad["employer"], tools=tools)
            found = atsmatch.match(extraction, facts, hidden=context.get("hidden") or [], cv_data=cv_data)
            rows = [{key: row.as_dict().get(key) for key in ("term", "kind", "priority", "status")} for row in found.rows]
        except Exception:  # noqa: BLE001 - an ad that cannot be read adds nothing
            rows = []
        cache["ads"][ad["url"]] = {"family": ad["family"], "day": ad["day"], "rows": rows}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    return cache["ads"]


def _setup_rows(folder: Path, config) -> dict[str, dict[str, Any]]:
    """The setup's own ads (workspace/market/vacancies/V*.md, with the family the setup gave each) as keyword rows,
    matched to her facts without a model; cached with the found ads."""
    import re as _re
    ads = []
    for path in sorted((Path(folder) / "workspace" / "market" / "vacancies").glob("V*.md")):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        head = {key: value.strip().strip('"') for key, value in _re.findall(r'^([a-z_0-9]+):\s*(.*)$',
                                                                             text.split("---", 2)[1] if text.startswith("---") else "", _re.M)}
        if not head.get("claude_family"):
            continue
        ads.append({"url": f"setup:{head.get('vacancy_id') or path.stem}", "family": head["claude_family"],
                    "title": head.get("exact_title") or "", "employer": head.get("company") or "",
                    "day": head.get("fetched_on") or "", "text": text.split("---", 2)[-1]})
    if not ads or config is None:
        return {}
    rows = _found_rows(folder, config, ads)
    return {url.split(":", 1)[1]: item for url, item in rows.items() if url.startswith("setup:")}


def _eligible_ids(folder: Path) -> set[str]:
    """Packages a run judged eligible (out/daily/queue.json, HQ review P1.6), prepared ones included."""
    try:
        queue = json.loads((Path(folder) / "out" / "daily" / "queue.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    from .daily import OPEN_STATES
    return {key for key, item in queue.items() if item.get("state") in OPEN_STATES | {"prepared today"}}


def collect(folder: Path, docs: Path | None = None, families: Iterable[str] = (), config=None) -> dict[str, dict[str, Any]]:
    """Every term the ads ask for, once per family, in three sets kept apart (HQ review P2.8): all relevant ads the
    search found, the eligible ones, the prepared applications. Merged into the stored list (it only grows)."""
    folder = Path(folder)
    docs = Path(docs or folder / "Job App Docs")
    wanted = {str(code)[:3] for code in families if code}
    store_path = folder / STORE
    try:
        stored = json.loads(store_path.read_text(encoding="utf-8")).get("terms") or {}
    except (OSError, ValueError):
        stored = {}
    fresh: dict[str, dict[str, Any]] = {}

    def add(family: str, row: Mapping[str, Any], day: str, sets: Iterable[tuple[str, str]],
            cv: str = "", letter: str = "", package: str = "") -> None:
        if row.get("kind") not in KINDS or row.get("priority") == "body":
            return
        term = str(row.get("term") or "").strip()
        if not term or not _fold(term) or (wanted and family[:3] not in wanted):
            return
        entry = fresh.setdefault(f"{family[:3]}|{_fold(term)}", {
            "term": term, "family": family, "kind": str(row.get("kind")), "first": day, "last": day,
            "files": str(row.get("status") or "missing"), "in_cv": set(), "in_letter": set(),
            **{name: set() for name in SETS}})
        for name, ident in sets:
            entry[name].add(ident)
        if day:
            entry["first"], entry["last"] = min(entry["first"] or day, day), max(entry["last"] or day, day)
        if row.get("status") == "backed" or entry["files"] == "missing" and row.get("status") in {"basic", "hidden"}:
            entry["files"] = str(row.get("status"))
        if package and _used(term, cv):
            entry["in_cv"].add(package)
        if package and _used(term, letter):
            entry["in_letter"].add(package)

    eligible = _eligible_ids(folder)
    for path in sorted(folder.glob("out/applications/*/ats_match.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            manifest = json.loads((path.parent / "application.json").read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        family = str(manifest.get("primary_cv_family") or "").strip()
        package = str(manifest.get("application_id") or path.parent.name[:12])
        prepared = any(path.parent.glob("Anschreiben*.docx"))
        cv, letter = _texts(path.parent) if prepared else ("", "")
        sets = [("found", str(manifest.get("url") or package))]
        if package in eligible:   # HQ 15 Dec block 4 (review 3 P1-7): prepared no longer implies eligible
            sets.append(("eligible", package))
        if prepared:
            sets.append(("prepared", package))
        for row in _rows(record):
            add(family, row, _day(manifest, path), sets, cv, letter, package if prepared else "")
    ads = _found_ads(folder, config)
    if ads:
        try:
            found = _found_rows(folder, config, ads)
        except Exception:  # noqa: BLE001 - without her facts the found ads wait for the next run
            found = {}
        for url, item in found.items():
            for row in item.get("rows") or []:
                add(str(item.get("family") or ""), row, str(item.get("day") or ""), [("found", url)])
    try:   # HQ 14 Dec 23:45, item 5: the ads the setup itself read, right after it formed the families
        setup = _setup_rows(folder, config)
    except Exception:  # noqa: BLE001 - without them the list holds the app's own ads
        setup = {}
    for vacancy, item in setup.items():
        for row in item.get("rows") or []:
            add(str(item.get("family") or ""), row, str(item.get("day") or ""), [("found", f"setup:{vacancy}")])
    answers = her_answers(docs)
    merged: dict[str, dict[str, Any]] = {key: dict(value) for key, value in stored.items()}
    for key, entry in fresh.items():
        old = merged.get(key, {})
        item = {"term": old.get("term") or entry["term"], "family": entry["family"], "kind": entry["kind"],
                "first": min(filter(None, [old.get("first"), entry["first"]]), default=""),
                "last": max(filter(None, [old.get("last"), entry["last"]]), default=""), "files": entry["files"]}
        for name in SETS:
            if name == "eligible":
                # current eligibility is made again every time; the history is kept apart (review 3 P1-7)
                ever = set(old.get("ever_eligible_ids") or []) | set(old.get("eligible_ids") or []) | entry[name]
                item["ever_eligible_ids"], item["ever_eligible"] = sorted(ever), len(ever)
                ids = set(entry[name])
            else:
                ids = set(old.get(f"{name}_ids") or []) | entry[name]
            if name == "prepared":
                ids |= set(old.get("ad_ids") or [])    # the list before HQ's review held prepared applications only
            item[f"{name}_ids"], item[name] = sorted(ids), len(ids)
        item["ads"] = item["prepared"]
        for name, label in (("in_cv", "cv_ids"), ("in_letter", "letter_ids")):
            ids = set(old.get(label) or []) | entry[name]
            item[label], item[name] = sorted(ids), len(ids)
        merged[key] = item
    for entry in merged.values():
        answer = answers.get(_fold(entry["term"]))
        if entry.get("files") in {"backed", "basic"} and (not answer or answer["status"] == "open"):
            entry["status"], entry["station"] = entry["files"], ""
        elif entry.get("files") == "hidden" and not answer:
            entry["status"], entry["station"] = "no", ""   # "Not mine" in the Keywords window
        elif answer:
            entry["status"], entry["station"] = answer["status"], answer["station"]
        else:
            entry["status"], entry["station"] = "missing", ""
    store_path.parent.mkdir(parents=True, exist_ok=True)
    store_path.write_text(json.dumps({"updated": date.today().isoformat(), "terms": merged}, ensure_ascii=False,
                                     indent=1), encoding="utf-8")
    return merged


TOP = 30


# Words an ad's text gives that are no skill to ask about (a legal form, a heading, a page word, a lone adjective).
NOT_SKILLS = {"gmbh", "ag", "kg", "se", "mbh", "co", "quelle", "verstoss", "referenz-nr", "referenznummer", "angeboten", "kundenauftraegen",
              "arbeitgeber", "stellenbeschreibung", "stellenanzeige", "fussbereich", "datenschutz", "impressum",
              "bewerbung", "unternehmen", "team", "aufgaben", "profil", "benefits", "standort", "vollzeit", "teilzeit",
              "termine", "e-mail", "email", "verwaltung", "aktualisierung", "ausbau", "abwicklung", "qualitaet",
              "nachverfolgung", "dokumentation", "berufserfahrung", "erfahrung", "kenntnisse"}
LONE_ADJECTIVE = re.compile(r"^(ausgepraegt|sicher|eigenstaendig|selbststaendig|selbstaendig|gut|sehr|hoh|stark|"
                            r"erst|fundiert|sehr gut|verhandlungssicher|fliessend|teamfaehig|zuverlaessig|"
                            r"strukturiert|kommunikativ|engagiert)(e|er|es|en|em)?$")


def not_a_skill(term: str) -> bool:
    """True for a term that is not a skill, tool, method or task to ask her about (review of the 15 Dec list)."""
    word = _fold(term).replace("ß", "ss").replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace(" ", "-")
    return word in NOT_SKILLS or bool(LONE_ADJECTIVE.match(word)) or len(word) < 2


def to_ask(terms: Mapping[str, Mapping[str, Any]], minimum: int = 1) -> list[tuple[str, int, str]]:
    """(term, eligible ads, kind) her files do not back and nobody asked her yet, ranked by how many eligible ads a
    yes would help (HQ review P2.8), then by all ads found; one per wording. A term no eligible ad asks for is asked
    only when at least two found ads ask for it."""
    best: dict[str, list] = {}
    for entry in terms.values():
        if entry.get("status") != "missing" or not_a_skill(str(entry["term"])):
            continue
        key = _fold(entry["term"])
        item = best.setdefault(key, [str(entry["term"]), 0, 0, str(entry.get("kind") or "task")])   # current eligible
        item[1] += int(entry.get("eligible") or 0)
        item[2] += int(entry.get("found") or entry.get("ads") or 0)
    ranked = [item for item in best.values() if item[1] >= minimum or item[2] >= 2]
    ranked.sort(key=lambda item: (-item[1], -item[2]))
    return [(term, eligible, kind) for term, eligible, _, kind in ranked]


def tracker_sheet(workbook, terms: Mapping[str, Mapping[str, Any]], stations: Mapping[str, str] | None = None) -> None:
    """The sheet "Marktbegriffe" of the tracker, rewritten from the list (the list itself only grows)."""
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    if SHEET in workbook.sheetnames:
        del workbook[SHEET]
    sheet = workbook.create_sheet(SHEET)
    sheet.append(HEADERS)
    for entry in sorted(terms.values(), key=lambda item: (-int(item.get("eligible") or 0), -int(item.get("found") or 0),
                                                          str(item.get("term")))):
        station = str(entry.get("station") or "")
        sheet.append([entry.get("term"), entry.get("family"), int(entry.get("found") or entry.get("ads") or 0),
                      int(entry.get("eligible") or 0), int(entry.get("ever_eligible") or 0),
                      int(entry.get("prepared") or entry.get("ads") or 0), entry.get("first"),
                      entry.get("last"), STATUS.get(str(entry.get("status")), str(entry.get("status") or "")),
                      (stations or {}).get(station, station), int(entry.get("in_cv") or 0),
                      int(entry.get("in_letter") or 0), entry.get("kind")])
    for index, width in enumerate(WIDTHS, 1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F4E78")
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions


def write_tracker(tracker: Path, terms: Mapping[str, Mapping[str, Any]], docs: Path | None = None) -> bool:
    """Adds or refreshes the sheet in the tracker workbook; False when there is no tracker or it is open in Excel."""
    tracker = Path(tracker)
    if not tracker.is_file():
        return False
    from io import BytesIO
    from openpyxl import load_workbook
    stations: dict[str, str] = {}
    if docs is not None:
        from .enrichment import stations as her_stations
        stations = {item["id"]: f"{item['title']} ({item['employer']})" for item in her_stations(Path(docs))}
    workbook = load_workbook(BytesIO(tracker.read_bytes()))
    tracker_sheet(workbook, terms, stations)
    temporary = tracker.with_name(tracker.name + ".market.tmp")
    try:
        workbook.save(temporary)
    except PermissionError:
        return False
    try:
        temporary.replace(tracker)
    except PermissionError:
        temporary.unlink(missing_ok=True)
        return False
    return True


def families_of(folder: Path, term: str) -> list[str]:
    try:
        terms = json.loads((Path(folder) / STORE).read_text(encoding="utf-8")).get("terms") or {}
    except (OSError, ValueError):
        return []
    return sorted({str(entry.get("family")) for entry in terms.values() if _fold(entry.get("term")) == _fold(term)
                   and entry.get("family")})


def mark_update(folder: Path, term: str, reason: str, *, docs: Path | None = None) -> list[str]:
    """Marks the families that ask for the term for a CV and letter update (setup rebuilds them)."""
    families = set(families_of(folder, term))
    # A family may already list the tool as basic even before its market scan has run.
    if docs is not None:
        for path in (docs / "lebenslauf_auswahl").glob("B[0-9][0-9].yaml"):
            selection = _yaml(path)
            if any(_fold(item) == _fold(term) for item in selection.get("basic_knowledge") or []):
                families.add(path.stem)
    families = sorted(families)
    path = Path(folder) / UPDATES
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {"families": {}}
    for family in families:
        data.setdefault("families", {}).setdefault(family, []).append(
            {"term": term, "reason": reason, "date": date.today().isoformat()})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return families


def explain(folder: Path, term: str, how: str, station: str = "", statement: str = "",
            docs: Path | None = None) -> dict[str, Any]:
    """Her later explanation in the setup chat of how she had a term: "used" (with a station or none, one sentence),
    "basic" or "no". It is stored like an answer to a profile question (asked now if it was never asked) and the
    families that ask for the term are marked for a CV and letter update."""
    from . import enrichment
    folder = Path(folder)
    docs = Path(docs or folder / "Job App Docs")
    choice = {"used": "yes", "yes": "yes", "basic": "basic", "no": "no"}.get(how)
    if choice is None:
        raise ValueError('How she had it is "used", "basic" or "no"')
    question = next((item for item in enrichment.open_questions(docs)
                     if _fold(term) in {_fold(word) for word in item.get("terms") or []}), None)
    if question is None:
        enrichment.write(folder, [{"kind": "skill", "topic": _fold(term), "terms": [term],
                                   "question": enrichment.skill_question(term), "stations": [],
                                   "source": "her explanation in the setup chat", "detail": enrichment.DETAIL,
                                   "status": "open"}], docs)
        question = next(item for item in enrichment.open_questions(docs)
                        if _fold(term) in {_fold(word) for word in item.get("terms") or []})
    record = enrichment.answer(folder, str(question["id"]), choice, station, statement, docs=docs)
    collect(folder, docs)
    return record


def after_run(folder: Path, config=None) -> dict[str, Any]:
    """After every daily run and every setup reading: refresh the list, ask the new terms once (same store as the
    enrichment proposals) and refresh the tracker sheet. No model, no tokens."""
    from . import enrichment
    folder = Path(folder)
    docs = Path(getattr(config, "job_documents_dir", "") or folder / "Job App Docs")
    terms = collect(folder, docs, config=config)
    try:
        enrichment.ensure_setting_questions(docs)   # occasional travel (D2), notice period, provisional salary
    except Exception:  # noqa: BLE001 - asked next time
        pass
    asked = {_fold(item) for item in enrichment._asked(docs)}
    ranked = [item for item in to_ask(terms) if _fold(item[0]) not in asked]
    proposals = [item for item in enrichment.propose(folder, docs, ad_rows=ranked) if item.get("kind") == "skill"]
    if proposals:
        enrichment.write(folder, proposals, docs)
        terms = collect(folder, docs, config=config)
    try:   # HQ review P2.9: the experience library is filled after the questions (no model)
        from .library import build as build_library
        build_library(folder, docs)
    except Exception:  # noqa: BLE001 - filled next time
        pass
    tracker = Path(getattr(config, "application_archive_dir", "") or folder / "Bewerbungen") / "Bewerbungs_Tracker.xlsx"
    written = write_tracker(tracker, terms, docs)
    return {"terms": len(terms), "asked_now": len(proposals),
            "open": sum(entry.get("status") == "open" for entry in terms.values()),
            "tracker": "updated" if written else "not updated (no tracker, or it is open in Excel)"}
