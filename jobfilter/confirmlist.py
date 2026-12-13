"""Confirm by exception (Fast Setup, 2026-12-04): the person reads one list once and corrects what is wrong.

Facts a document backs (the old CV, a reference, a transcript or certificate, a LinkedIn or Xing profile saved as
PDF, a public repository) go into one list: the person reads it once and corrects it. Asked one by one are only facts
without any source (not from a document and not yet confirmed by the person), facts with a number (where the number
comes from) and conflicts between sources. Tools, methods and skills are one list too, each shown with its proposed
level and the line it comes from: applied when a job or project line names it as used (whole words), else the level
the CV gives it in its skills list; a tool the CV names without any level is asked one by one, never basic by
default (Setup for anyone, 2026-12-11). The person changes the exceptions, at the three levels applied, basic and no. A fact confirmed in the list counts as confirmed
by the person and is marked so (``confirmed_in: list``); a fact the person was not sure of stays unconfirmed and is
never printed. Rules and data only: no model, no network.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any, Iterable, Mapping

from .germantext import fold, number_of, numbers, same_value
from .ledger import CAUTION

DROPPED = {"UNSUPPORTED", "CONTRADICTED"}
LEVELS = ("applied", "basic", "no")
LEVEL_WORDS = {"applied": "Angewandt", "basic": "Grundkenntnisse", "no": "Nein"}
_WORD_ONLY = re.compile(r"^(?:auskunft der person|angabe der person|laut person|antwort der person)", re.IGNORECASE)
_PROFILE = re.compile(r"(?:linkedin|xing)-profil|^github\b", re.IGNORECASE)

# The one box of the list: at most four questions, each about one part of the list.
LIST_QUESTIONS = {
    "details": {"question": "Are your details, jobs, schools and dates in this list right?", "options": ["Ja", "Korrektur"],
                "example": "Korrektur: das Praktikum endete im August"},
    "facts": {"question": "Is everything you did, as listed here, right?", "options": ["Ja", "Korrektur"],
              "example": "Korrektur: die Berichte habe ich nicht allein gebaut"},
    "tools": {"question": "Is the level of each tool and skill right?", "options": ["Ja", "Ändern"],
              "example": "Ändern: Excel nur Grundkenntnisse"},
}
NUMBER_QUESTION = {"options": ["Ein Dokument zeigt es", "Aus meinem Lebenslauf", "Meine Schätzung", "Kann ich nicht belegen",
                               "Die Zahl stimmt nicht"], "example": "Meine Schätzung"}
NUMBER_ANSWERS = {"verifiable": "Ein Dokument zeigt es", "from-cv": "Aus meinem Lebenslauf", "estimate": "Meine Schätzung",
                  "cannot-confirm": "Kann ich nicht belegen", "wrong": "Die Zahl stimmt nicht", "unsure": "Nicht sicher"}
FACT_QUESTION = {"options": ["Ja", "Nein", "Nicht sicher"], "example": "Ja"}


class ConfirmError(ValueError):
    """An answer that cannot be written; the message says why."""


def _text(value: Any) -> str:
    return " ".join(str(value if value is not None else "").split())


def _items(value: Any) -> list[str]:
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    return [_text(part) for part in value or [] if _text(part)]


def row_id(row: Mapping[str, Any]) -> str:
    return _text(row.get("evidence_id") or row.get("id"))


def statement(row: Mapping[str, Any]) -> str:
    return _text(row.get("statement") or row.get("claim"))


def sources(row: Mapping[str, Any]) -> list[str]:
    return [part.strip() for field in ("source_file", "source") for part in re.split(r";", _text(row.get(field))) if part.strip()]


def backed(row: Mapping[str, Any]) -> bool:
    """A document backs the fact: the old CV, a reference, a certificate, a profile saved as PDF or a public
    repository, not only the person's word."""
    return any(not _WORD_ONLY.search(part) for part in sources(row))


def numbers_of(row: Mapping[str, Any]) -> list[dict[str, str]]:
    """Every number of the fact: the tagged ones, then any number of the statement without a tag. A number word
    ("zwei") is a number like its digits, and "3,66 Mio. €" is one number with its unit: a tag "3,66" with the unit
    "Mio. €" is that number (Setup for anyone, 2026-12-11)."""
    found = [{"value": _text(item.get("value")), "unit": _text(item.get("unit")), "provenance": _text(item.get("provenance")).casefold(),
              "answered": _text(item.get("answered"))}
             for item in row.get("numbers") or [] if isinstance(item, Mapping)]
    listed = {fold(item["value"]) for item in found}
    values = [value for item in found if (value := number_of(item["value"], item["unit"])[0]) is not None]
    for number in numbers(statement(row), words=True):
        if fold(number.text) in listed or fold(number.text.replace("%", "").strip()) in listed:
            continue
        if any(same_value(number.value, value) for value in values):
            continue
        found.append({"value": number.text, "unit": number.unit, "provenance": "", "answered": ""})
        values.append(number.value)
    return found


def split(rows: Iterable[Mapping[str, Any]]) -> dict[str, list[Mapping[str, Any]]]:
    """The facts by how the person confirms them: list (read once), numbers, conflicts, no_source (one by one);
    unclear (left unclear, never printed), done (confirmed, or not sure: never asked again), dropped (the audit)."""
    found: dict[str, list] = {key: [] for key in ("list", "numbers", "conflicts", "no_source", "unclear", "done", "dropped")}
    for row in rows:
        audit = _text(row.get("audit_status")).upper()
        if audit in DROPPED:
            found["dropped"].append(row)
        elif audit == "AMBIGUOUS" or _text(row.get("tier")).upper() == "U":
            found["unclear"].append(row)
        elif _text(row.get("confirmed_by_person")) or _text(row.get("declined_by_person")):
            found["done"].append(row)
        elif _text(row.get("conflict")):
            found["conflicts"].append(row)
        elif numbers_of(row):
            found["numbers"].append(row)
        elif not backed(row):
            found["no_source"].append(row)
        else:
            found["list"].append(row)
    return found


# ------------------------------------------------------------------------------------------------- tools

# The level a CV gives a tool in its skills list, in the CV's own words (Setup for anyone, 2026-12-11). A stage 2 row
# keeps those words in ``level_in_cv``; basic words make basic knowledge, any higher level the CV states makes
# applied, and a CV that names a tool without a level gives no proposal: the person is asked.
BASIC_WORDS = re.compile(r"grundkenntnis|grundlagen|basiskenntnis|basiswissen|erste (?:kenntnis|erfahrung)|anfaeng|einsteiger|"
                         r"\bbasic|beginner|elementary|\bbasis\b", re.IGNORECASE)
HIGHER_WORDS = re.compile(r"sehr gut|\bgut\b|\bgute|fortgeschritten|experte|expert|verhandlungssicher|fliessend|\bsicher|routiniert|"
                          r"fundiert|umfassend|vertieft|profund|souveraen|advanced|proficient|fluent|very good|\bgood|"
                          r"\b[3-5]\s*/\s*5\b|\b[4-5]\s*von\s*5\b", re.IGNORECASE)


def level_in_cv(text: object) -> str:
    """applied, basic or "" (no level) for the words a CV puts next to a tool ("sehr gut", "Grundkenntnisse")."""
    folded = fold(text)
    if not folded.strip():
        return ""
    if BASIC_WORDS.search(folded):
        return "basic"
    if HIGHER_WORDS.search(folded):
        return "applied"
    return ""


def _known(text: str, tools: Iterable[str]):
    from .profiles import _Known
    return _Known(text, tools, whole_words=True)


def _line(row: Mapping[str, Any]) -> str:
    """The source line of a fact as the list shows it: the excerpt of its document, else its statement, with its id."""
    excerpt = _text(row.get("source_excerpt")) or statement(row)
    where = "; ".join(sources(row))
    return f"{row_id(row)}: {excerpt}" + (f" ({where})" if where else "")


def tool_items(rows: Iterable[Mapping[str, Any]], cv: Mapping[str, Any] | None = None,
               profile_questions: Iterable[Mapping[str, Any]] = ()) -> dict[str, dict[str, Any]]:
    """Every tool, method and skill of the facts, the CV data and the profiles, with its proposed level and the line it
    comes from (Setup for anyone, 2026-12-11): applied when a job or project line (a fact of a work or study station)
    names it as used, whole words only ("Word" is not in "Keyword"); else the level the CV gives it in its skills
    list (``level_in_cv`` of its row, or a basic-knowledge fact); else no proposal (``default`` ""), and the person
    is asked: a tool without a level is never basic by default."""
    rows = [row for row in rows if _text(row.get("audit_status")).upper() not in DROPPED | {"AMBIGUOUS"}]
    lines = [row for row in rows if _text(row.get("tier")).upper() == "T1" and _text(row.get("station"))]
    readers = [(row, _known(statement(row), _items(row.get("tools")) + _items(row.get("method")) + _items(row.get("skills"))))
               for row in lines]
    items: dict[str, dict[str, Any]] = {}

    def entry(name: str, where: str) -> dict[str, Any]:
        key = next((item for item in items if fold(item) == fold(name)), name)
        return items.setdefault(key, {"facts": [], "basic_facts": [], "skills": [], "in_cv": False, "profile": "",
                                      "where": where, "levels": []})

    for row in rows:
        names = _items(row.get("tools")) + _items(row.get("method")) + _items(row.get("skills"))
        for name in names:
            item = entry(name, "facts")
            (item["basic_facts"] if _text(row.get("tier")).upper() == "T2" else item["skills"]).append(row_id(row))
            if _text(row.get("level_in_cv")):
                item["levels"].append(row)
    for skill in (cv or {}).get("skills") or []:
        entry(str(skill), "cv")["in_cv"] = True
    for question in profile_questions:
        if question.get("kind") == "skill" and not question.get("answered"):
            entry(str(question.get("skill") or question["row"]["claim"]), "profile")["profile"] = str(question["id"])
    by_id = {row_id(row): row for row in rows}
    for name, item in items.items():
        named = [row for row, reader in readers if reader.has(name)]
        item["facts"] = list(dict.fromkeys(row_id(row) for row in named))
        stated = [(row, level_in_cv(row.get("level_in_cv"))) for row in item["levels"]]
        stated = [(row, level) for row, level in stated if level]
        if named:
            item["default"], item["source"] = "applied", _line(named[0])
            item["why"] = "named in what you did: " + ", ".join(item["facts"])
        elif stated:
            row, level = stated[0]
            item["default"], item["source"] = level, _line(row)
            item["why"] = f"your CV says \"{_text(row.get('level_in_cv'))}\""
        elif item["basic_facts"]:
            item["default"], item["source"] = "basic", _line(by_id[item["basic_facts"][0]])
            item["why"] = "basic knowledge in your documents: " + ", ".join(item["basic_facts"])
        else:
            item["default"] = ""
            item["source"] = (_line(by_id[item["skills"][0]]) if item["skills"] else
                              "the skills list of your CV" if item["in_cv"] else "the skills of your profile" if item["profile"] else "")
            item["why"] = ("only in the skills list of your CV, without a level" if item["in_cv"] else
                           "only in the skills of your profile, without a level" if item["profile"] else
                           "named without a job, a project or a level")
    return items


def tool_question(name: str, item: Mapping[str, Any]) -> dict[str, Any]:
    """The question for a tool or skill without a proposed level: asked one by one, never answered by the list's Ja."""
    return {"kind": "tool", "id": name, "question": f"How well do you know {name}? ({item.get('why')})",
            "options": [LEVEL_WORDS[level] for level in LEVELS], "example": LEVEL_WORDS["applied"],
            "source": item.get("source") or ""}


# ------------------------------------------------------------------------------------------------- answers

def _today(day: str = "") -> str:
    return day or date.today().isoformat()


def _confirm_row(row: dict, how: str, day: str) -> None:
    row["confirmed_by_person"] = _today(day)
    row["confirmed_in"] = how


def _find(rows: list[dict], fact_id: str) -> dict:
    row = next((row for row in rows if row_id(row) == fact_id), None)
    if row is None:
        raise ConfirmError(f"{fact_id} is not a fact of the ledger")
    return row


def accept_facts(rows: list[dict], *, wrong: Iterable[str] = (), day: str = "") -> tuple[int, list[str]]:
    """The person read the list and said it is right, apart from ``wrong`` (facts they corrected: unclear, never
    printed, until Claude writes them as the person says and asks once). Returns (confirmed, notes)."""
    wrong = set(wrong)
    listed = split(rows)["list"]
    unknown = sorted(wrong - {row_id(row) for row in listed})
    if unknown:
        raise ConfirmError(f"not in the list: {', '.join(unknown)}")
    count = 0
    notes = []
    for row in listed:
        if row_id(row) in wrong:
            row["audit_status"] = "AMBIGUOUS"
            row["notes"] = (_text(row.get("notes")) + f" The person corrected it in the list on {_today(day)}.").strip()
            notes.append(f"{row_id(row)}: corrected by the person; write it as they say and ask once (Is this right?)")
        else:
            _confirm_row(row, "list", day)
            count += 1
    return count, notes


def answer_number(rows: list[dict], fact_id: str, value: str, answer: str, *, day: str = "") -> str:
    """The person's answer to "Where does '<number>' come from?" for one number of one fact."""
    row = _find(rows, fact_id)
    if answer not in NUMBER_ANSWERS:
        raise ConfirmError(f"answer must be one of {', '.join(NUMBER_ANSWERS)}")
    if answer == "wrong":
        row["audit_status"] = "AMBIGUOUS"
        row["notes"] = (_text(row.get("notes")) + f" The person said {value} is wrong on {_today(day)}.").strip()
        return f"{fact_id}: the number {value} is wrong; the fact is unclear and never printed until corrected"
    if answer == "unsure":
        row["declined_by_person"] = _today(day)
        return f"{fact_id}: the person is not sure; never printed, not asked again"
    tagged = [dict(item) for item in row.get("numbers") or [] if isinstance(item, Mapping)]
    target = next((item for item in tagged if fold(_text(item.get("value"))) == fold(value)), None)
    if target is None:
        found = next((item for item in numbers_of(row) if fold(item["value"]) == fold(value)), None)
        if found is None:
            raise ConfirmError(f"{fact_id} has no number {value}")
        target = {"value": found["value"].replace("%", "").strip(), "unit": found["unit"], "provenance": ""}
        tagged.append(target)
    if answer == "verifiable" and not backed(row):
        raise ConfirmError(f"{fact_id}: only a document makes a number verifiable; ask the person to add it to the folder, "
                           "or take their other answer (from-cv, estimate, cannot-confirm)")
    before = _text(target.get("provenance")).casefold()
    if before in CAUTION and CAUTION[answer] < CAUTION[before]:
        raise ConfirmError(f"{fact_id}: {value} is tagged {before}; the person's answer may only make it more cautious")
    target["provenance"] = answer
    target["answered"] = _today(day)
    row["numbers"] = tagged
    if all(item["answered"] for item in numbers_of(row)):
        _confirm_row(row, "question", day)
        return f"{fact_id}: {value} is {answer}; the fact is confirmed"
    return f"{fact_id}: {value} is {answer}"


def answer_fact(rows: list[dict], fact_id: str, answer: str, *, day: str = "") -> str:
    """The person's answer to "Is this right: <fact>?" (a fact without a source, or a conflict Claude has settled)."""
    row = _find(rows, fact_id)
    if answer == "yes":
        if numbers_of(row) and not all(item["answered"] for item in numbers_of(row)):
            raise ConfirmError(f"{fact_id} has a number: ask where it comes from (number) first")
        row.pop("conflict", None)
        _confirm_row(row, "question", day)
        return f"{fact_id} confirmed"
    if answer == "no":
        row["audit_status"] = "AMBIGUOUS"
        row["notes"] = (_text(row.get("notes")) + f" The person said it is not right on {_today(day)}.").strip()
        return f"{fact_id}: not right; unclear and never printed"
    if answer == "unsure":
        row["declined_by_person"] = _today(day)
        return f"{fact_id}: the person is not sure; never printed, not asked again"
    raise ConfirmError("answer must be yes, no or unsure")


def apply_level(rows: list[dict], cv: dict | None, name: str, level: str, *, source: str = "", day: str = "") -> list[str]:
    """The effect of an answer for one tool (as tools/confirm_items.py set): basic or no turns the facts that claim it
    as used into unclear ones; basic adds one basic-knowledge fact when none names it; with CV data, basic and no take
    it out of the skills."""
    changed = []
    if level in ("basic", "no"):
        for row in rows:
            names = [fold(item) for item in _items(row.get("tools")) + _items(row.get("method")) + _items(row.get("skills"))]
            tier = _text(row.get("tier")).upper()
            if fold(name) in names and (tier == "T1" or (level == "no" and tier == "T2")):
                row["audit_status"] = "AMBIGUOUS"
                row["notes"] = (_text(row.get("notes")) + f" The person said {LEVEL_WORDS[level]} for {name} on "
                                f"{_today(day)}: reword without it or leave it out.").strip()
                changed.append(row_id(row))
        has_basic = any(_text(row.get("tier")).upper() == "T2" and fold(name) in [fold(item) for item in _items(row.get("tools"))]
                        and _text(row.get("audit_status")).upper() not in DROPPED | {"AMBIGUOUS"} for row in rows)
        if level == "basic" and not has_basic:
            rows.append(basic_row(rows, name, source=source, day=day))
            changed.append(rows[-1]["evidence_id"])
        if cv is not None and any(fold(str(skill)) == fold(name) for skill in cv.get("skills") or []):
            cv["skills"] = [skill for skill in cv["skills"] if fold(str(skill)) != fold(name)]
            changed.append("skills of the CV data")
    return changed


def basic_row(rows: list[dict], name: str, *, source: str = "", day: str = "") -> dict:
    ids = [row_id(row) for row in rows]
    prefix = next((value.rstrip("0123456789") for value in ids if value and "-" not in value), "E")
    numbers_used = [int(value[len(prefix):]) for value in ids if value.startswith(prefix) and value[len(prefix):].isdigit()]
    width = max((len(value) - len(prefix) for value in ids if value.startswith(prefix)), default=3)
    today = _today(day)
    return {"evidence_id": f"{prefix}{(max(numbers_used) + 1) if numbers_used else 1:0{width}d}", "station": "",
            "claim": f"Grundkenntnisse in {name}.", "tier": "T2", "tools": [name], "numbers": [],
            "source": f"{source + '; ' if source else ''}Liste, von der Person bestätigt, {today}", "audit_status": "VERIFIED",
            "confirmed_by_person": today, "confirmed_in": "list"}


def stations(cv: Mapping[str, Any] | None) -> list[dict[str, str]]:
    """The jobs, schools and degrees of the CV data as the list shows them: id, kind, what, when."""
    found = []
    for kind in ("work", "education"):
        for item in (cv or {}).get(kind) or []:
            what = (f"{item.get('title', '')}, {item.get('employer', '')}" if kind == "work"
                    else " ".join(str(value) for value in (item.get("degree"), item.get("field")) if value) + f", {item.get('school', '')}")
            current = str(item.get("current")).casefold() in ("true", "yes")
            when = f"{item.get('start', '')} – {'heute' if current else item.get('end', '')}".strip(" –")
            found.append({"id": str(item.get("id") or ""), "kind": kind, "what": what, "when": when})
    return found


def stations_open(cv: Mapping[str, Any] | None, recorded: Mapping[str, Any]) -> list[dict[str, str]]:
    """The stations the person has not confirmed yet: new ones, and ones whose title, place or dates changed since
    (``recorded``: the stations of confirmations.yaml). Ask once: a station confirmed in a list is not shown again."""
    found = []
    for item in stations(cv):
        seen = recorded.get(item["id"]) if item["id"] else None
        if not (isinstance(seen, Mapping) and seen.get("what") == item["what"] and seen.get("when") == item["when"]):
            found.append(item)
    return found


def record_stations(recorded: dict[str, Any], cv: Mapping[str, Any] | None, *, how: str, day: str = "") -> int:
    """Remember the stations the person confirmed (``how``: list, or earlier for those an earlier setup approved)."""
    count = 0
    for item in stations(cv):
        if item["id"]:
            recorded[item["id"]] = {"what": item["what"], "when": item["when"], "date": _today(day), "how": how}
            count += 1
    return count


def check(rows: Iterable[Mapping[str, Any]], items: Mapping[str, Mapping[str, Any]], answered: Mapping[str, Any]) -> list[str]:
    """What is still open: facts of the list or one by one without the person's answer, tools without a level."""
    found = split(rows)
    problems = []
    if found["list"]:
        problems.append("the list is not confirmed yet: " + ", ".join(row_id(row) for row in found["list"]))
    for key, what in (("numbers", "a number without the person's answer"), ("conflicts", "a conflict between sources"),
                      ("no_source", "a fact without any source")):
        if found[key]:
            problems.append(f"{what}: " + ", ".join(row_id(row) for row in found[key]))
    done = {fold(name) for name in answered}
    missing = [name for name in items if fold(name) not in done]
    if missing:
        problems.append("tools and skills without a level: " + ", ".join(missing))
    return problems
