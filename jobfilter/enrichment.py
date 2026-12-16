"""Profile enrichment (HQ 14 Dec 14:30, item 2): what a person in her jobs has very likely done, asked once.

From her stations (their titles and lines) and from the ads of her CV families, the app proposes the tasks and tools
a person in such jobs has very likely had (for example Angebotserstellung, Auftragskoordination,
Reklamationsbearbeitung, Lieferterminabstimmung) and questions about her results (customers, volumes,
improvements). Nothing of it is hers until she answers:
- yes, at one of her stations (offered as choices), with one sentence on what she did: a confirmed fact of that
  station (nachweise.yaml, source her answer), used as experience there in every later job;
- yes without a station: a confirmed fact without a station, written only as general experience in the profile and
  the letter, never as a bullet under an employer;
- no: stored (profile_answers.yaml), never asked again; the writer keeps it as something she wants to learn.
Her answer is stored exactly as she gave it (its scope is never widened). An open proposal makes an ad term
"inferred" in the requirement table: never written as her history.

No model; nothing about one person in this file (the task lists are generic for kinds of jobs).
"""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import yaml

QUESTIONS = "profile_questions.yaml"
ANSWERS = "profile_answers.yaml"
READABLE = "Profile questions.md"
MAX_PROPOSALS = 40
# Kinds of jobs (by words of a station's title or lines) and what a person in them very likely did.
JOB_TASKS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (r"vertrieb|sales|innendienst|kundenbetreu|kundenservice|kundendienst|customer|account",
     ("Angebotserstellung", "Auftragskoordination", "Reklamationsbearbeitung", "Lieferterminabstimmung",
      "Bearbeitung von Kundenanfragen per Telefon und E-Mail", "Pflege von Kundenstammdaten",
      "Preis- und Konditionsverhandlungen", "Messebetreuung")),
    (r"einkauf|beschaffung|purchas|disposition|logistik",
     ("Bestellabwicklung", "Lieferantenkommunikation", "Terminüberwachung", "Bestandsführung", "Rechnungsprüfung")),
    (r"marketing|content|seo|social|kommunikation|business development|digital",
     ("Kampagnenplanung", "Erfolgsmessung mit Kennzahlen", "Newsletter", "Social-Media-Betreuung",
      "Budgetplanung", "Wettbewerbsanalyse")),
    (r"buchhalt|rechnungswesen|controlling|finanz",
     ("Kreditorenbuchhaltung", "Debitorenbuchhaltung", "Monatsabschluss", "Berichtswesen")),
    (r"assistenz|office|sekretariat|verwaltung|sachbearbeit",
     ("Terminplanung", "Korrespondenz", "Ablage und Dokumentenmanagement", "Protokollführung")),
)
# Result wordings a person in such jobs may have achieved (HQ 14 Dec 15:20, item 4): each is only a question; nothing
# of it is written before her yes, and then only as wide as she says it.
JOB_RESULTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (r"vertrieb|sales|innendienst|kundenbetreu|kundenservice|kundendienst|customer|account",
     ("Ausbau langfristiger Kundenbeziehungen", "Gewinnung neuer Kunden", "Steigerung von Umsatz oder Absatz",
      "Verkürzung von Bearbeitungs- oder Lieferzeiten")),
    (r"marketing|content|seo|social|kommunikation|business development|digital",
     ("Steigerung der Reichweite", "Mehr Anfragen oder Leads", "Aufbau einer neuen Marke oder eines neuen Angebots")),
    (r"einkauf|beschaffung|purchas|disposition|logistik",
     ("Senkung von Einkaufskosten", "Verbesserung der Liefertreue")),
)
RESULTS = ("Wie viele Kunden haben Sie bei {employer} betreut?",
           "Welche Mengen oder Umsätze haben Sie bei {employer} verantwortet?",
           "Was haben Sie bei {employer} verbessert (Abläufe, Zeiten, Kosten)?")


def _yaml(path: Path) -> dict:
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _fold(text: object) -> str:
    return " ".join(str(text or "").casefold().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue")
                    .replace("ß", "ss").split())


def stations(docs: Path) -> list[dict[str, str]]:
    """Her stations as choices: id, title, employer (from lebenslauf_daten.yaml)."""
    cv = _yaml(Path(docs) / "lebenslauf_daten.yaml")
    return [{"id": str(item.get("id") or ""), "title": str(item.get("title") or ""),
             "employer": str(item.get("employer") or "")}
            for item in cv.get("work") or [] if isinstance(item, Mapping) and item.get("id")]


def _her_text(docs: Path) -> str:
    parts = []
    for name in ("lebenslauf_daten.yaml", "nachweise.yaml"):
        try:
            parts.append((Path(docs) / name).read_text(encoding="utf-8"))
        except OSError:
            pass
    return _fold("\n".join(parts))


def _asked(docs: Path) -> set[str]:
    asked = {_fold(term) for item in _yaml(Path(docs) / ANSWERS).get("answers") or [] if isinstance(item, Mapping)
             for term in item.get("terms") or [item.get("topic")] if term}
    asked |= {_fold(term) for item in _yaml(Path(docs) / QUESTIONS).get("questions") or [] if isinstance(item, Mapping)
              for term in item.get("terms") or [] if term}
    # The Keywords window's "Not mine" list is the same store: a term marked there is never asked again.
    raw = _yaml(Path(docs) / "ats_not_mine.yaml").get("not_mine") or []
    for item in raw:
        forms = [item.get("concept"), *(item.get("forms") or [])] if isinstance(item, Mapping) else [item]
        asked |= {_fold(form) for form in forms if form}
    return asked


DETAIL = "Bei welcher Ihrer Stellen? Ein Satz, was Sie genau gemacht haben."


def skill_question(term: str) -> str:
    """The one question for a term the ads ask for: used in a job, basic knowledge, or no."""
    return (f"Die Anzeigen Ihrer Zielstellen nennen \u201e{term}\u201c. Haben Sie das in einer Stelle eingesetzt, "
            "kennen Sie es in Grundzügen, oder nein?")


def ad_terms(folder: Path, families: Iterable[str] = (), minimum: int = 1) -> list[tuple[str, int, str]]:
    """(term, eligible ads, kind) of tasks, tools, skills and methods the ads name and her files do not back, ranked
    by how many eligible ads a yes would help (the list "Skills the market asks for", out/market_skills.json)."""
    from . import marketskills
    return marketskills.to_ask(marketskills.collect(Path(folder), families=families), minimum)


def propose(folder: Path, docs: Path | None = None, ad_rows: Sequence[tuple[str, int, str]] | None = None) -> list[dict[str, Any]]:
    """The new proposals: likely tasks of her kinds of jobs, frequent ad terms, result questions; none she has in her
    files, answered or was asked before. Each offers her stations as choices."""
    folder = Path(folder)
    docs = Path(docs or folder / "Job App Docs")
    mine = stations(docs)
    her, asked = _her_text(docs), _asked(docs)
    proposals: list[dict[str, Any]] = []

    def add(term: str, kind: str, source: str, ask: str, where: Sequence[str]) -> None:
        key = _fold(term)
        if not key or key in asked or (len(key) >= 4 and key in her) or \
                sum(item["kind"] == kind for item in proposals) >= MAX_PROPOSALS:
            return
        asked.add(key)
        proposals.append({"kind": kind, "topic": key, "terms": [term], "question": ask, "stations": list(where),
                          "source": source, "detail": DETAIL,
                          "status": "open"})

    for station in mine:
        words = _fold(f"{station['title']} {station['employer']}")
        lines = _fold(" ".join(str(line) for item in _yaml(docs / "lebenslauf_daten.yaml").get("work") or []
                               if isinstance(item, Mapping) and str(item.get("id")) == station["id"]
                               for line in item.get("description") or []))
        for pattern, tasks in JOB_TASKS:
            if re.search(pattern, f"{words} {lines}"):
                for task in tasks:
                    add(task, "enrich", f"usual in jobs like \"{station['title']}\"",
                        f"Gehörte „{task}“ zu Ihren Aufgaben?", [station["id"]])
    for rank, (term, ads, kind) in enumerate(ad_rows if ad_rows is not None else ad_terms(folder), 1):
        add(term, "skill", f"a yes helps {ads} eligible ad(s) (rank {rank})", skill_question(term),
            [station["id"] for station in mine])
        if proposals and proposals[-1]["topic"] == _fold(term):
            proposals[-1]["helps_ads"] = ads
    for station in mine:
        words = _fold(f"{station['title']} {station['employer']}")
        for pattern, results in JOB_RESULTS:
            if re.search(pattern, words):
                for result in results:
                    add(result, "result", f"a usual result in jobs like \"{station['title']}\"",
                        f"Trifft \u201e{result}\u201c auf Ihre Arbeit bei {station['employer'] or station['title']} zu? "
                        "Wenn ja: was genau, mit Zahlen, wenn Sie welche haben.", [station["id"]])
    for station in mine:
        for text in RESULTS:
            ask = text.format(employer=station["employer"] or station["title"])
            add(ask, "result", "a result of hers makes the letter stronger", ask, [station["id"]])
    return proposals


def write(folder: Path, proposals: Sequence[Mapping[str, Any]], docs: Path | None = None) -> tuple[Path, Path]:
    """Adds the proposals to profile_questions.yaml (open questions stay as they are) and writes the readable list
    "Profile questions.md" with her stations as the choices."""
    folder = Path(folder)
    docs = Path(docs or folder / "Job App Docs")
    data = _yaml(docs / QUESTIONS)
    questions = list(data.get("questions") or [])
    used = {str(item.get("id")) for item in questions}
    for item in proposals:
        number = next(n for n in range(1, 1000) if f"P{n:02d}" not in used)
        used.add(f"P{number:02d}")
        questions.append({"id": f"P{number:02d}", **dict(item)})
    data.update({"questions": questions, "updated": date.today().isoformat()})
    data.setdefault("created", date.today().isoformat())
    (docs / QUESTIONS).write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    choices = stations(docs)
    named = {item["id"]: f"{item['title']} ({item['employer']})" for item in choices}
    lines = ["# Profile questions", "", f"Updated {date.today().isoformat()}. One answer each: yes or no. A yes needs the "
             "station (one of the choices below, or none) and one sentence on what she did, exactly as wide as she "
             "says it. A yes without a station is used only as general experience, never under an employer. A no is "
             "never asked again. The app's My search page shows the same questions.", "",
             "Her stations: " + "; ".join(f"{key} = {value}" for key, value in named.items()), ""]
    ordered = sorted((item for item in questions if str(item.get("status") or "open") == "open"),
                     key=lambda item: -int(item.get("helps_ads") or 0))
    for number, item in enumerate(ordered):
        if number == 30 and len(ordered) > 30:
            lines += ["", f"## More questions ({len(ordered) - 30}), after the first 30", ""]
        where = ", ".join(named.get(code, code) for code in item.get("stations") or []) or "any of her stations"
        lines.append(f"- {item['id']}. {item.get('question') or item.get('topic')} (offered stations: {where}; why asked: "
                     f"{item.get('source') or 'the ads'})")
    readable = folder / READABLE
    readable.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return docs / QUESTIONS, readable


def open_questions(docs: Path) -> list[dict[str, Any]]:
    """Open questions, the market questions ranked by how many eligible ads a yes would help (HQ review P2.8)."""
    found = [dict(item) for item in _yaml(Path(docs) / QUESTIONS).get("questions") or []
             if isinstance(item, Mapping) and str(item.get("status") or "open") == "open"]
    from .marketskills import not_a_skill
    found = [item for item in found if not (item.get("kind") == "skill" and item.get("terms")
                                            and all(not_a_skill(str(term)) for term in item["terms"]))]
    # 15 Dec: a general skill question is not shown when her files already back the term (the market list says
    # so), when a question at one of her stations asks about the same term, or when the "term" is a sentence of
    # an ad rather than a skill (more than five words, an example list).
    backed = _backed(Path(docs))
    stem = lambda text: re.sub(r"(en|e|n|s)$", "", re.sub(r"[\s\-]+", "", _fold(text)))  # noqa: E731
    at_station = {stem(term) for item in _yaml(Path(docs) / QUESTIONS).get("questions") or []
                  if isinstance(item, Mapping) and len(item.get("stations") or []) == 1
                  for term in item.get("terms") or []}

    def hidden(item: Mapping[str, Any]) -> bool:
        if item.get("kind") != "skill" or len(item.get("stations") or []) == 1 or not item.get("terms"):
            return False
        terms = [str(term) for term in item["terms"]]
        return all(_fold(term) in backed or stem(term) in at_station or len(term.split()) > 5
                   or re.search(r"z\.\s?b\.|\(", term, re.I) for term in terms)
    found = [item for item in found if not hidden(item)]
    helps = _helps(Path(docs))
    for item in found:
        if not item.get("helps_ads"):
            # HQ Monday test, item 10: every question is ranked by the ads its yes would help (out/market_skills.json)
            words = [_fold(term) for term in item.get("terms") or []] or [_fold(item.get("topic"))]
            item["helps_ads"] = max([helps.get(word, 0) for word in words if word] or [0])
    # a tie goes to the question more of her own prepared ads asked for (the Strategy test's count)
    return sorted(found, key=lambda item: (-int(item.get("helps_ads") or 0), -int(item.get("ads") or 0)))


def _backed(docs: Path) -> set[str]:
    """Folded terms the market list marks as backed by her files (in any family)."""
    import json as _json
    try:
        terms = _json.loads((Path(docs).parent / "out" / "market_skills.json").read_text(encoding="utf-8")).get("terms") or {}
    except (OSError, ValueError):
        return set()
    return {_fold(entry.get("term")) for entry in terms.values() if entry.get("status") == "backed"}


def _helps(docs: Path) -> dict[str, int]:
    """Folded term -> the eligible (else found) ads that ask for it, from the market list."""
    import json as _json
    try:
        terms = _json.loads((Path(docs).parent / "out" / "market_skills.json").read_text(encoding="utf-8")).get("terms") or {}
    except (OSError, ValueError):
        return {}
    found: dict[str, int] = {}
    for entry in terms.values():
        key = _fold(entry.get("term"))
        found[key] = found.get(key, 0) + int(entry.get("eligible") or 0) * 10 + int(entry.get("found") or entry.get("ads") or 0)
    return found


def open_terms(docs: Path) -> list[str]:
    """The terms of open task and tool proposals: an ad term among them is "inferred" (asked, not hers yet)."""
    return [str(term) for item in open_questions(docs) if item.get("kind") in {"enrich", "skill"} for term in item.get("terms") or []]


def confirmed_station_answers(docs: Path, evidence: Path | None = None) -> list[dict[str, Any]]:
    """Applicant-written experience, tied to the station she confirmed in the ledger."""
    facts = _yaml(evidence or docs / "nachweise.yaml")
    return [dict(row) for row in facts.get("entries") or [] if isinstance(row, Mapping)
            and row.get("confirmed") and row.get("tier") == "T1" and row.get("scope") == "station"
            and row.get("confirmed_in") == "profile questions" and row.get("station")
            and row.get("id") and row.get("statement")]


def relevant_station_answers(config, table: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    from .occurrence import fold, exact

    docs = Path(config.job_documents_dir)
    evidence = getattr(config, "evidence_path", None)
    terms = {str(row.get(key) or "") for row in table for key in ("term", "canonical")} - {""}
    wanted = {fold(term) for term in terms}
    return [item for item in confirmed_station_answers(docs, Path(evidence) if evidence else None)
            if wanted.intersection(fold(term) for term in item.get("terms") or [])
            or any(exact(term, item["statement"]) for term in terms)]


def _add_fact(docs: Path, entry: Mapping[str, Any]) -> str:
    """Appends one confirmed fact to nachweise.yaml (its text otherwise untouched) and returns its id."""
    facts_path = Path(docs) / "nachweise.yaml"
    facts = _yaml(facts_path)
    used = {str(item.get("id")) for item in facts.get("entries") or []}
    fact_id = next(f"P{n:02d}" for n in range(1, 1000) if f"P{n:02d}" not in used)
    try:
        text = facts_path.read_text(encoding="utf-8")
    except OSError:
        text = "entries:\n"
    block = yaml.safe_dump([{"id": fact_id, **dict(entry)}], allow_unicode=True, sort_keys=False, width=1000)
    root = yaml.compose(text)
    entries = next((value for key, value in root.value if key.value == "entries"), None) if root else None
    indent = "  "
    if isinstance(entries, yaml.SequenceNode):
        if not entries.flow_style:
            indent = " " * entries.start_mark.column
        elif not entries.value:
            # YAML writers commonly serialize a new, empty ledger as entries: [].
            text = text[:entries.start_mark.index] + text[entries.end_mark.index:]
    updated = text.rstrip("\n") + "\n" + "".join(indent + line + "\n" for line in block.splitlines())
    if not any(item.get("id") == fact_id for item in (yaml.safe_load(updated) or {}).get("entries") or []):
        raise ValueError("nachweise.yaml does not end with its entries list; the fact was not added")
    facts_path.write_text(updated, encoding="utf-8")
    return fact_id


def answer(folder: Path, qid: str, choice: str, station: str = "", statement: str = "", today: str = "",
           docs: Path | None = None, *, profile_path: Path | None = None,
           bank_path: Path | None = None) -> dict[str, Any]:
    """Her answer to one question. yes: a confirmed fact (with or without a station), her sentence as she gave it;
    no: stored and never asked again. Raises ValueError for a station that is not hers or a yes without a sentence."""
    folder = Path(folder)
    docs = Path(docs or folder / "Job App Docs")
    today = today or date.today().isoformat()
    data = _yaml(docs / QUESTIONS)
    questions = data.get("questions") or []
    question = next((item for item in questions if str(item.get("id")) == qid), None)
    if question is None:
        raise ValueError(f"No question {qid}")
    choice = {"used": "yes", "dont_know": "unknown", "weiss nicht": "unknown"}.get(choice, choice)
    # Codex review 4: a question may offer fixed options (asked neutrally; "unknown" and "no data" are answers too).
    options = {str(item.get("value")): item for item in question.get("options") or [] if isinstance(item, Mapping)}
    option = options.get(choice)
    if option is None and choice not in {"yes", "basic", "no", "unknown"}:
        raise ValueError("The answer is yes (used in a job), basic (basic knowledge), no, unknown"
                         + (" or one of: " + ", ".join(options) if options else ""))
    record: dict[str, Any] = {"topic": question.get("topic"), "terms": question.get("terms") or [], "answer": choice,
                              "date": today, "question": question.get("id")}
    if str(statement or "").strip():
        record["statement"] = " ".join(str(statement).split())   # her words, exactly as she gave them
    if station:
        record["station"] = station
    from .profilecheck import SALARY_ID
    if qid == SALARY_ID and choice == "yes":
        salary = record.get("statement", "")
        if not re.search(r"\d", salary):
            raise ValueError("Enter the confirmed yearly gross salary in euros")
        profile_path = profile_path or docs / "bewerberprofil.yaml"
        bank_path = bank_path or docs / "antworten.yaml"
        profile, bank = _yaml(profile_path), _yaml(bank_path)
        profile["salary"] = salary
        profile.pop("salary_status", None)  # Confirmation is recorded in profile_answers.yaml.
        bank.setdefault("facts", {})["salary"] = {"de": salary, "en": salary}
        for path, values in ((profile_path, profile), (bank_path, bank)):
            path.write_text(yaml.safe_dump(values, allow_unicode=True, sort_keys=False), encoding="utf-8")
    elif qid == SALARY_ID and choice == "basic":
        raise ValueError("Use yes with the confirmed amount, no, or unknown")
    elif option is not None or choice == "unknown":
        # An option or "unknown": stored as given, never asked again; a fact only for an option that states one,
        # in her words when she wrote a sentence, at the station she chose (or general), never wider.
        ids = {item["id"] for item in stations(docs)}
        if station and station not in ids:
            raise ValueError(f"The station must be one of hers: {', '.join(sorted(ids))}")
        fact_text = " ".join(str(statement or "").split()) or str((option or {}).get("statement") or "")
        if option is not None and option.get("fact") and fact_text:
            entry = {"station": station, "statement": fact_text, "tier": "T1",
                     "source": f"Auskunft der Person (Profilfrage {qid}: {choice}), {today}", "confirmed": today,
                     "confirmed_in": "profile questions", "terms": list(question.get("terms") or [])[:3],
                     "scope": "station" if station else "general"}
            record["fact"] = _add_fact(docs, entry)
        answers = _yaml(docs / ANSWERS)
        answers.setdefault("answers", []).append(record)
        (docs / ANSWERS).write_text(yaml.safe_dump(answers, allow_unicode=True, sort_keys=False), encoding="utf-8")
        question["status"] = "unknown" if choice == "unknown" else "answered"
        question["answer_option"] = choice
        (docs / QUESTIONS).write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
        return record
    if qid == SALARY_ID:
        pass  # Salary is personal data, never an employment fact.
    elif question.get("kind") == "setting":
        # A question about her wishes (D2: occasional travel), not about her experience: no fact, only the answer.
        if choice == "basic":
            raise ValueError("The answer is yes or no")
        if str(statement or "").strip():
            record["statement"] = " ".join(str(statement).split())
    elif choice == "yes":
        ids = {item["id"] for item in stations(docs)}
        if station and station not in ids:
            raise ValueError(f"The station must be one of hers: {', '.join(sorted(ids))}")
        if not str(statement or "").strip():
            raise ValueError("A yes needs one sentence on what she did")
        entry = {"station": station, "statement": " ".join(str(statement).split()), "tier": "T1",
                 "source": f"Auskunft der Person (Profilfrage {qid}), {today}", "confirmed": today,
                 "confirmed_in": "profile questions", "terms": list(question.get("terms") or [])[:3],
                 "scope": "station"}
        if not station:
            entry["scope"] = "general"   # never a bullet under an employer
        fact_id = _add_fact(docs, entry)
        record.update({"fact": fact_id, "station": station})
    if choice == "basic" and question.get("kind") != "setting":
        # Basic knowledge (tier T2): never written as experience, never under an employer.
        terms = list(question.get("terms") or [])[:3]
        sentence = " ".join(str(statement or "").split()) or f"Grundkenntnisse in {', '.join(terms) or question.get('topic')}."
        record.update({"fact": _add_fact(docs, {"station": "", "statement": sentence, "tier": "T2",
                                                "source": f"Auskunft der Person (Profilfrage {qid}), {today}",
                                                "confirmed": today, "confirmed_in": "profile questions",
                                                "terms": terms, "scope": "general"}), "station": ""})
    answers = _yaml(docs / ANSWERS)
    answers.setdefault("answers", []).append(record)
    (docs / ANSWERS).write_text(yaml.safe_dump(answers, allow_unicode=True, sort_keys=False), encoding="utf-8")
    question["status"] = choice
    (docs / QUESTIONS).write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    if qid != SALARY_ID and choice != "no" and question.get("kind") != "setting":
        # The families whose ads ask for the term get their CV and letter updated by setup.
        try:
            from . import marketskills
            record["families_to_update"] = sorted({family for term in question.get("terms") or []
                                                   for family in marketskills.mark_update(folder, str(term),
                                                                                          f"{choice} ({qid})", docs=docs)})
        except Exception:  # noqa: BLE001 - the answer is stored either way
            record["families_to_update"] = []
    return record


TRAVEL_TOPIC = "occasional travel"


def ensure_setting_questions(docs: Path) -> int:
    """D2 (Farzad, 14 Dec 23:20) and HQ Monday test item 10: the questions about her wishes and facts the ads need,
    asked once: occasional travel, her notice period when her file has none, her provisional salary."""
    docs = Path(docs)
    asked = {_fold(item.get("topic")) for item in _yaml(docs / QUESTIONS).get("questions") or [] if isinstance(item, Mapping)}
    asked |= {_fold(item.get("topic")) for item in _yaml(docs / ANSWERS).get("answers") or [] if isinstance(item, Mapping)}
    profile = _yaml(docs / "bewerberprofil.yaml")
    new = []
    if TRAVEL_TOPIC not in asked:
        new.append({"kind": "setting", "topic": TRAVEL_TOPIC, "terms": [],
                    "question": "Sie schließen Reisetätigkeit aus. Gilt das auch für gelegentliche Kundenbesuche oder "
                                "wenige Messe- oder Veranstaltungstage im Jahr? Ja = solche Stellen sind in Ordnung.",
                    "stations": [], "source": "ads with occasional customer visits or event days", "detail": "",
                    "status": "open", "helps_ads": 50})
    if "notice period" not in asked and not str(profile.get("notice_period") or "").strip():
        new.append({"kind": "setting", "topic": "notice period", "terms": [],
                    "question": "Wie lang ist Ihre Kündigungsfrist (z. B. keine, 4 Wochen, 3 Monate)? Antworten Sie mit "
                                "Ja und schreiben Sie die Frist als Satz.", "stations": [], "detail": "",
                    "source": "application forms ask for it", "status": "open", "helps_ads": 40})
    if "salary" not in asked and str(profile.get("salary_status") or "provisional") == "provisional" and \
            profile.get("salary_expectation"):
        new.append({"kind": "setting", "topic": "salary", "terms": [],
                    "question": f"Ihre Gehaltsvorstellung steht vorläufig bei {profile.get('salary_expectation')}. "
                                "Stimmt sie? Ja = bestätigt; Nein = bitte neue Zahl als Satz.", "stations": [],
                    "detail": "", "source": "forms and letters print it", "status": "open", "helps_ads": 30})
    if new:
        write(docs.parent, new, docs)
    return len(new)


def occasional_travel_answer(docs: Path) -> bool | None:
    """Her answer to the occasional-travel question: True, False, or None while open (the question is then asked)."""
    docs = Path(docs)
    for item in _yaml(docs / ANSWERS).get("answers") or []:
        if isinstance(item, Mapping) and _fold(item.get("topic")) == TRAVEL_TOPIC:
            return str(item.get("answer")) == "yes"
    try:
        ensure_setting_questions(docs)
    except Exception:  # noqa: BLE001 - the question waits for the next run
        pass
    return None
