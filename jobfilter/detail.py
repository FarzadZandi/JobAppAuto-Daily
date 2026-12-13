"""Detail agent for the setup guide (Story Agent, step 1): what an experience still lacks, and the one question to
ask next.

The person gives a small real detail; the guide chat asks for the missing facts, one question at a time, and every
answer the person confirms becomes a new entry of the evidence ledger (``Job App Docs/nachweise.yaml``, the schema of
``jobfilter/ledger.py``, unchanged). Nothing here calls a model or a network: the questions run in the guide chat
(guide stage 5b), so the app spends no tokens on them.

An experience is a T1 or U entry of the ledger that is not a certificate, a language or basic knowledge, together
with the details the person added later: entries whose id is the experience's id, a hyphen and the facet
("N04-result", "N04-situation-2"). Seven facets: situation, task, action (the person's own), result, number, tool and
time span. A facet is covered by a detail entry of that facet, by a cue in the experience's statements ("bisher",
"Ziel", "senkte", a year), by its numbers and tools, or because the person said there is nothing to add. Tier U
entries are never printed: for them the agent asks what the person did themselves, and only the answer, a new T1
entry, can be used. Basic knowledge (T2) is never told as applied experience, so T2 entries are no experiences.

Question order after leansii/vouch-skills' record workflow (MIT, design only, no code copied): an entry the person
has not confirmed is confirmed first, then one open question in the person's own words, then at most four
follow-ups for the facets still missing, one at a time; every number gets its provenance from the person; a detail
is shown to the person before it is saved. Which experience comes first and which gaps are asked after
varunr89/resume-tailoring-skill (MIT, design only): experiences are ranked by how well they serve the
requirements of the person's target ads (``requirements.py``, ``tailoring.match``), and a must-have that no
evidence backs is asked as done, similar, only learned or not at all, never assumed (THIRD_PARTY_NOTICES.md).

A new detail is checked twice before it is written: against the ledger without it (employers, titles, dates,
schools, degrees, certificates, language levels and basic-knowledge tools must fit what is already known; its own
words cannot back themselves), and with it (every number has its provenance, an estimate keeps "etwa" or "rund").
An entry the person cannot confirm is written with an empty ``confirmed`` and is never printed.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .germantext import clean, fold, numbers, same_value, tokens

FACETS = ("situation", "task", "action", "result", "number", "tool", "time")
ASK_ORDER = ("action", "result", "number", "situation", "task", "tool", "time")
CONTEXT_FACETS = frozenset({"situation", "task", "time"})  # story context: never a CV bullet on its own
STORY_FACETS = ("situation", "task", "action", "result")
MAX_FOLLOW_UPS = 4        # after the open question (vouch-skills: at most three or four questions)
RELEVANT = 0.05           # an experience below this serves none of the ads' requirements
GAP_FLOOR = 60            # a must-have whose best evidence stays below this confidence is a gap
DETAIL_ID = re.compile(r"^(?P<seed>.+?)-(?P<facet>situation|task|action|result|number|tool|time)(?:-(?P<n>\d+))?$",
                       re.IGNORECASE)
PERSON_SOURCE = "Auskunft der Person, {day}"
PROVENANCE_OPTIONS = {   # the answer options of guide stage 2 for "Where does this number come from?"
    "Ein Dokument zeigt es": "verifiable", "Aus meinem Lebenslauf": "from-cv", "Meine Schätzung": "estimate",
    "Kann ich nicht belegen": "cannot-confirm",
}

# Cues in folded text (lower case, ä -> ae). A cue covers a facet; it never adds a fact.
SITUATION = re.compile(
    r"\b(?:bisher|zuvor|vorher|bis dahin|bis zu diesem zeitpunkt|urspruenglich|anfangs|zu beginn|manuell|von hand|"
    r"haendisch|ausgangslage|ausgangspunkt|problem\w*|herausforderung\w*|engpass\w*|weil|aufgrund|wegen|fehlte|"
    r"fehlten|uneinheitlich\w*|fehleranfaellig\w*|aufwendig\w*|aufwaendig\w*|zeitaufwendig\w*|zeitaufwaendig\w*|"
    r"verzoeger\w*|rueckstand|anlass|nach (?:der|einer) (?:umstellung|einfuehrung|fusion))\b")
TASK = re.compile(
    r"\b(?:aufgabe|aufgaben|ziel|ziele|zielsetzung|auftrag|beauftragt\w*|verantwortlich\w*|zustaendig\w*|sollte|"
    r"sollten)\b|\bum\b(?:\s+\S+){1,8}?\s+zu\b")
RESULT = re.compile(
    r"\b(?:dadurch|sodass|so dass|ergebnis\w*|fuehrte zu|ermoeglicht\w*|grundlage fuer|verkuerz\w*|senkte\w*|"
    r"senkt|steiger\w*|erhoeh\w*|reduzier\w*|verbesser\w*|beschleunig\w*|spart|sparte\w*|spar(?:en|t) damit|"
    r"halbier\w*|verdoppel\w*|gewonnen|gewann|eingefuehrt|freigegeben|uebernommen)\b|"
    r"\b(?:wird|werden|wurde|wurden)\s+(?:\S+\s+){0,4}(?:genutzt|eingesetzt|verwendet|uebernommen)\b")
TIME = re.compile(
    r"\b(?:(?:19|20)\d\d|seit|innerhalb|binnen|waehrend|monatlich\w*|woechentlich\w*|taeglich\w*|jaehrlich\w*|"
    r"quartal\w*|semester\w*|pro (?:tag|woche|monat|quartal|semester|jahr)|jeden (?:tag|monat)|jede woche|"
    r"(?:\d+|ein|einen|eine|zwei|drei|vier|fuenf|sechs|sieben|acht|neun|zehn|zwoelf)\s+"
    r"(?:tage|tagen|wochen|monate|monaten|jahre|jahren|tag|woche|monat|jahr))\b")
TEAM = re.compile(
    r"\b(?:mitarbeit|arbeitete\s+(?:\S+\s+){0,8}mit|wirkte\s+(?:\S+\s+){0,8}mit|unterstuetzte|unterstuetzung|"
    r"im team|gemeinsam|beteiligt\w*|half|halfen|wir|unser\w*|teil des)\b|\bmit\.?$")
# Verbs a ledger statement starts with in the third person ("Prüft", "Baut", "Stimmt ... ab"); past tense ("-te")
# and "-iert" forms are read from their ending.
ACTION_STEMS = (
    "pruef", "bau", "stimm", "erstell", "analys", "automatis", "bereinig", "verkuerz", "arbeit", "bereit", "betreu",
    "senk", "nutz", "dokument", "pfleg", "entwick", "implement", "programmier", "modell", "visualis", "praesent",
    "koordin", "leit", "organis", "plan", "schul", "optim", "fuehr", "schrieb", "schreib", "berechn", "bewert",
    "vergleich", "recherch", "sammel", "sammle", "erheb", "befrag", "auswert", "aufbau", "richt", "steuer", "moderier",
    "verhandel", "verhandl", "beriet", "berat", "unterricht", "lehr", "tutor", "pruefte", "teste", "test", "validier",
    "migr", "integr", "konzip", "gestalt", "erarbeit", "ueberarbeit", "ueberwach", "kontroll", "verwalt", "beschaff",
    "kalkul", "budget", "abstimm", "kommunizi", "vertrat", "vertret", "uebersetz", "betreib", "wart",
)
NOT_EXPERIENCE = re.compile(r"\b(?:zertifikat\w*|teilnahmebescheinigung|grundkenntnisse|sprachzertifikat|"
                            r"muttersprache|goethe\w*|telc|toefl|ielts|cambridge|testdaf)\b")
BACK_REFERENCE = re.compile(r"^(?:dadurch|damit|dies|das|so|hierdurch|diese|dieser|dieses|davon|daraus|danach)\b",
                            re.IGNORECASE)

QUESTIONS = {
    "confirm": "Is this correct as written, and may it be used in your applications? \"{statement}\"",
    "long": ("Tell me about this in your own words, at {where}: \"{statement}\". What was the starting point, what did "
             "you do yourself, and what came of it?"),
    "own_part": ("Your documents mention this, at {where}: \"{statement}\". What exactly was your own part? Your own "
                 "steps, not the team's."),
    "action": "What exactly did you do yourself here (\"{statement}\")? Your own steps, not the team's.",
    "result": "What came of it (\"{statement}\")? What changed afterwards, or who used the result?",
    "number": ("Can you put a number on it (\"{statement}\"): how many, how often, how much time or money? Only a "
               "number you can stand behind in an interview."),
    "situation": "What was the starting point before this (\"{statement}\")? What was the problem or the reason for it?",
    "task": "What was your task or goal here (\"{statement}\"), and who was it for?",
    "tool": "Which tools or programs did you use yourself for this (\"{statement}\")?",
    "time": "When was this and for how long (\"{statement}\")? For example \"three months in 2024\" or \"every month\".",
    "gap": ("{ads} of your {total} target ads ask for \"{term}\" ({priority}), for example: \"{example}\". Have you "
            "done or used this yourself?"),
}
OPTIONS = {
    "confirm": ["Ja", "Ändern", "Nein, nicht sicher"],
    "gap": ["Ja, in einem Job oder Projekt", "Etwas Ähnliches", "Nur gelernt (Kurs, Selbststudium)", "Nein"],
    "default": ["Nichts hinzuzufügen", "Nicht sicher"],
}
WRITE_AS = ("Write each confirmed answer as one ledger statement in formal German, like the others: third person "
            "without a pronoun, verb first (\"Automatisierte ...\", \"Senkte ...\"), only what the person said, one fact "
            "per statement; an action or result must stand on its own (no \"Dadurch\", \"Damit\", \"Dies\"); every "
            "number exactly as said, an estimate with \"etwa\" or \"rund\"; tools only those the person used; employers "
            "only as in the CV data. Show it to the person before it is saved (Ja / Ändern / Nicht sicher).")


class DetailError(ValueError):
    """A detail cannot be written; the message names every problem."""


def _text(value: object) -> str:
    return " ".join(str(value if value is not None else "").split())


# ------------------------------------------------------------------------------------------------- ids and cues


def parse_detail_id(entry_id: str) -> tuple[str, str] | None:
    """("N04", "result") for "N04-result" or "N04-result-2"; None for any other id."""
    match = DETAIL_ID.match(_text(entry_id))
    return (match.group("seed"), match.group("facet").lower()) if match else None


def context_entry(entry_id: str) -> bool:
    """A detail that only gives a story's context (situation, task, time span): never a CV bullet on its own."""
    parsed = parse_detail_id(entry_id)
    return bool(parsed) and parsed[1] in CONTEXT_FACETS


def detail_id(seed: str, facet: str, existing: Iterable[str]) -> str:
    """The first free id for a new detail: "N04-result", then "N04-result-2", ..."""
    taken = {fold(value) for value in existing}
    base = f"{seed}-{facet}"
    if fold(base) not in taken:
        return base
    number = 2
    while fold(f"{base}-{number}") in taken:
        number += 1
    return f"{base}-{number}"


def new_seed_id(existing: Iterable[str]) -> str:
    """An id for a new experience in the style of the ledger's ids ("N17" after "N16", "E016" after "E015")."""
    values = [_text(value) for value in existing]
    found: dict[tuple[str, int], int] = {}
    for value in values:
        match = re.fullmatch(r"([A-Za-z]+)(\d+)", value)
        if match:
            key = (match.group(1), len(match.group(2)))
            found[key] = max(found.get(key, 0), int(match.group(2)))
    prefix, width = max(found, key=lambda key: (found[key], key[1]), default=("D", 2))
    number = found.get((prefix, width), 0) + 1
    taken = {fold(value) for value in values}
    while fold(f"{prefix}{number:0{width}d}") in taken:
        number += 1
    return f"{prefix}{number:0{width}d}"


def own_action(statement: str, tier: str) -> bool:
    """The statement says what the person did themselves: a T1 statement that starts with a verb and names no team."""
    if tier != "T1":
        return False
    folded = fold(statement)
    if TEAM.search(folded):
        return False
    first = next(iter(tokens(clean(statement))), None)
    if first is None:
        return False
    word = first.folded
    if re.search(r"(?:te|ten|iert|ierte|ierten)$", word) and len(word) >= 5:
        return True
    return any(word.startswith(stem) for stem in ACTION_STEMS)


def cues(text: str) -> set[str]:
    """Facets the words of a text already cover (never facts of their own)."""
    folded = fold(text)
    found = set()
    for facet, pattern in (("situation", SITUATION), ("task", TASK), ("result", RESULT), ("time", TIME)):
        if pattern.search(folded):
            found.add(facet)
    if any(number.unit == "%" for number in numbers(clean(text), words=False)):
        found.add("result")
    return found


# ------------------------------------------------------------------------------------------------- experiences


@dataclass
class Experience:
    id: str
    station: str
    where: str                      # employer or school of the station, "" without one
    statement: str
    tier: str
    confirmed: bool
    entries: list[dict[str, Any]] = field(default_factory=list)   # the seed and its details, in ledger order
    covered: dict[str, str] = field(default_factory=dict)        # facet -> what covers it
    asked: list[str] = field(default_factory=list)               # questions asked (state)
    declined: bool = False                                       # the person did not confirm the entry
    relevance: float = 0.0
    terms: list[str] = field(default_factory=list)               # ad terms it serves, strongest first
    start: tuple[int, int] = (0, 0)                              # station start, for recency

    @property
    def missing(self) -> list[str]:
        return [facet for facet in ASK_ORDER if facet not in self.covered]

    @property
    def follow_ups(self) -> int:
        return sum(1 for item in self.asked if item in FACETS)

    @property
    def text(self) -> str:
        return " ".join(entry["statement"] for entry in self.entries)

    def story_ready(self) -> bool:
        """Situation, task, own action and result are each backed by a confirmed T1 entry (a STAR story can be told)."""
        printable = [entry for entry in self.entries if entry["tier"] == "T1" and entry["confirmed"]]
        if not printable:
            return False
        have = set()
        for entry in printable:
            parsed = parse_detail_id(entry["id"])
            if parsed:
                have.add(parsed[1])
            have |= cues(entry["statement"])
            if own_action(entry["statement"], entry["tier"]):
                have.add("action")
        return all(facet in have for facet in STORY_FACETS)

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "station": self.station, "where": self.where, "statement": self.statement,
                "tier": self.tier, "confirmed": self.confirmed, "entries": [entry["id"] for entry in self.entries],
                "covered": dict(self.covered), "missing": self.missing, "asked": list(self.asked),
                "relevance": self.relevance, "terms": list(self.terms), "story_ready": self.story_ready()}


def _station_start(entry: Mapping[str, Any]) -> tuple[int, int]:
    from .cvdata import parse_month_year
    parsed = parse_month_year(str(entry.get("start") or ""))
    return (parsed[0], parsed[1] or 1) if parsed else (0, 0)


def _short_station(entry: Mapping[str, Any]) -> bool:
    """A station of at most twelve months: its own dates already give a story's time span."""
    from .cvdata import parse_month_year
    begin, end = parse_month_year(str(entry.get("start") or "")), parse_month_year(str(entry.get("end") or ""))
    if not begin or not end or entry.get("current"):
        return False
    return (end[0] * 12 + (end[1] or 12)) - (begin[0] * 12 + (begin[1] or 1)) + 1 <= 12


def experiences(ledger: Mapping[str, Any], cv_data: Mapping[str, Any] | None,
                state: Mapping[str, Any] | None = None) -> list[Experience]:
    """Every experience of the ledger with its details and the facets they cover."""
    from .cvdata import stations
    known = stations(cv_data) if cv_data else {}
    entries = list(ledger.get("entries") or [])
    ids = {fold(entry["id"]): entry for entry in entries}
    details: dict[str, list[dict[str, Any]]] = {}
    seeds = []
    for entry in entries:
        parsed = parse_detail_id(entry["id"])
        if parsed and fold(parsed[0]) in ids:
            details.setdefault(fold(parsed[0]), []).append(entry)
        else:
            seeds.append(entry)
    remembered = (state or {}).get("experiences") or {}
    found = []
    for seed in seeds:
        if seed["tier"] not in {"T1", "U"} or NOT_EXPERIENCE.search(fold(seed["statement"])):
            continue
        station = known.get(seed["station"], {})
        if seed["station"] and not station:
            continue
        group = [seed, *details.get(fold(seed["id"]), [])]
        memory = remembered.get(seed["id"]) or {}
        experience = Experience(
            id=seed["id"], station=seed["station"], where=_text(station.get("employer") or station.get("school")),
            statement=seed["statement"], tier=seed["tier"], confirmed=bool(seed["confirmed"]), entries=group,
            asked=[str(item) for item in memory.get("asked") or []], start=_station_start(station),
            # declined here (the state file) or when the person checked the facts (stage 2, Fast Setup): not sure
            declined=bool(memory.get("declined")) or seed.get("confirmed_in") == "not-sure",
        )
        covered: dict[str, str] = {}
        for entry in group:
            parsed = parse_detail_id(entry["id"])
            if parsed and fold(parsed[0]) == fold(seed["id"]):
                covered.setdefault(parsed[1], entry["id"])
            for facet in cues(entry["statement"]):
                covered.setdefault(facet, f"{entry['id']} (wording)")
            if own_action(entry["statement"], entry["tier"]):
                covered.setdefault("action", entry["id"])
            usable = [number for number in entry["numbers"] if number["provenance"] != "cannot-confirm"]
            if usable:
                covered.setdefault("number", entry["id"])
            if entry["tools"] and entry["tier"] == "T1":
                covered.setdefault("tool", entry["id"])
        if seed["tier"] == "U" and not any((parse_detail_id(entry["id"]) or ("", ""))[1] == "action"
                                           for entry in group[1:]):
            covered.pop("action", None)  # an unclear entry never tells the person's own part
        if "time" not in covered and station and _short_station(station):
            covered["time"] = f"station dates {station.get('start')}–{station.get('end')}"
        for facet, why in (memory.get("skipped") or {}).items():
            if facet in FACETS:
                covered.setdefault(facet, f"asked: {why or 'nothing to add'}")
        experience.covered = covered
        found.append(experience)
    return found


# ------------------------------------------------------------------------------------------------- the ads


@dataclass
class AdRequirement:
    """One requirement over all target ads: the strongest form of it and how many ads ask for it."""
    requirement: Any
    ads: int
    weight: float


def requirements_of(matrices: Sequence[Any]) -> list[AdRequirement]:
    """The requirements of several ads, merged by key (soft skills and body text left out)."""
    from .requirements import STRENGTH
    merged: dict[str, AdRequirement] = {}
    for matrix in matrices:
        for requirement in matrix.requirements:
            if requirement.priority == "body" or requirement.kind == "soft":
                continue
            item = merged.get(requirement.key)
            if item is None:
                merged[requirement.key] = AdRequirement(requirement, 1, requirement.weight)
                continue
            item.ads += 1
            item.weight += requirement.weight
            if STRENGTH[requirement.priority] > STRENGTH[item.requirement.priority]:
                item.requirement = requirement
    return sorted(merged.values(), key=lambda item: (-item.weight, item.requirement.term.casefold()))


def _analyser(texts: Iterable[str], tools: Iterable[str]):
    from .tailoring import Analyser
    return Analyser(list(texts), list(tools))


def rank(found: list[Experience], matrices: Sequence[Any], *, tools: Iterable[str] = ()) -> list[AdRequirement]:
    """Set each experience's relevance to the ads (tailoring's weighted matching) and the terms it serves."""
    from .tailoring import PRIORITY_FACTOR, Unit, match
    merged = requirements_of(matrices)
    if not merged:
        return merged
    analyser = _analyser([experience.text for experience in found]
                         + [item.requirement.term for item in merged], tools)
    for experience in found:
        unit = analyser.unit(Unit(experience.id, "bullet", experience.text, experience.station))
        score, served = 0.0, []
        for item in merged:
            requirement = item.requirement
            confidence = match(requirement, unit, analyser).confidence
            if confidence >= 45:
                value = item.weight * PRIORITY_FACTOR[requirement.priority] * confidence / 100
                score += value
                served.append((value, requirement.term))
        experience.relevance = round(score / max(1, len(matrices)), 3)
        experience.terms = [term for _, term in sorted(served, key=lambda pair: -pair[0])][:8]
    return merged


def gaps(ledger: Mapping[str, Any], cv_data: Mapping[str, Any] | None, merged: Sequence[AdRequirement], *,
         tier2: Iterable[str] = (), tools: Iterable[str] = ()) -> list[dict[str, Any]]:
    """Must-haves of the ads (tools and concepts) that no evidence backs: the person is asked, nothing is assumed.

    Backed means: a confirmed T1 statement, a station of the CV data (title, employer, description, degree, field,
    school) or a skill matches it at least as adjacent (confidence 60); a T2 tool that names it is basic knowledge
    and no gap either. Words of the job titles and fields of study are no gap questions: the title is the job, and
    the degrees are in the CV data (so is a concept that only lines about the degree name).
    """
    from .requirements import DEGREE_WORDS
    from .tailoring import Unit, match
    texts: list[tuple[str, str]] = []
    for entry in ledger.get("entries") or []:
        if entry["tier"] == "T1" and entry["confirmed"]:
            texts.append((entry["id"], " ".join([entry["statement"], *entry["tools"]])))
    from .cvdata import stations
    for key, station in (stations(cv_data) if cv_data else {}).items():
        texts += [(key, str(line)) for line in station.get("description") or []]
        texts.append((key, " ".join(_text(station.get(name)) for name in ("title", "employer", "degree", "field",
                                                                           "school"))))
    texts += [("skill", str(skill)) for skill in (cv_data or {}).get("skills") or []]
    basic = [str(name) for name in tier2 if str(name).strip()]
    basic += [tool for entry in ledger.get("entries") or [] if entry["tier"] == "T2" for tool in entry["tools"]]
    analyser = _analyser([text for _, text in texts] + basic + [item.requirement.term for item in merged],
                         [*tools, *basic])
    units = [analyser.unit(Unit(f"e:{index}", "bullet", text)) for index, (_, text) in enumerate(texts)]
    basic_units = [analyser.unit(Unit(f"b:{index}", "basic", text)) for index, text in enumerate(basic)]
    found = []
    for item in merged:
        requirement = item.requirement
        if requirement.priority != "must" or requirement.kind not in {"tool", "concept"}:
            continue
        if requirement.kind == "concept" and requirement.sources and all(
                DEGREE_WORDS.search(source) for source in requirement.sources):
            continue  # "Degree in ... computer science": a field of study the matrix does not know; the CV has the degree
        if any(match(requirement, unit, analyser).literal for unit in basic_units):
            continue
        best = max((match(requirement, unit, analyser).confidence for unit in units), default=0)
        if best < GAP_FLOOR:
            found.append({"key": requirement.key, "term": requirement.term, "priority": requirement.priority,
                          "kind": requirement.kind, "ads": item.ads, "best": best,
                          "example": (requirement.sources[0] if requirement.sources else "")[:160]})
    return sorted(found, key=lambda gap: (-gap["ads"], gap["best"], gap["term"].casefold()))


# ------------------------------------------------------------------------------------------------- next question


def _question(kind: str, experience: Experience | None = None, **values: Any) -> dict[str, Any]:
    statement = experience.statement.rstrip(" .") if experience else ""
    where = (experience.where or "a station without employer") if experience else ""
    template = QUESTIONS["own_part" if kind == "action" and experience and experience.tier == "U" else kind]
    text = template.format(statement=statement, where=where, **values)
    options = OPTIONS.get(kind, OPTIONS["default"]) if kind != "long" else ["Nicht sicher"]
    item: dict[str, Any] = {"kind": "facet" if kind in FACETS else kind, "question": text, "options": options}
    if kind in FACETS:
        item["facet"] = kind
    if experience is not None:
        item.update({"seed": experience.id, "station": experience.station, "where": experience.where,
                     "statement": experience.statement, "missing": experience.missing,
                     "asked": list(experience.asked), "terms": experience.terms})
    if kind in FACETS or kind == "long":
        item["write_as"] = WRITE_AS
        item["numbers"] = ("Ask for every number: \"Where does '<number> <unit>' come from?\" with the options "
                           + " / ".join(PROVENANCE_OPTIONS) + " and pass it as value|unit|provenance.")
    return item


def _done(experience: Experience) -> bool:
    if experience.tier == "U":
        return "action" in experience.asked or "action" in experience.covered
    if not experience.missing:
        return True
    return experience.follow_ups >= MAX_FOLLOW_UPS or all(facet in experience.asked for facet in experience.missing)


def question_for(experience: Experience) -> dict[str, Any] | None:
    """The next question for one experience, or None when it has nothing left to ask."""
    if experience.declined:
        return None  # the person did not confirm it: it stays unconfirmed, is never printed and is not deepened
    if experience.tier == "T1" and not experience.confirmed and "confirm" not in experience.asked:
        return _question("confirm", experience)
    if experience.tier == "U":
        return None if _done(experience) else _question("action", experience)
    if _done(experience):
        return None
    if "long" not in experience.asked:
        return _question("long", experience)
    for facet in experience.missing:
        if facet not in experience.asked:
            return _question(facet, experience)
    return None


def next_question(
    ledger: Mapping[str, Any], cv_data: Mapping[str, Any] | None, *, matrices: Sequence[Any] = (),
    state: Mapping[str, Any] | None = None, tier2: Iterable[str] = (), tools: Iterable[str] = (),
) -> dict[str, Any]:
    """The one question to ask next.

    Order: the experiences that serve the ads' requirements, most relevant first; then the ads' must-haves that no
    evidence backs; then the other experiences, the most recent station first. Without ads every experience counts,
    most recent first, and no gap is asked. Returns {"kind": "done"} when nothing is left to ask.
    """
    found = experiences(ledger, cv_data, state)
    merged = rank(found, matrices, tools=tools) if matrices else []
    order = sorted(found, key=lambda item: (-item.relevance, item.start[0] * -12 - item.start[1], item.id))
    relevant = [item for item in order if item.relevance >= RELEVANT]
    rest = [item for item in order if item.relevance < RELEVANT]
    for experience in relevant:
        question = question_for(experience)
        if question:
            return question
    answered = (state or {}).get("gaps") or {}
    for gap in gaps(ledger, cv_data, merged, tier2=tier2, tools=tools) if merged else []:
        if gap["key"] not in answered:
            return {**_question("gap", None, ads=gap["ads"], total=len(matrices), term=gap["term"],
                                priority="must-have", example=gap["example"].rstrip(" .")),
                    "gap": gap, "answers": {
                        "Ja, in einem Job oder Projekt": "ask where and what exactly, then add --new (tier T1)",
                        "Etwas Ähnliches": "ask what exactly, then add --new (tier T1) with the person's own words, "
                                           "not the ad's term unless it is true",
                        "Nur gelernt (Kurs, Selbststudium)": "add --new --tier T2 (basic knowledge, never told as "
                                                             "experience)",
                        "Nein": "skip --gap: never asked again, never added"}}
    if not matrices:
        rest = order
    for experience in rest:
        question = question_for(experience)
        if question:
            return question
    return {"kind": "done", "question": "", "ready": [item.id for item in found if item.story_ready()]}


# ------------------------------------------------------------------------------------------------- a new detail


def _tool_names(text: str, extra: Iterable[str]) -> list[str]:
    """Tools of the evidence catalogue (and the person's own) that a text names, as written."""
    from .evidence import CASE_SENSITIVE_TOOLS
    from .requirements import _catalogue
    source = clean(text)
    toks = tokens(source)
    folded = [token.folded for token in toks]
    used = [False] * len(toks)
    found: list[str] = []
    for parts, name in _catalogue(extra):
        size = len(parts)
        for index in range(len(toks) - size + 1):
            if any(used[index:index + size]) or tuple(folded[index:index + size]) != parts:
                continue
            written = source[toks[index].start:toks[index + size - 1].end]
            if name in CASE_SENSITIVE_TOOLS and written != CASE_SENSITIVE_TOOLS[name]:
                continue
            if name == "r":
                continue  # "R" is read as a tool only when the person lists it
            found.append(written)
            for position in range(index, index + size):
                used[position] = True
    return found


def build_entry(
    *, entry_id: str, station: str, statement: str, tools: Iterable[str] = (), tier: str = "T1",
    numbers_given: Iterable[str | Mapping[str, Any]] = (), confirmed: bool = True, day: str = "",
    source: str = "",
) -> dict[str, Any]:
    """A ledger entry in the schema of ``nachweise.yaml``. Numbers as "value|unit|provenance" or mappings."""
    day = day or date.today().isoformat()
    parsed = []
    for item in numbers_given:
        if isinstance(item, Mapping):
            parsed.append({"value": _text(item.get("value")), "unit": _text(item.get("unit")),
                           "provenance": _text(item.get("provenance")).casefold()})
            continue
        value, _, rest = str(item).partition("|")
        unit, _, provenance = rest.partition("|")
        parsed.append({"value": _text(value), "unit": _text(unit), "provenance": _text(provenance).casefold()})
    entry: dict[str, Any] = {"id": _text(entry_id), "station": _text(station).casefold(), "statement": _text(statement),
                             "tools": [_text(tool) for tool in tools if _text(tool)], "tier": _text(tier).upper()}
    if parsed:
        entry["numbers"] = parsed
    entry["source"] = _text(source) or PERSON_SOURCE.format(day=day)
    entry["confirmed"] = day if confirmed else ""
    return entry


NUMBER_RULES = {"number", "number_context", "estimate", "cannot_confirm", "duration"}
_YEAR_OR_MONTH = re.compile(r"(?<![\d/.])(?:(0?[1-9]|1[0-2])[/.])?((?:19|20)\d\d)(?![\d/])")


def _date_problems(statement: str, station: str, cv_data: Mapping[str, Any] | None) -> list[str]:
    """A detail belongs to its station: every year or MM/JJJJ in it must fall inside the station's dates."""
    from .cvdata import stations
    from .evidence import _span
    entry = stations(cv_data).get(station) if cv_data and station else None
    if not entry:
        return []
    span = _span(entry.get("start", ""), entry.get("end", ""), bool(entry.get("current")))
    if span is None:
        return []
    (y1, m1), (y2, m2) = span
    problems = []
    for match in _YEAR_OR_MONTH.finditer(clean(statement)):
        year = int(match.group(2))
        month = int(match.group(1)) if match.group(1) else 0
        inside = (y1, m1) <= (year, month) <= (y2, m2) if month else y1 <= year <= y2
        if not inside:
            where = entry.get("employer") or entry.get("school") or station
            problems.append(f"{match.group(0)} is outside the dates of {where} "
                            f"({entry.get('start')}–{entry.get('end') or 'heute'})")
    return problems


def check_entry(
    entry: Mapping[str, Any], raw_ledger: Mapping[str, Any], cv_data: Mapping[str, Any] | None, *,
    tier2: Iterable[str] = (), profile: Mapping[str, Any] | None = None, bank: Mapping[str, Any] | None = None,
    facet: str = "",
) -> tuple[dict[str, Any], list[str]]:
    """The entry with the tools its statement names added, and every problem (empty: it may be written).

    Pass one checks the statement against the ledger without it: what it says about employers, titles, dates,
    schools, degrees, certificates, languages and basic knowledge must already be known. Pass two checks it with
    the new entry in the ledger: every number has its provenance and stays next to its unit, an estimate keeps its
    softening word. A number nobody can confirm is stored (never printed) and is no problem here.
    """
    from . import evidence
    from .ledger import LedgerError, validate_ledger
    tier2 = [str(item) for item in tier2 if str(item).strip()]
    entry = {key: (list(value) if isinstance(value, list) else value) for key, value in dict(entry).items()}
    problems: list[str] = []
    statement = _text(entry.get("statement"))
    if not statement:
        return entry, ["the statement is empty"]
    extra = [*tier2, *((cv_data or {}).get("skills") or [])]
    named = _tool_names(statement, extra)
    listed = {fold(tool) for tool in entry.get("tools") or []}
    for tool in named:
        if fold(tool) not in listed:
            entry.setdefault("tools", []).append(tool)
            listed.add(fold(tool))
    basic = {fold(name) for name in tier2}
    if entry.get("tier") == "T1":
        for tool in entry.get("tools") or []:
            if fold(tool) in basic:
                problems.append(f"{tool} is basic knowledge (Grundkenntnisse): a detail never tells it as applied "
                                "experience; leave it out, or settle the tier from a document in stage 2")
    from .germantext import number_value
    written = numbers(clean(statement))  # number words too: "drei Systeme" is a number the person has to confirm
    listed_values = []
    for number in entry.get("numbers") or []:
        value = number_value(str(number.get("value") or "").replace("%", "").strip())
        listed_values.append(value)
        if value is not None and not any(same_value(item.value, value) for item in written):
            problems.append(f"the number {number.get('value')} is not in the statement")
    for item in written:
        if item.word and not any(value is not None and same_value(item.value, value) for value in listed_values):
            problems.append(f"the number {item.shown} has no provenance under numbers: ask where it comes from")
    problems += _date_problems(statement, entry.get("station") or "", cv_data)
    if facet in {"action", "result"} and BACK_REFERENCE.match(statement):
        problems.append("an action or result must stand on its own: start with what was done, not with "
                        f"'{statement.split()[0]}'")
    others = [dict(item) for item in raw_ledger.get("entries") or [] if isinstance(item, Mapping)]
    if any(fold(_text(item.get("id"))) == fold(_text(entry.get("id"))) for item in others):
        problems.append(f"the id {entry.get('id')} is already in the ledger")
    try:
        before = validate_ledger({"entries": others}, cv_data=cv_data, tier2_skills=tier2)
        after = validate_ledger({"entries": [*others, entry]}, cv_data=cv_data, tier2_skills=tier2)
    except LedgerError as error:
        problems.extend(str(error).split("; "))
        return entry, list(dict.fromkeys(problems))
    saved = evidence.configured()
    profile = dict(profile or {})
    bank = {"tier2_skills": tier2, **dict(bank or {})}
    try:
        evidence.configure_data(cv_data=cv_data, ledger=before, profile=profile, bank=bank)
        first = evidence.check(statement, evidence.facts(), kind="cv")
        own_tools = {fold(tool) for tool in entry.get("tools") or []}
        for finding in first:
            if finding.severity != "block" or finding.rule in NUMBER_RULES:
                continue
            if finding.rule == "tier2" and entry.get("tier") == "T2":
                continue  # a T2 entry names its basic-knowledge tool by definition
            if finding.rule in {"tool", "product"} and fold(finding.text) in own_tools:
                continue  # a tool the person confirmed for this detail is the new fact itself
            problems.append(finding.message)
        evidence.configure_data(cv_data=cv_data, ledger=after, profile=profile, bank=bank)
        second = evidence.check(statement, evidence.facts(), kind="cv")
        for finding in second:
            if finding.severity == "block" and finding.rule in NUMBER_RULES - {"cannot_confirm"}:
                problems.append(finding.message)
    finally:
        evidence.configure_data(cv_data=saved["cv"], ledger=saved["ledger"], profile=saved["profile"],
                                bank=saved["bank"], tools=saved["tools"])
    return entry, list(dict.fromkeys(problems))


# ------------------------------------------------------------------------------------------------- the file


def _quote(value: object) -> str:
    return json.dumps(_text(value), ensure_ascii=False)


def entry_yaml(entry: Mapping[str, Any], indent: str = "  ") -> str:
    """One ledger entry as YAML lines in the style of nachweise.example.yaml."""
    inner = indent + "  "
    lines = [f"{indent}- id: {_quote(entry['id'])}", f"{inner}station: {_quote(entry.get('station'))}",
             f"{inner}statement: {_quote(entry['statement'])}"]
    if entry.get("tools"):
        lines.append(f"{inner}tools: [" + ", ".join(_quote(tool) for tool in entry["tools"]) + "]")
    lines.append(f"{inner}tier: {entry['tier']}")
    if entry.get("numbers"):
        lines.append(f"{inner}numbers:")
        lines += [f"{inner}  - {{value: {_quote(item['value'])}, unit: {_quote(item.get('unit'))}, "
                  f"provenance: {item['provenance']}}}" for item in entry["numbers"]]
    lines.append(f"{inner}source: {_quote(entry['source'])}")
    lines.append(f"{inner}confirmed: {_quote(entry.get('confirmed'))}")
    return "\n".join(lines) + "\n"


def _item_indent(text: str) -> str | None:
    """The indent of the ledger's list items ("  " in the example, "" in a file yaml.safe_dump wrote)."""
    seen_entries = False
    for line in text.splitlines():
        if re.match(r"^entries:\s*(?:#.*)?$", line):
            seen_entries = True
            continue
        if seen_entries:
            match = re.match(r"^(\s*)- ", line)
            if match:
                return match.group(1)
            if line.strip() and not line.lstrip().startswith("#"):
                return None
    return "  " if seen_entries else None


def append_entry(path: str | Path, entry: Mapping[str, Any], *, cv_data: Mapping[str, Any] | None,
                 tier2: Iterable[str] = ()) -> None:
    """Add one entry at the end of the ledger file, keeping its comments; the file is checked before it is kept."""
    from .ledger import LedgerError, load_ledger
    from .safeio import atomic_write_text
    ledger_path = Path(path)
    original = ledger_path.read_text(encoding="utf-8") if ledger_path.is_file() else ""
    text = original
    indent = _item_indent(text)
    if indent is None:
        if re.search(r"(?m)^entries:\s*\[\s*\]\s*$", text):
            text = re.sub(r"(?m)^entries:\s*\[\s*\]\s*$", "entries:", text)
            indent = "  "
        elif not text.strip() or text.lstrip().startswith("#") and "entries:" not in text:
            text = (text.rstrip("\n") + "\n" if text.strip() else "") + "entries:\n"
            indent = "  "
        else:
            raise DetailError(f"{ledger_path}: the list of entries could not be found; nothing was written")
    if text and not text.endswith("\n"):
        text += "\n"
    atomic_write_text(ledger_path, text + entry_yaml(entry, indent))
    try:
        load_ledger(ledger_path, cv_data=cv_data, tier2_skills=tier2)
    except LedgerError as error:
        atomic_write_text(ledger_path, original)
        raise DetailError(f"the ledger would not be valid, nothing was written: {error}") from error


def set_confirmed(path: str | Path, entry_id: str, day: str, *, cv_data: Mapping[str, Any] | None,
                  tier2: Iterable[str] = ()) -> None:
    """Set the confirmation date of one entry in place, keeping every other line of the file as it is."""
    from .ledger import LedgerError, load_ledger
    from .safeio import atomic_write_text
    ledger_path = Path(path)
    original = ledger_path.read_text(encoding="utf-8")
    indent = _item_indent(original)
    if indent is None:
        raise DetailError(f"{ledger_path}: the list of entries could not be found")
    lines = original.splitlines(keepends=True)
    starts = [index for index, line in enumerate(lines) if re.match(rf"^{re.escape(indent)}- ", line)]
    wanted = re.compile(rf"(?:^|[\s{{,])id:\s*[\"']?{re.escape(entry_id)}[\"']?\s*(?:[,}}]|$)")
    target = None
    for position, start in enumerate(starts):
        end = starts[position + 1] if position + 1 < len(starts) else len(lines)
        block = "".join(lines[start:end])
        if wanted.search(block.replace("\n", " \n")) or any(wanted.search(line) for line in lines[start:end]):
            target = (start, end)
            break
    if target is None:
        raise DetailError(f"entry {entry_id} is not in {ledger_path}")
    start, end = target
    value = json.dumps(day)
    pattern = re.compile(r"(confirmed:\s*)(\"[^\"]*\"|'[^']*'|[^,}\n]*)")
    for index in range(start, end):
        if pattern.search(lines[index]):
            lines[index] = pattern.sub(lambda match: match.group(1) + value, lines[index], count=1)
            break
    else:
        last = end - 1
        while last > start and not lines[last].strip():
            last -= 1
        if "}" in lines[last] and lines[start].lstrip().startswith("- {"):
            lines[last] = lines[last].replace("}", f", confirmed: {value}}}", 1)
        else:
            lines.insert(last + 1, f"{indent}  confirmed: {value}\n")
    atomic_write_text(ledger_path, "".join(lines))
    try:
        load_ledger(ledger_path, cv_data=cv_data, tier2_skills=tier2)
    except LedgerError as error:
        atomic_write_text(ledger_path, original)
        raise DetailError(f"the ledger would not be valid, nothing was written: {error}") from error


# ------------------------------------------------------------------------------------------------- state


def load_state(path: str | Path | None) -> dict[str, Any]:
    """What the guide chat already asked (``workspace/evidence/detail_state.json``); empty when there is none."""
    if not path:
        return {"version": 1, "experiences": {}, "gaps": {}}
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    data.setdefault("version", 1)
    data.setdefault("experiences", {})
    data.setdefault("gaps", {})
    return data


def save_state(path: str | Path | None, state: Mapping[str, Any]) -> None:
    if not path:
        return
    from .safeio import atomic_write_json
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(path, dict(state))


def remember(state: dict[str, Any], seed: str, asked: str, *, skipped: str = "", declined: bool = False) -> None:
    """Record a question as asked (with ``skipped``: the person had nothing to add; with ``declined``: the person did
    not confirm the entry, so it is not deepened)."""
    memory = state.setdefault("experiences", {}).setdefault(seed, {"asked": [], "skipped": {}})
    memory.setdefault("asked", [])
    memory.setdefault("skipped", {})
    if asked not in memory["asked"]:
        memory["asked"].append(asked)
    if skipped and asked in FACETS:
        memory["skipped"][asked] = skipped
    if declined:
        memory["declined"] = True
