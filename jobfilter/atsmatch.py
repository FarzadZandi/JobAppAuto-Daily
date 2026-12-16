"""The ad's keywords matched to the person's confirmed facts (ATS Match chat, step 3; setting ``ats_match``).

Local, no model and no tokens. Input: the keywords of one ad (``jobfilter/keywords.py``) and the person's facts:
the CV data (``lebenslauf_daten.yaml``: station lines, skills, education), the confirmed entries of the evidence
ledger (``nachweise.yaml``: T1 applied, T2 basic knowledge; tier U and unconfirmed entries never count), the
basic-knowledge list of the answer bank (``tier2_skills``) and the family CV's own lines.

A keyword is backed by a fact when the fact names it in one of these ways, each recorded with the match:
- exact: the keyword as written stands in the fact;
- lemma: the same base form ("Dashboards" in "Dashboard für ...", "analyses" for "analysis");
- alias: the same glossary concept in another spelling or language ("MS Excel" = "Microsoft Excel",
  "Datenqualität" = "data quality");
- esco: the same ESCO concept (a German and an English label of one concept id);
- compound: every part of a German compound stands in the fact ("Vertriebsdatenanalyse" in "Analyse der
  Vertriebsdaten");
- spelling: a spelling variant of a word of the fact (RapidFuzz, at least 92 of 100, words of seven letters or more).
A concept or alias match holds only for the same skill: "Tableau" never backs "Power BI", "pandas" never backs
"Python". Tools match only exactly, by base form or by alias. Basic knowledge (T2, ``tier2_skills``) never backs a
must-have as experience: such a keyword is "basic", shown apart and never written as experience.

Whole terms only (Output quality, 2026-12-10; HQ's review of three real applications): a word of the ad backs
nothing where the fact has it only as a part of a longer term. A part of a hyphenated compound ("Strecken" in
"ETL-Strecken", "criteria" in "scikit-criteria"), a part of a longer glossary term or product name ("Project" in
"Microsoft Project", "learning" in "Machine Learning") and the first word of an open compound ("Web" in "Web
Scraping", "audit" in "Audit Trails", "Expert" in "Expert Choice") name something else. The last word of an English
term keeps its meaning ("reporting" in "sales reporting"). Tools keep their rules (an ad's "SQL" is backed by "SQL
queries"). Base forms are compared in the ad's language only ("plant" is not "plan").
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable, Mapping, Sequence

from .keywords import STOP_EN, Extraction, Extractor, Keyword, Tok, fold, key, language_of, leaves, toks

METHODS = ("exact", "lemma", "alias", "esco", "compound", "spelling")
SPELLING_SCORE = 92
SPELLING_MIN = 7
WORD_SOURCE = re.compile(r"auskunft der person|person's word|eigene angabe", re.IGNORECASE)


@dataclass
class Fact:
    id: str              # ledger id, "cv:<station>:<n>", "skill:<n>", "family:<n>", "basic:<n>", "edu:<id>"
    text: str
    source: str          # ledger, cv, skills, family, basic, education
    level: str           # applied or basic
    station: str = ""
    word: bool = False   # rests on the person's word (ledger source "Auskunft der Person, <date>")
    tools: tuple[str, ...] = ()


@dataclass
class Backing:
    fact: str
    text: str
    method: str
    level: str
    source: str
    station: str = ""
    word: bool = False


@dataclass
class Row:
    keyword: Keyword
    status: str                  # backed, basic, missing, hidden
    backings: list[Backing] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {"term": self.keyword.term, "canonical": self.keyword.canonical, "kind": self.keyword.kind,
                "priority": self.keyword.priority, "weight": self.keyword.weight, "concept": self.keyword.concept,
                "esco": self.keyword.esco, "group": self.keyword.group, "where": self.keyword.where,
                "knockout": self.keyword.knockout, "status": self.status,
                "backings": [asdict(item) for item in self.backings]}


@dataclass
class Match:
    rows: list[Row]
    languages: list[dict[str, Any]]
    degree: dict[str, Any]
    years: dict[str, Any]

    def backed(self) -> list[Row]:
        return [row for row in self.rows if row.status == "backed"]

    def missing(self) -> list[Row]:
        """Keywords no confirmed fact backs: must-haves first, then by weight."""
        rows = [row for row in self.rows if row.status in {"missing", "basic"}]
        return sorted(rows, key=lambda row: (not row.keyword.is_must, -row.keyword.weight))

    def estimate(self) -> dict[str, Any]:
        """Before "Ich bewerbe mich": how many of the ad's keywords confirmed facts back (a match estimate)."""
        return estimate(self.rows)

    def as_dict(self) -> dict[str, Any]:
        return {"rows": [row.as_dict() for row in self.rows], "languages": self.languages, "degree": self.degree,
                "years": self.years, "estimate": self.estimate()}


def estimate(rows: Sequence[Row]) -> dict[str, Any]:
    counted = [row for row in rows if row.status != "hidden"]
    must = [row for row in counted if row.keyword.is_must]
    backed = [row for row in counted if row.status == "backed"]
    weight = sum(row.keyword.weight for row in counted) or 1.0
    return {
        "keywords": len(counted), "backed": len(backed), "basic": sum(row.status == "basic" for row in counted),
        "percent": round(100 * len(backed) / len(counted), 1) if counted else 0.0,
        "weighted_percent": round(100 * sum(row.keyword.weight for row in backed) / weight, 1) if counted else 0.0,
        "must": {"keywords": len(must), "backed": sum(row.status == "backed" for row in must)},
        "hidden": sum(row.status == "hidden" for row in rows),
    }


# ------------------------------------------------------------------------------------------------- facts


def _text(value: object) -> str:
    return " ".join(str(value if value is not None else "").split())


def facts_of(
    cv_data: Mapping[str, Any] | None, ledger: Mapping[str, Any] | None, *, tier2: Iterable[str] = (),
    selection: Mapping[str, Any] | None = None,
) -> list[Fact]:
    """The person's confirmed facts, each with its level (applied or basic)."""
    facts: list[Fact] = []
    cv_data = cv_data or {}
    for station in cv_data.get("work") or []:
        sid = _text(station.get("id"))
        for number, line in enumerate(station.get("description") or []):
            if _text(line):
                facts.append(Fact(f"cv:{sid}:{number}", _text(line), "cv", "applied", sid))
        if _text(station.get("title")):
            facts.append(Fact(f"title:{sid}", _text(station.get("title")), "cv", "applied", sid))
    for entry in cv_data.get("education") or []:
        text = " ".join(_text(entry.get(name)) for name in ("degree", "field", "school") if _text(entry.get(name)))
        if text:
            facts.append(Fact(f"edu:{_text(entry.get('id'))}", text, "education", "applied", _text(entry.get("id"))))
        for number, line in enumerate(entry.get("description") or []):
            if _text(line):
                facts.append(Fact(f"edu:{_text(entry.get('id'))}:{number}", _text(line), "education", "applied",
                                  _text(entry.get("id"))))
    for number, skill in enumerate(cv_data.get("skills") or []):
        if _text(skill):
            facts.append(Fact(f"skill:{number}", _text(skill), "skills", "applied"))
    for project in cv_data.get("projects") or []:
        if isinstance(project, Mapping):
            text = " ".join(_text(value) for value in project.values() if isinstance(value, (str, int, float)))
            if text:
                facts.append(Fact(f"project:{_text(project.get('id') or project.get('title'))[:40]}", text, "cv",
                                  "applied"))
    for entry in (ledger or {}).get("entries") or []:
        if not entry.get("confirmed") or entry.get("tier") not in {"T1", "T2"}:
            continue  # tier U and unconfirmed entries are never facts
        if any(str(number.get("provenance")) == "cannot-confirm" for number in entry.get("numbers") or []):
            continue
        level = "applied" if entry["tier"] == "T1" else "basic"
        word = bool(WORD_SOURCE.search(_text(entry.get("source"))))
        if level == "applied":
            # Basic knowledge counts only for the tools it names, never for the other words of its sentence
            # ("Grundkenntnisse in Power BI aus einer Schulung" says nothing about "Schulung" as a task).
            facts.append(Fact(str(entry["id"]), _text(entry.get("statement")), "ledger", level,
                              _text(entry.get("station")), word, tuple(str(tool) for tool in entry.get("tools") or [])))
        # The terms of a profile question she answered yes (HQ 14 Dec, enrichment) count like the tools she names.
        for tool in [*(entry.get("tools") or []), *(entry.get("terms") or [])]:
            facts.append(Fact(f"{entry['id']}:tool:{fold(tool)}", _text(tool), "ledger", level,
                              _text(entry.get("station")), word))
    for number, skill in enumerate(tier2):
        if _text(skill):
            facts.append(Fact(f"basic:{number}", _text(skill), "basic", "basic"))
    facts += derived_facts(cv_data, ledger)
    if selection:
        for line in selection.get("competencies") or []:
            for item in re.split(r",(?![^()]*\))", _text(line.get("details"))):
                if item.strip():
                    facts.append(Fact(f"family:{fold(item.strip())[:40]}", item.strip(), "family", "applied"))
        for line in selection.get("basic_knowledge") or []:
            if _text(line):
                facts.append(Fact(f"family-basic:{fold(line)[:40]}", _text(line), "family", "basic"))
    return facts


OFFICE_PARTS = ("excel", "word", "powerpoint", "outlook", "ms office", "microsoft office")
SERVICE_TITLE = re.compile(r"kundenbetreu|kundenservice|kundendienst|customer service|innendienst", re.I)


def derived_facts(cv_data: Mapping[str, Any] | None, ledger: Mapping[str, Any] | None) -> list[Fact]:
    """What her own lines mean under another usual name, for the match only (never written in a CV or letter; HQ
    2026-12-13): Excel, Word or PowerPoint among her skills or tools is MS Office; a station whose title is customer
    care or customer service ("Vertrieb & Kundenbetreuung", "Kundenservice") is experience in Vertriebsinnendienst,
    Kundenbetreuung and Customer Service."""
    cv_data = cv_data or {}
    tools = [fold(_text(skill)) for skill in cv_data.get("skills") or []]
    for entry in (ledger or {}).get("entries") or []:
        if entry.get("confirmed") and entry.get("tier") == "T1":
            tools += [fold(_text(tool)) for tool in entry.get("tools") or []]
    out: list[Fact] = []
    if any(tool in OFFICE_PARTS for tool in tools):
        out.append(Fact("derived:ms-office", "MS Office, Microsoft Office, MS-Office-Programme, MS-Office-Anwendungen, "
                        "Office-Programme, MS-Office-Kenntnisse", "skills", "applied"))
    for station in cv_data.get("work") or []:
        if SERVICE_TITLE.search(_text(station.get("title"))):
            sid = _text(station.get("id"))
            out.append(Fact(f"derived:{sid}:service", "Vertriebsinnendienst, Kundenbetreuung, Kundenservice, "
                            "Customer Service, Kundenberatung", "cv", "applied", sid))
    return out


@dataclass
class _Index:
    fact: Fact
    keys: dict[str, set[str]]          # language -> keys of every 1- to 5-word part of the fact
    lowered: str                       # the fact folded, for exact matches
    concepts: set[str]                 # glossary, tool and ESCO concepts the fact names as a whole term
    parts: set[str]                    # keys of compound parts and words
    words: list[str] = field(default_factory=list)                    # the fact's tokens, folded
    runs: dict[str, list[tuple[int, int]]] = field(default_factory=dict)   # key -> token spans with that key
    spans: list[tuple[int, int, str]] = field(default_factory=list)   # glossary terms: (first, end, concept)
    partners: list[bool] = field(default_factory=list)  # token i opens an open compound with token i + 1


_EXTRACTORS: dict[str, Extractor] = {}


def _extractor(language: str) -> Extractor:
    if language not in _EXTRACTORS:
        _EXTRACTORS[language] = Extractor(language, esco_keywords=True)   # facts: ESCO labels name concepts
    return _EXTRACTORS[language]


def reset() -> None:
    """Forget the cached extractors (after the ESCO table or the glossary changed)."""
    _EXTRACTORS.clear()
    _INDEXES.clear()


_INDEXES: dict[str, "_Index"] = {}


def index(fact: Fact) -> _Index:
    """The comparison keys of one fact; the same text gives the same keys, so they are kept (2026-12-08)."""
    found = _INDEXES.get(fact.text)
    if found is None:
        if len(_INDEXES) > 20000:
            _INDEXES.clear()
        found = _INDEXES[fact.text] = _build_index(fact)
    # The keys belong to the text; the fact itself (its id, station, level) is this one.
    return found if found.fact is fact else _Index(fact, found.keys, found.lowered, found.concepts, found.parts,
                                                   found.words, found.runs, found.spans, found.partners)


# Words that never make the second part of an open compound ("criteria with", "Strecken im").
_FUNCTION_DE = frozenset(fold(word) for word in """der die das den dem des ein eine einen einem einer eines und oder sowie
mit für von vom zu zur zum im in an am auf aus bei beim nach über unter durch als bis seit pro je um ab gegen ohne
sowie bzw ca inkl""".split())


def _known(word: str, language: str) -> bool:
    try:
        import simplemma
        return bool(simplemma.is_known(word, lang=language))
    except Exception:  # noqa: BLE001 - without simplemma no word is known
        return False


def _partner(word: Tok, language: str) -> bool:
    """Is ``word`` the second word of an open compound with the word before it ("Web Scraping", "audit trails",
    "Expert Choice")? In an English fact a noun-like word; in a German one an English word that is no German one
    (German writes compounds closed or with a hyphen, so "Analyse Vertriebsdaten" is a CV line, no compound)."""
    text = word.text
    folded = fold(text)
    if not text.isalpha() or len(text) < 3 or folded in STOP_EN or folded in _FUNCTION_DE:
        return False
    if language == "en":
        from .keywords import MORE_VERBS_EN, VERBS_EN
        return not (folded.endswith(("ed", "ly")) or folded in VERBS_EN or folded in MORE_VERBS_EN)
    return not _known(text, "de") and not _known(text.capitalize(), "de") and _known(folded, "en")


def _build_index(fact: Fact) -> _Index:
    words = toks(fact.text)
    keys: dict[str, set[str]] = {"de": set(), "en": set()}
    runs: dict[str, list[tuple[int, int]]] = {}
    for language in keys:
        for size in range(1, 6):
            for start in range(len(words) - size + 1):
                run = words[start:start + size]
                found = key(fact.text[run[0].start:run[-1].end], language)
                keys[language].add(found)
                spots = runs.setdefault(found, [])
                if (start, start + size) not in spots:
                    spots.append((start, start + size))
    language = language_of(fact.text)
    # Token i and token i + 1 make an open compound: only a space between them and the second a compound's word.
    partners = [index + 1 < len(words) and bool(re.fullmatch(r"[ \t]+", fact.text[words[index].end:words[index + 1].start]))
                and _partner(words[index + 1], language) for index in range(len(words))]
    concepts: set[str] = set()
    spans: list[tuple[int, int, str]] = []
    from .keywords import _esco_id
    for dictionary_language in ("de", "en"):
        extractor = _extractor(dictionary_language)
        hits, _ = extractor.dictionary(fact.text, words)
        for hit in hits:
            first = next((index for index, word in enumerate(words) if word.end > hit.start), len(words))
            end = next((index for index, word in enumerate(words) if word.start >= hit.end), len(words))
            if hit.source != "esco":
                spans.append((first, max(end, first + 1), hit.concept))
            # A one-word glossary or ESCO term that only opens an open compound ("Audit" in "Audit Trails") does not
            # name its concept; a tool does ("Excel" in "Excel models").
            if hit.kind != "tool" and end - first == 1 and partners[first]:
                continue
            concepts.add(hit.concept)
            # A glossary term of the fact also names its ESCO concept: "Projektleitung" matches "project management".
            if hit.kind != "tool":
                esco_id = hit.esco or _esco_id(extractor, hit.term, hit.canonical)
                if esco_id:
                    concepts.add(f"esco:{esco_id}")
    parts: set[str] = set()
    for word in words:
        parts.add(key(word.text, "de"))
        if len(word.text) > 7 and word.text[:1].isupper():
            parts |= {key(part, "de") for part in leaves(word.text)}
    return _Index(fact, keys, f" {fold(fact.text)} ", concepts, parts - {""}, [fold(word.text) for word in words],
                  runs, spans, partners)


# ------------------------------------------------------------------------------------------------- matching


def _forms(keyword: Keyword) -> set[str]:
    """The keyword's comparison keys. The extractor writes them in the ad's language; keys made with the other
    language's base forms read an English word as a German one ("plant" and "plan" are both "planen")."""
    forms = {form for form in keyword.forms if form}
    if forms:
        return forms
    return {key(keyword.term, "de"), key(keyword.term, "en"), key(keyword.canonical, "de"), key(keyword.canonical, "en")}


def _whole(keyword: Keyword, item: _Index, first: int, end: int) -> bool:
    """Is the fact's term at tokens ``first`` to ``end`` the keyword's whole term, not a part of a longer one?"""
    if keyword.kind == "tool":
        return True   # tools keep their rules: "SQL queries", "Excel models" name the tool
    # Inside a longer glossary term or product name of another concept ("Project" in "Microsoft Project").
    if any(start <= first and end <= stop and stop - start > end - first and concept != keyword.concept
           for start, stop, concept in item.spans):
        return False
    # The first word of an open compound ("Web Scraping", "Audit Trails", "Expert Choice"): one word only; a term of
    # several words keeps its meaning before a noun ("machine learning models").
    if end - first == 1 and first < len(item.partners) and item.partners[first]:
        return False
    return True


def _written_spans(keyword: Keyword, item: _Index) -> list[tuple[int, int]]:
    """Where the fact has the keyword as written: whole tokens, folded ("ETL-Strecken" is one token)."""
    wanted = [fold(word.text) for word in toks(keyword.term)]
    if not wanted:
        return []
    size = len(wanted)
    return [(start, start + size) for start in range(len(item.words) - size + 1)
            if item.words[start:start + size] == wanted]


def method(keyword: Keyword, item: _Index) -> str:
    """How the fact names the keyword ("" = not at all)."""
    written = fold(keyword.term).strip()
    if len(keyword.term) <= 3 and not keyword.concept.startswith("t:"):
        # "R", "Go", "C#", "BI": only where the fact names this very concept as written (the glossary's own rule),
        # never inside another name ("BI" in "Power BI"). A fact that is exactly this name (her skill "CRM", a tool of
        # a fact) names it too (HQ 2026-12-13: "CRM" in her skills did not count as CRM).
        return "exact" if keyword.concept in item.concepts or item.lowered.strip() == written else ""
    if written and any(_whole(keyword, item, first, end) for first, end in _written_spans(keyword, item)):
        return "exact"
    if keyword.kind == "tool" and written and re.search(rf"(?<![\w]){re.escape(written)}(?![\w])", item.lowered):
        return "exact"   # a tool's name inside a token ("Power-BI-Bericht") as before
    forms = _forms(keyword)
    if any(_whole(keyword, item, first, end) for form in forms for first, end in item.runs.get(form, ())):
        return "lemma"
    if keyword.concept in item.concepts and not keyword.concept.startswith("t:"):
        return "esco" if keyword.concept.startswith("esco:") else "alias"
    if keyword.esco and f"esco:{keyword.esco}" in item.concepts:
        return "esco"
    if keyword.kind == "tool":
        return ""
    if len(keyword.parts) >= 2 and all(part in item.parts for part in keyword.parts):
        return "compound"
    if not keyword.concept.startswith("t:"):
        return ""   # glossary and ESCO concepts match by their aliases only, never by a similar spelling
    try:
        from rapidfuzz import fuzz
    except ImportError:  # pragma: no cover - rapidfuzz is a default dependency
        return ""
    for form in forms:
        if len(form) < SPELLING_MIN:
            continue
        for candidate, spots in item.runs.items():
            if abs(len(candidate) - len(form)) > 2 or len(candidate) < SPELLING_MIN:
                continue
            if fuzz.ratio(form, candidate) >= SPELLING_SCORE and any(
                    _whole(keyword, item, first, end) for first, end in spots):
                return "spelling"
    return ""


def match(extraction: Extraction, facts: Sequence[Fact], *, hidden: Iterable[str] = (),
          cv_data: Mapping[str, Any] | None = None) -> Match:
    """Every keyword of the ad with the facts that back it (see the module text). ``hidden``: keywords the person
    marked "Not mine" (their concepts or comparison keys); they stay in the count but leave the list of gaps."""
    indexes = [index(fact) for fact in facts]
    hidden_set = {str(item) for item in hidden}
    rows: list[Row] = []
    for keyword in extraction.keywords:
        backings = []
        for item in indexes:
            how = method(keyword, item)
            if how:
                backings.append(Backing(item.fact.id, item.fact.text[:200], how, item.fact.level, item.fact.source,
                                        item.fact.station, item.fact.word))
        applied = [backing for backing in backings if backing.level == "applied"]
        if applied:
            status = "backed"
        elif backings:
            status = "basic"     # basic knowledge only: never written as experience, a must-have stays open
        else:
            status = "missing"
        if status != "backed" and (keyword.concept in hidden_set or set(keyword.forms) & hidden_set):
            status = "hidden"
        backings.sort(key=lambda backing: (backing.level != "applied", METHODS.index(backing.method),
                                           backing.source != "ledger"))
        rows.append(Row(keyword, status, backings[:6]))
    return Match(rows, _languages(extraction, cv_data), extraction.degree or {}, _years(extraction, cv_data))


_RANK = {"A1": 1, "A2": 2, "B1": 3, "B2": 4, "C1": 5, "C2": 6, "Muttersprache": 7}
_NAMES = {"de": "deutsch", "en": "englisch", "fr": "franzoesisch", "es": "spanisch", "it": "italienisch",
          "pl": "polnisch", "ru": "russisch", "ar": "arabisch", "zh": "chinesisch", "tr": "tuerkisch",
          "nl": "niederlaendisch", "pt": "portugiesisch"}


def _languages(extraction: Extraction, cv_data: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """The languages the ad asks for against the person's levels (a knock-out shown apart, never a keyword)."""
    own = {}
    for entry in (cv_data or {}).get("languages") or []:
        name = fold(entry.get("language") or entry.get("name") or "")
        own[name] = str(entry.get("level") or "")
    out = []
    for entry in extraction.languages:
        name = _NAMES.get(entry["code"], entry["code"])
        mine = next((level for language, level in own.items() if language.startswith(name[:5])
                     or name.startswith(language[:5]) or (entry["code"] == "en" and language.startswith("english"))
                     or (entry["code"] == "de" and language.startswith("german"))), "")
        asked = entry.get("level") or ""
        met = bool(mine) and (not asked or _RANK.get(mine, 0) >= _RANK.get(asked, 0))
        out.append({**entry, "mine": mine, "met": met})
    return out


def _years(extraction: Extraction, cv_data: Mapping[str, Any] | None) -> dict[str, Any]:
    """Years of work the CV data shows (months of all stations, overlaps counted once) against the ad's minimum."""
    from datetime import date
    from .cvdata import parse_month_year
    months: set[tuple[int, int]] = set()
    today = date.today()
    for station in (cv_data or {}).get("work") or []:
        start = parse_month_year(station.get("start"))        # (year, month); month 0 when only the year is known
        end = (today.year, today.month) if station.get("current") else parse_month_year(station.get("end"))
        if not start or not end:
            continue
        year, month = start[0], start[1] or 1
        last = (end[0], end[1] or 12)
        while (year, month) <= last:
            months.add((year, month))
            month += 1
            if month > 12:
                month, year = 1, year + 1
    have = round(len(months) / 12, 1)
    asked = extraction.years
    return {"asked": asked, "have": have, "met": asked is None or have >= asked}
