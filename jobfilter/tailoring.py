"""One job's CV, adapted to its ad from the person's own data (CV Tailoring chat, step 2).

Input: the family's selection file (the family CV as data, ``cvbuild``), ``lebenslauf_daten.yaml``, the evidence
ledger ``nachweise.yaml`` and the requirement matrix of the ad (``requirements.py``). Output: a selection for this
job that ``cvbuild.validate_selection`` accepts, and the changes against the family CV, each with the ad terms it
serves. Nothing is written here and nothing is generated: every line of the tailored CV is a line of the family
CV, a station description of ``lebenslauf_daten.yaml`` or a confirmed T1 statement of the ledger for the same
station, every added skill is a skill of ``lebenslauf_daten.yaml``, a T1 tool or a short T1 statement, and every
line passes the evidence checker (kind "cv") on its own before the whole CV is checked again by ``cvbuild``.
Tier rules: only T1 entries the person confirmed are shown as applied experience; T2 tools go on the
Grundkenntnisse line only; tier U and unconfirmed entries are never printed (the preview names them for
confirmation).

Matching after varunr89/resume-tailoring-skill (MIT, design only, no code copied; THIRD_PARTY_NOTICES.md): each
requirement of the ad against each piece of evidence, as direct (40: the same term, tool or compound), transferable
(30: the same head noun, skill group or a tool that implies it), adjacent (20: the same domain word, a related skill
group or a tool of the same kind) and impact (10: a result or a number); confidence = the weighted sum, 0 to 100.
Ranking, bullet budget and floors after ndf14685/resume-as-code (MIT, design only): a station is worth what its
best matches are worth (rank decay), bands high, medium and low give the bullets, every station keeps at least one
bullet, evidence for a must-have is kept, and the total stays that of the family CV (plus two when the page count
does not grow). Order of stations, titles, dates, education and languages never changes.
"""
from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable, Mapping, Sequence

from .detail import context_entry
from .germantext import clean, contains_phrase, fold, numbers, split_compound, stem, tokens
from .requirements import BASE_NOUNS, Matrix, Requirement, _catalogue

WEIGHTS = {"direct": 40, "transferable": 30, "adjacent": 20, "impact": 10}
BANDS = ((90, "direct"), (75, "transferable"), (60, "adjacent"), (45, "weak"), (0, "gap"))  # varunr89's bands
PRIORITY_FACTOR = {"must": 3.0, "title": 2.0, "task": 1.6, "nice": 1.2, "body": 0.8}  # bullet score per requirement
BAND_BULLETS = (("high", 0.55, 4), ("medium", 0.22, 2), ("low", 0.0, 1))           # resume-as-code's bands
EXTRA_BULLETS = 2       # beyond the family CV's number of bullets, only while the page count stays the same
LINES_PER_PAGE = 50     # A4, 2 cm margins, Calibri 10.5 pt (cvbuild.render_docx); checked with LibreOffice
CHARS_PER_LINE = {"paragraph": 95, "bullet": 90, "competency": 90, "contact": 95}
DUPLICATE = 0.6         # share of a shorter line's content words found in a longer one: the same fact
RESULT_VERBS = re.compile(
    r"\b(?:verkürz\w*|verkuerz\w*|senk\w*|steiger\w*|erhöh\w*|erhoeh\w*|reduzier\w*|automatisier\w*|"
    r"verbesser\w*|optimier\w*|beschleunig\w*|spar\w*|halbier\w*|verdoppel\w*|gewonnen|gewann)\b", re.IGNORECASE)
# Skill groups (folded words, stemmed when read): the same capability in other words is transferable.
GROUPS: dict[str, tuple[str, ...]] = {
    "report": ("bericht", "berichte", "reporting", "report", "reports", "berichtswesen", "auswertung", "auswertungen",
               "dashboard", "dashboards"),
    "quality": ("datenqualitaet", "qualitaet", "qualitaetspruefung", "qualitaetspruefungen", "qualitaetssicherung",
                "bereinigung", "datenbereinigung", "bereinigte", "pruefung", "pruefungen", "validierung",
                "plausibilisierung", "qualitaetskontrolle"),
    "analysis": ("analyse", "analysen", "datenanalyse", "auswertung", "auswertungen", "analytics", "analysis", "untersuchung"),
    "kpi": ("kennzahl", "kennzahlen", "kpi", "kpis", "controlling", "abweichung", "abweichungen"),
    "stakeholder": ("stakeholder", "stakeholders", "stakeholderkommunikation", "abstimmung", "fachbereich", "fachbereiche",
                    "schnittstelle", "schnittstellen", "ansprechpartner", "stimmt", "stimmte"),
    "visual": ("visualisierung", "datenvisualisierung", "dashboard", "dashboards", "diagramm", "praesentation"),
    "forecast": ("prognose", "prognosen", "forecast", "forecasting", "vorhersage", "zeitreihe", "zeitreihen", "series",
                 "nachfrageprognose", "absatzprognose", "prognosemodell", "prognosemodelle", "prognosemodellen",
                 "zeitreihenmodell", "zeitreihenmodellen", "zeitreihenanalyse"),
    "model": ("modell", "modelle", "modellen", "modellierung", "maschinell", "lernen", "klassifikation", "regression",
              "models", "model"),
    "statistics": ("statistik", "statistisch", "statistische", "statistiker", "hochrechnung", "gewichtung",
                   "stichprobe", "statistics"),
    "project": ("projekt", "projekte", "projekten", "projektkoordination", "projektmanagement", "koordination", "planung"),
    "process": ("prozess", "prozesse", "prozessanalyse", "prozessoptimierung", "geschaeftsprozess", "geschaeftsprozessen",
                "ablauf", "ablaeufe", "optimierung", "verbesserung"),
    "masterdata": ("stammdaten", "stammdatenpflege", "datenpflege", "materialstammdaten", "lieferantenstammdaten"),
    "support": ("anwender", "anwenderbetreuung", "anwendungsbetreuung", "support", "betreuung", "betreute", "betreut",
                "key", "user", "nutzer", "helpdesk"),
    "erp": ("erp", "sap", "dynamics", "navision"),
    "teaching": ("tutorium", "tutorien", "schulung", "schulungen", "lehre", "vermittlung", "workshop", "uebung",
                 "uebungsdaten", "studierende"),
    "documentation": ("dokumentation", "dokumentiert", "dokumentierte", "dokumentieren", "document", "documentation"),
    "automation": ("automatisierung", "automatisiert", "automatisierte", "skript", "skripte"),
    "data_prep": ("aufbereitung", "datenaufbereitung", "bereinigung", "transformation", "etl", "datensatz", "datensaetze",
                  "datasets", "dataset", "clean", "cleaning",
                  "aufbereitet", "bereitete"),
    "sales": ("vertrieb", "vertriebsdaten", "sales", "absatz", "umsatz"),
    "purchasing": ("einkauf", "beschaffung", "lieferant", "lieferanten", "procurement"),
    "logistics": ("logistik", "lager", "lagerstandort", "lagerstandorte", "lagerstandorten", "supply", "auslastung"),
}
# Activities that say little without their object ("Pflege der Datenmodelle", "Pflege von Stammdaten"): on their own
# they never earn a line or a new order.
ACTIONS = frozenset(stem(fold(word)) for word in """
Pflege Betreuung Aufbereitung Abstimmung Bereinigung Prüfung Koordination Planung Steuerung Durchführung Mitarbeit
Umsetzung Evaluation Präsentation Sicherstellung Analyse Dokumentation Unterstützung Begleitung Bearbeitung Erstellung
""".split())
RELATED = {("report", "visual"), ("report", "kpi"), ("analysis", "statistics"), ("forecast", "model"),
           ("forecast", "statistics"), ("model", "statistics"), ("quality", "data_prep"), ("stakeholder", "project"),
           ("process", "project"), ("masterdata", "erp"), ("erp", "support"), ("support", "teaching"),
           ("analysis", "report"), ("documentation", "quality"), ("automation", "report"), ("masterdata", "purchasing")}
# Tools that imply another ("pandas" is Python), and kinds of tools (Tableau and Power BI are both BI tools).
IMPLIES = {"pandas": "python", "numpy": "python", "scikitlearn": "python", "sklearn": "python", "scipy": "python",
           "statsmodels": "python", "matplotlib": "python", "seaborn": "python", "pyspark": "python",
           "jupyter": "python", "tidyverse": "r", "dplyr": "r", "ggplot2": "r", "rstudio": "r", "vba": "excel",
           "powerquery": "excel", "postgresql": "sql", "mysql": "sql", "sqlserver": "sql", "sqlite": "sql",
           "microsoftsqlserver": "sql", "bigquery": "sql", "snowflake": "sql", "github": "git", "gitlab": "git"}
TOOL_KINDS: dict[str, tuple[str, ...]] = {
    "bi": ("tableau", "powerbi", "qlik", "qlikview", "qliksense", "looker", "lookerstudio", "metabase", "superset",
           "cognos", "microstrategy"),
    "sql": ("sql", "mysql", "postgresql", "postgres", "sqlserver", "microsoftsqlserver", "oracle", "sqlite", "bigquery",
            "snowflake", "redshift", "databricks", "synapse"),
    "python": ("python", "pandas", "numpy", "scikitlearn", "sklearn", "scipy", "statsmodels", "jupyter", "pyspark"),
    "ml": ("scikitlearn", "sklearn", "tensorflow", "pytorch", "keras", "xgboost", "lightgbm"),
    "stats": ("r", "spss", "ibmspss", "sas", "stata", "minitab", "eviews", "jmp"),
    "erp": ("sap", "saps4hana", "s4hana", "saperp", "dynamics365", "microsoftdynamics", "microsoftdynamics365",
            "navision", "odoo"),
    "sheet": ("excel", "microsoftexcel", "msexcel", "googlesheets"),
    "bigdata": ("spark", "pyspark", "databricks", "hadoop", "hive"),
    "cloud": ("aws", "azure", "microsoftazure", "gcp", "googlecloud"),
    "vcs": ("git", "github", "gitlab", "bitbucket"),
    "orchestration": ("airflow", "dbt", "prefect"),
}


_ROOT_ENDINGS = ("ierungen", "ierung", "ationen", "ation", "ungen", "ung", "ierten", "ierte", "iert", "ieren", "ten",
                 "te", "en", "e", "t")


def root(word: str) -> str:
    """The activity in a noun or verb: "Automatisierung" and "automatisierte" -> "automatis", "Pflege" and "pflegte"
    -> "pfleg". At least four letters stay."""
    word = fold(word)
    for ending in _ROOT_ENDINGS:
        if word.endswith(ending) and len(word) - len(ending) >= 4:
            return word[: -len(ending)]
    return word


def _stems(words: Iterable[str]) -> frozenset[str]:
    return frozenset(stem(fold(word)) for word in words)


_GROUP_OF: dict[str, set[str]] = {}
for _name, _words in GROUPS.items():
    for _word in _stems(_words):
        _GROUP_OF.setdefault(_word, set()).add(_name)
_KINDS_OF: dict[str, set[str]] = {}
for _name, _keys in TOOL_KINDS.items():
    for _key in _keys:
        _KINDS_OF.setdefault(_key, set()).add(_name)


# ------------------------------------------------------------------------------------------------- evidence


@dataclass
class Unit:
    """One piece of evidence: a bullet, a skill, a profile text or a fixed CV line (title, education)."""
    id: str
    kind: str                 # bullet, skill, profile, project, fixed
    text: str
    station: str = ""
    source: str = ""          # family, cv-data, ledger, skills, basic
    entry: str = ""           # ledger id
    printable: bool = True
    why_not: str = ""         # why it may not be printed (tier U, not confirmed, the checker's finding)
    seq: tuple[str, ...] = ()
    words: frozenset[str] = frozenset()
    parts: frozenset[str] = frozenset()
    tools: frozenset[str] = frozenset()
    groups: frozenset[str] = frozenset()
    roots: frozenset[str] = frozenset()
    impact: bool = False


def _content(text: str) -> set[str]:
    from .requirements import FUNCTION_WORDS
    return {token.stem for token in tokens(clean(text)) if token.folded not in FUNCTION_WORDS and len(token.folded) > 2}


def _skill_statement(statement: str) -> bool:
    """A T1 statement of one to three nouns ("Projektkoordination", "Stakeholderkommunikation") is a skill, no bullet."""
    words = tokens(clean(statement.strip(" .")))
    return 1 <= len(words) <= 3 and all(token.text[:1].isupper() for token in words) \
        and not re.search(r"(?:te|ten|t)$", words[0].folded) and not any(token.folded in {"grundkenntnisse"} for token in words)


def same_fact(left: str, right: str) -> bool:
    """Two lines tell the same fact when most content words of the shorter one are in the longer one."""
    a, b = _content(left), _content(right)
    if not a or not b:
        return fold(left).strip(" .") == fold(right).strip(" .")
    small, large = (a, b) if len(a) <= len(b) else (b, a)
    return len(small & large) / len(small) >= DUPLICATE


class Analyser:
    """Reads texts into stems, compound parts, tools and skill groups with one vocabulary."""

    def __init__(self, texts: Iterable[str], extra_tools: Iterable[str] = ()) -> None:
        self.catalogue = _catalogue(extra_tools)
        known = set(BASE_NOUNS) | set(_GROUP_OF)
        for text in texts:
            for token in tokens(clean(text)):
                if len(token.folded) >= 3:
                    known.add(token.stem)
        self.known = frozenset(known)
        self._parts: dict[str, tuple[str, ...]] = {}

    def parts(self, word: str) -> tuple[str, ...]:
        if word not in self._parts:
            self._parts[word] = split_compound(word, self.known)
        return self._parts[word]

    def tools(self, text: str) -> frozenset[str]:
        from .evidence import CASE_SENSITIVE_TOOLS, tool_key
        source = clean(text)
        toks = tokens(source)
        folded = [token.folded for token in toks]
        found: set[str] = set()
        used = [False] * len(toks)
        for parts, name in self.catalogue:
            size = len(parts)
            for index in range(len(toks) - size + 1):
                if any(used[index:index + size]) or tuple(folded[index:index + size]) != parts:
                    continue
                written = source[toks[index].start:toks[index + size - 1].end]
                if name in CASE_SENSITIVE_TOOLS and written != CASE_SENSITIVE_TOOLS[name]:
                    continue
                if name == "r" and not re.search(r"(?:\b(?:in|mit|und|sowie|oder)\s+R\b|\bR\s*(?:,|und|oder|sowie|\)|-|/))",
                                                 source[max(0, toks[index].start - 8):toks[index].end + 9]):
                    continue
                found.add(tool_key(name))
                for position in range(index, index + size):
                    used[position] = True
        return frozenset(found)

    def unit(self, unit: Unit) -> Unit:
        toks = tokens(clean(unit.text))
        seq = tuple(token.stem for token in toks)
        parts: set[str] = set()
        for token in toks:
            parts.add(token.stem)
            parts.update(self.parts(token.folded))
        groups = {group for word in parts for group in _GROUP_OF.get(word, ())}
        has_number = any(number.value for number in numbers(unit.text, words=False))
        unit.seq, unit.words, unit.parts = seq, frozenset(seq), frozenset(parts)
        unit.roots = frozenset(root(token.folded) for token in toks) | frozenset(root(part) for part in parts)
        unit.tools = self.tools(unit.text)
        unit.groups = frozenset(groups)
        unit.impact = has_number or bool(RESULT_VERBS.search(unit.text))
        return unit


# ------------------------------------------------------------------------------------------------- matching


@dataclass
class Match:
    requirement: str
    unit: str
    direct: float = 0.0
    transferable: float = 0.0
    adjacent: float = 0.0
    impact: float = 0.0
    literal: bool = False      # the term itself (or the tool) stands in the evidence
    contained: bool = False    # the term stands inside a word of the evidence ("Stakeholder" in "Stakeholderkommunikation")

    @property
    def confidence(self) -> int:
        return round(WEIGHTS["direct"] * self.direct + WEIGHTS["transferable"] * self.transferable
                     + WEIGHTS["adjacent"] * self.adjacent + WEIGHTS["impact"] * self.impact)

    @property
    def band(self) -> str:
        return next(name for floor, name in BANDS if self.confidence >= floor)

    @property
    def category(self) -> str:
        return "direct" if self.direct else "transferable" if self.transferable else "adjacent" if self.adjacent else "gap"


def _requirement_parts(requirement: Requirement, analyser: Analyser) -> tuple[str, ...]:
    if requirement.parts:
        return requirement.parts
    last = requirement.stems[-1] if requirement.stems else ""
    return analyser.parts(last) if last else ()


def match(requirement: Requirement, unit: Unit, analyser: Analyser) -> Match:
    """How one piece of evidence serves one requirement (varunr89's four criteria, 0 or 1 each, direct 0.7 when
    the term stands inside a compound of the evidence: "Stakeholder" in "Stakeholderkommunikation")."""
    found = Match(requirement.key, unit.id)
    if requirement.kind == "tool":
        key = requirement.key.removeprefix("tool:")
        if key in unit.tools:
            found.direct, found.literal = 1.0, True
        elif any(len(tool) >= 3 and key.startswith(tool) for tool in unit.tools):
            # "SAP S/4HANA" for "SAP": a version of the person's tool; for basic knowledge it is the same verdict.
            found.direct, found.literal = 0.7, unit.kind == "basic"
        elif any(IMPLIES.get(tool) == key for tool in unit.tools):
            found.transferable = 1.0
        elif _KINDS_OF.get(key, set()) & {kind for tool in unit.tools for kind in _KINDS_OF.get(tool, ())}:
            found.adjacent = 1.0
    else:
        stems = list(requirement.stems)
        parts = _requirement_parts(requirement, analyser)
        if stems and contains_phrase(list(unit.seq), stems):
            found.direct, found.literal = 1.0, True
        elif len(stems) == 1 and len(parts) >= 2 and all(
                part in unit.parts or (len(root(part)) >= 5 and root(part) in unit.roots) for part in parts):
            found.direct = 1.0            # "Vertriebsberichte" for "Berichte für den Vertrieb", "Wundversorgung" for
            #                               "versorgt Wunden" (a part as noun or verb: the same activity)
        elif len(stems) == 1 and stems[0] in unit.parts and len(stems[0]) >= 4:
            found.direct, found.contained = 0.7, True   # the term inside a compound of the evidence
        elif len(stems) == 1 and root(stems[0]) in unit.roots and len(root(stems[0])) >= 5:
            found.direct = 1.0            # the same activity as noun and verb: "Automatisierung", "automatisierte"
        elif len(stems) >= 2 and _near(stems, unit.seq):
            found.direct = 0.7            # the words of a phrase close together, not next to each other
        if not found.direct:
            head = parts[-1] if parts else (stems[-1] if stems else "")
            groups = {group for word in (*stems, *parts) for group in _GROUP_OF.get(word, ())}
            if (head and head in unit.parts and len(head) >= 4) or groups & unit.groups:
                found.transferable = 1.0
            else:
                modifiers = set(parts[:-1]) | set(stems[:-1])
                related = {pair for pair in RELATED if (pair[0] in groups and pair[1] in unit.groups)
                           or (pair[1] in groups and pair[0] in unit.groups)}
                if (modifiers & unit.parts) or related:
                    found.adjacent = 1.0
    if found.direct:
        found.transferable = found.adjacent = 1.0
    elif found.transferable:
        found.adjacent = 1.0
    if unit.impact and (found.direct or found.transferable or found.adjacent):
        found.impact = 1.0
    return found


def _content_roots(text: str) -> set[str]:
    from .requirements import FUNCTION_WORDS
    return {root(token.folded) for token in tokens(clean(text))
            if len(token.folded) >= 4 and token.folded not in FUNCTION_WORDS}


def _repeats(left: set[str], right: set[str]) -> bool:
    """Two lines say the same when every content word of the shorter one is in the other ("Auffüllen der Regale" and
    "Füllt die Regale auf": a separable verb counts as the same word)."""
    small, large = (left, right) if len(left) <= len(right) else (right, left)
    if not small:
        return False
    return all(any(word == other or (min(len(word), len(other)) >= 4 and (word.endswith(other) or other.endswith(word)))
                   for other in large) for word in small)


def _without_repeats(units: Sequence[Unit], family: Sequence[str]) -> list[Unit]:
    """The units in their order without a line that repeats one already kept; of two such lines the family's own
    bullet stays (Setup for Everyone, 2026-12-02: a CV-data line and a ledger fact often say the same)."""
    kept: list[Unit] = []
    for unit in units:
        roots = _content_roots(unit.text)
        twin = next((index for index, other in enumerate(kept) if _repeats(roots, _content_roots(other.text))), None)
        if twin is None:
            kept.append(unit)
        elif unit.text in family and kept[twin].text not in family:
            kept[twin] = unit
    return kept


def _near(words: Sequence[str], seq: Sequence[str], window: int = 4) -> bool:
    positions = [[index for index, value in enumerate(seq) if value == word] for word in words]
    if not all(positions):
        return False
    return max(min(group) for group in positions) - min(min(group) for group in positions) < window + len(words)


def unit_score(matches: Iterable[tuple[Requirement, Match]]) -> float:
    """Worth of one piece of evidence for the job: its best matches count most (resume-as-code's rank decay)."""
    contributions = sorted((requirement.weight * PRIORITY_FACTOR[requirement.priority] * item.confidence / 100
                            for requirement, item in matches if item.confidence >= 20), reverse=True)
    return round(sum(value / (1.0 + 0.45 * rank) for rank, value in enumerate(contributions)), 4)


# ------------------------------------------------------------------------------------------------- the CV plan


@dataclass
class Change:
    id: str
    kind: str                  # profile, skills-order, skill-add, basic-add, bullet-add, bullet-drop, bullet-order,
                               # bullet-wording, rephrase
    reason: str
    terms: list[str] = field(default_factory=list)
    station: str = ""
    before: Any = None
    after: Any = None
    active: bool = True

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Tailoring:
    family: str
    base: dict[str, Any]
    selection: dict[str, Any]
    plan: dict[str, Any]
    changes: list[Change] = field(default_factory=list)
    requirements: list[dict[str, Any]] = field(default_factory=list)
    coverage: dict[str, Any] = field(default_factory=dict)
    pages: dict[str, Any] = field(default_factory=dict)
    findings: list[str] = field(default_factory=list)
    matrix: dict[str, Any] = field(default_factory=dict)

    @property
    def changed(self) -> bool:
        return any(change.active for change in self.changes)

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["changes"] = [change.as_dict() for change in self.changes]
        return data


def _bullets(item: Mapping[str, Any], cv_data: Mapping[str, Any]) -> list[str]:
    from .cvdata import stations
    if item.get("bullets") is not None:
        return list(item["bullets"])
    return list(stations(cv_data).get(item["id"], {}).get("description") or [])


def split_items(details: str) -> list[str]:
    """The items of a competence line, commas inside brackets kept: "Python (pandas, scikit-learn), SQL"."""
    items, depth, current = [], 0, ""
    for char in str(details or ""):
        if char in "([":
            depth += 1
        elif char in ")]":
            depth = max(0, depth - 1)
        if char == "," and depth == 0:
            items.append(current.strip())
            current = ""
            continue
        current += char
    if current.strip():
        items.append(current.strip())
    return items


def estimate_lines(content: Mapping[str, Any]) -> float:
    """Lines the rendered CV takes (cvbuild.render_docx layout): wrapped text plus the space of headings."""
    from .cvbuild import _blocks, station_line
    total = 0.0
    for block in _blocks(content):
        kind = block[0]
        if kind == "name":
            total += 1.6
        elif kind == "heading":
            total += 1.9
        elif kind == "entry":
            # A station too long to share its first line with its dates goes on to a second line (cvbuild.station_line).
            first, rest = station_line(block[3] if len(block) > 3 else (block[1],), block[2])
            total += 1.25 + (1.05 if rest else 0.0)
        elif kind == "photo":
            total += 0.0  # beside the name, headline and contact lines, as tall as they are (cvbuild.render_docx)
        else:
            text = block[1] if kind != "competency" else f"{block[1]}: {block[2]}"
            total += max(1, math.ceil(len(text) / CHARS_PER_LINE.get(kind, 95))) * 1.05
    return round(total, 2)


def page_count(content: Mapping[str, Any]) -> int:
    return max(1, math.ceil(estimate_lines(content) / LINES_PER_PAGE))


def apply(base: Mapping[str, Any], plan: Mapping[str, Any], changes: Sequence[Change]) -> dict[str, Any]:
    """The selection with the active changes applied to the family's selection (each change can be undone alone)."""
    active = {change.id for change in changes if change.active}
    by_id = {change.id: change for change in changes}
    selection = {key: (list(value) if isinstance(value, list) else dict(value) if isinstance(value, dict) else value)
                 for key, value in base.items()}
    if "profile" in active:
        selection["profile"] = by_id["profile"].after
    lines = [dict(item) for item in base.get("competencies") or []]
    if "skills-order" in active:
        order = plan["skills"]["order"]
        lines = [dict(lines[index], details=", ".join(plan["skills"]["items"][str(index)])) for index in order]
        names = [base["competencies"][index]["name"] for index in order]
    else:
        names = [item["name"] for item in lines]
    for change in changes:
        if change.kind == "skill-add" and change.id in active:
            target = names.index(change.station) if change.station in names else len(lines) - 1
            if target < 0:
                continue
            items = split_items(lines[target]["details"])
            if change.after not in items:
                lines[target]["details"] = ", ".join([*items, change.after])
    for change in changes:
        # ATS Match (jobfilter/atswriter.py): a skills line reworded with backed keywords, found by its group name.
        if change.kind == "skills-line" and change.id in active:
            for line in lines:
                if line.get("name") == change.station:
                    line["details"] = change.after
    selection["competencies"] = lines
    basic = list(base.get("basic_knowledge") or [])
    for change in changes:
        if change.kind == "basic-add" and change.id in active and change.after not in basic:
            basic.append(change.after)
    selection["basic_knowledge"] = basic
    stations = []
    for item in base.get("stations") or []:
        station = plan["stations"].get(item["id"])
        if station is None:
            stations.append(dict(item))
            continue
        bullets = [text for index, text in enumerate(station["base"])
                   if f"bullet-drop:{item['id']}:{index}" not in active]
        added = [text for index, text in enumerate(station["added"]) if f"bullet-add:{item['id']}:{index}" in active]
        ranked = station["ranked"]
        if f"bullet-order:{item['id']}" in active:
            bullets = sorted([*bullets, *added], key=lambda text: ranked.index(text) if text in ranked else len(ranked))
        else:
            bullets = [*bullets, *sorted(added, key=lambda text: ranked.index(text) if text in ranked else len(ranked))]
        stations.append({**item, "bullets": bullets})
    selection["stations"] = stations
    rephrased = {change.before: change.after for change in changes
                 if change.kind in {"bullet-wording", "rephrase"} and change.id in active}
    if rephrased:
        def final(text: str) -> str:
            # A reworded line can rest on another wording of the same fact: follow the chain.
            for _ in range(4):
                if text not in rephrased:
                    break
                text = rephrased[text]
            return text
        selection["profile"] = final(selection["profile"])
        selection["stations"] = [{**item, "bullets": [final(text) for text in item["bullets"]]}
                                 for item in selection["stations"]]
    # A profile sentence is never repeated as a bullet (Letters, 2026-12-11): the bullet that says the same goes.
    profile_sentences = [part for part in re.split(r"(?<=[.!?])\s+", str(selection.get("profile") or "")) if part.strip()]
    if profile_sentences:
        from .hooks import _same_sentence
        selection["stations"] = [{**item, "bullets": [text for text in item.get("bullets") or []
                                                      if not any(_same_sentence(text, part) for part in profile_sentences)]}
                                 for item in selection.get("stations") or []]
    return selection


def _style(bullets: Sequence[str]) -> str:
    """"." when every family bullet of a station ends with a full stop, "" when none does, else "mixed"."""
    ends = {text.rstrip().endswith((".", "!", "?")) for text in bullets}
    return "." if ends == {True} else "" if ends == {False} else "mixed"


def _punctuate(text: str, style: str) -> str:
    """An added line takes the station's punctuation: only the full stop changes, never a word."""
    text = text.rstrip()
    if style == "." and not text.endswith((".", "!", "?")):
        return text + "."
    if style == "" and text.endswith(".") and not text.endswith(".."):
        return text[:-1]
    return text


def _label(requirement: Requirement) -> str:
    return f"'{requirement.term}' ({requirement.priority})"


def _reason(served: list[tuple[Requirement, Match]], prefix: str) -> tuple[str, list[str]]:
    served = sorted(served, key=lambda pair: (-pair[1].direct, -pair[1].confidence,
                                              -pair[0].weight * PRIORITY_FACTOR[pair[0].priority], pair[0].term))
    shown = [f"'{requirement.term}' ({requirement.priority}, {item.category} {item.confidence} %)" for requirement, item in served[:3]]
    return f"{prefix}: serves " + ", ".join(shown), [requirement.term for requirement, _ in served]


class Tailor:
    """Builds the plan for one job. ``check`` tells whether one CV line may be printed (the evidence checker)."""

    def __init__(
        self, cv_data: Mapping[str, Any], selection: Mapping[str, Any], matrix: Matrix, *,
        ledger: Mapping[str, Any] | None = None, tier2: Iterable[str] = (), other_profiles: Mapping[str, str] | None = None,
        check=None, profile: Mapping[str, Any] | None = None,
    ) -> None:
        from .cvdata import stations
        self.cv = cv_data
        self.base = selection
        self.matrix = matrix
        self.ledger = ledger or {}
        self.tier2 = [str(item) for item in tier2 if str(item).strip()]
        self.others = dict(other_profiles or {})
        self.check = check or (lambda text: [])
        self.profile_data = profile or {}
        self.known = stations(cv_data)
        texts = [item.term for item in matrix.requirements]
        texts += [str(selection.get("profile") or ""), *self.others.values()]
        for item in selection.get("stations") or []:
            texts += _bullets(item, cv_data)
        for entry in self.ledger.get("entries") or []:
            texts.append(entry["statement"])
        texts += [str(skill) for skill in cv_data.get("skills") or []]
        self.analyser = Analyser(texts, [*self.tier2, *(str(skill) for skill in cv_data.get("skills") or [])])
        self.units: list[Unit] = []
        self.variants: dict[str, list[Unit]] = {}
        self.matches: dict[str, dict[str, Match]] = {}
        self.skill_tools = self.analyser.tools(" , ".join(f"{line.get('name', '')}: {line.get('details', '')}"
                                                          for line in selection.get("competencies") or []))

    # -- evidence -------------------------------------------------------------------------------------

    def _printable(self, unit: Unit) -> Unit:
        if unit.printable:
            findings = self.check(unit.text)
            if findings:
                unit.printable = False
                unit.why_not = "; ".join(getattr(item, "message", str(item)) for item in findings)[:300]
        return self.analyser.unit(unit)

    def evidence(self) -> list[Unit]:
        units: list[Unit] = []
        fixed = []
        for item in self.base.get("stations") or []:
            entry = self.known[item["id"]]
            fixed.append(Unit(f"title:{item['id']}", "fixed", f"{entry['title']} {entry['employer']}", item["id"], "cv-data"))
            pool: list[tuple[str, str, str]] = [(text, "family", "") for text in _bullets(item, self.cv)]
            pool += [(text, "cv-data", "") for text in entry.get("description") or []]
            for record in self.ledger.get("entries") or []:
                # Details that only give a story's context (situation, task, time span; jobfilter/detail.py) are
                # never CV bullets on their own.
                if record["station"] == item["id"] and not _skill_statement(record["statement"]) \
                        and not context_entry(record["id"]):
                    pool.append((record["statement"], "ledger", record["id"]))
            kept: list[tuple[str, str, str]] = []
            variants: dict[int, list[tuple[str, str, str]]] = {}
            for text, source, entry_id in pool:
                twin = next((index for index, (other, _, _) in enumerate(kept) if same_fact(text, other)), None)
                if twin is not None:
                    if fold(text).strip(" .") != fold(kept[twin][0]).strip(" ."):
                        variants.setdefault(twin, []).append((text, source, entry_id))
                    continue
                kept.append((text, source, entry_id))
            for index, (text, source, entry_id) in enumerate(kept):
                unit = Unit(f"b:{item['id']}:{index}", "bullet", text, item["id"], source, entry_id)
                record = next((value for value in self.ledger.get("entries") or [] if value["id"] == entry_id), None)
                if record is not None:
                    if record["tier"] != "T1":
                        unit.printable, unit.why_not = False, f"ledger {entry_id} is tier {record['tier']}, never printed"
                    elif not record["confirmed"]:
                        unit.printable, unit.why_not = False, f"ledger {entry_id} is not confirmed yet"
                    elif any(number["provenance"] == "cannot-confirm" for number in record["numbers"]):
                        unit.printable, unit.why_not = False, f"ledger {entry_id} has a number nobody can confirm"
                units.append(self._printable(unit))
                for number, (other, other_source, other_entry) in enumerate(variants.get(index, [])):
                    variant = Unit(f"{unit.id}:v{number}", "variant", other, item["id"], other_source, other_entry)
                    record = next((value for value in self.ledger.get("entries") or [] if value["id"] == other_entry), None)
                    if record is not None and (record["tier"] != "T1" or not record["confirmed"] or any(
                            value["provenance"] == "cannot-confirm" for value in record["numbers"])):
                        continue
                    self.variants.setdefault(unit.id, []).append(self._printable(variant))
        for item in self.base.get("education") or []:
            entry = self.known[item["id"]]
            text = " ".join(filter(None, (item.get("degree") or entry.get("degree", ""), entry.get("field", ""), entry.get("school", ""))))
            fixed.append(Unit(f"edu:{item['id']}", "fixed", text, item["id"], "cv-data"))
        for index, project in enumerate(self.base.get("projects") or []):
            text = " ".join(str(value) for value in (project.values() if isinstance(project, Mapping) else [project]))
            fixed.append(Unit(f"project:{index}", "project", text, "", "family"))
        units += [self.analyser.unit(unit) for unit in fixed]
        # Skills: the family's competence items, the CV data's skills, T1 tools and short T1 statements.
        seen: set[str] = set()
        for line in self.base.get("competencies") or []:
            for item in split_items(line.get("details", "")):
                seen.add(fold(item))
                units.append(self.analyser.unit(Unit(f"skill:{fold(item)}", "skill", item, line.get("name", ""), "family")))
        extra: list[tuple[str, str, str]] = [(str(skill), "cv-data", "") for skill in self.cv.get("skills") or []]
        for record in self.ledger.get("entries") or []:
            if record["tier"] == "T1" and record["confirmed"]:
                extra += [(tool, "ledger", record["id"]) for tool in record["tools"]]
                if _skill_statement(record["statement"]):
                    extra.append((record["statement"].strip(" ."), "ledger", record["id"]))
        for name, source, entry_id in extra:
            if fold(name) in seen or fold(name) in {fold(item) for item in self.tier2}:
                continue
            seen.add(fold(name))
            units.append(self._printable(Unit(f"skill:{fold(name)}", "skill", name, "", source, entry_id)))
        for name in self.tier2:
            units.append(self.analyser.unit(Unit(f"basic:{fold(name)}", "basic", name, "", "basic", printable=True)))
        # Evidence that is never printed but names what the person could confirm.
        for record in self.ledger.get("entries") or []:
            if record["tier"] == "U" or not record["confirmed"]:
                if not record["station"] or record["station"] not in {item["id"] for item in self.base.get("stations") or []}:
                    units.append(self.analyser.unit(Unit(f"ledger:{record['id']}", "pending", record["statement"],
                                                         record["station"], "ledger", record["id"], False,
                                                         f"ledger {record['id']} is tier U or not confirmed yet")))
        # Profile texts: the family's and those of the person's other families.
        units.append(self.analyser.unit(Unit("profile:family", "profile", str(self.base.get("profile") or ""), "", "family")))
        for family, text in sorted(self.others.items()):
            if text and fold(text) != fold(self.base.get("profile") or ""):
                units.append(self._printable(Unit(f"profile:{family}", "profile", text, "", family)))
        self.units = units
        return units

    def match_all(self) -> None:
        pool = [*self.units, *(unit for units in self.variants.values() for unit in units)]
        for requirement in self.matrix.requirements:
            self.matches[requirement.key] = {unit.id: match(requirement, unit, self.analyser) for unit in pool}

    def literal(self, unit: Unit) -> set[str]:
        return {requirement.key for requirement in self.matrix.requirements if requirement.priority in {"must", "title", "task"}
                and self.matches[requirement.key][unit.id].literal}

    def wording(self, unit: Unit) -> tuple[Unit | None, list[str]]:
        """Another wording of the same fact from the person's data, when it names more of the ad's own terms and
        phrases ("wiederkehrender Berichte") and loses no tool and no must-have the current wording names."""
        from .requirements import phrases_of
        best, best_score, best_phrases = None, 0, []
        mine = self.literal(unit)
        ad_phrases = set(self.matrix.phrases)
        my_phrases = phrases_of(unit.text) & ad_phrases
        for variant in self.variants.get(unit.id, []):
            if not variant.printable:
                continue
            theirs = self.literal(variant)
            lost = mine - theirs
            if any(key.startswith("tool:") or (self.matrix.get(key) and self.matrix.get(key).is_must) for key in lost):
                continue
            # A wording never loses a number ("für 25 Studierende pro Semester"), and a tool only when the ad does
            # not ask for it and the Fachkompetenzen still name it.
            mine_numbers = {round(number.value, 6) for number in numbers(unit.text, words=False)}
            if not mine_numbers <= {round(number.value, 6) for number in numbers(variant.text, words=False)}:
                continue
            if any(f"tool:{tool}" in {item.key for item in self.matrix.requirements} or tool not in self.skill_tools
                   for tool in unit.tools - variant.tools):
                continue
            their_phrases = phrases_of(variant.text) & ad_phrases
            score = 2 * (len(theirs - mine) - len(lost)) + len(their_phrases - my_phrases) - len(my_phrases - their_phrases)
            if score > best_score:
                best, best_score, best_phrases = variant, score, sorted(their_phrases - my_phrases)
        return best, best_phrases

    def best(self, requirement: Requirement, *, kinds: set[str] | None = None, printable: bool | None = True,
             units: Iterable[Unit] | None = None) -> tuple[Unit | None, Match | None]:
        pool = [unit for unit in (units if units is not None else self.units)
                if (kinds is None or unit.kind in kinds) and (printable is None or unit.printable == printable)]
        scored = [(unit, self.matches[requirement.key][unit.id]) for unit in pool]
        scored = [pair for pair in scored if pair[1].confidence > 0]
        if not scored:
            return None, None
        return max(scored, key=lambda pair: (pair[1].literal, pair[1].confidence, -self.units.index(pair[0])))

    # -- the plan -------------------------------------------------------------------------------------

    def served(self, unit: Unit, floor: int = 45) -> list[tuple[Requirement, Match]]:
        return [(requirement, self.matches[requirement.key][unit.id]) for requirement in self.matrix.requirements
                if self.matches[requirement.key][unit.id].confidence >= floor]

    def strong(self, unit: Unit) -> bool:
        """Evidence worth a line or a better place of its own: a direct match, or 75 % confidence, for a must-have,
        title or task that is more than an activity ("Pflege" alone is not), or two activities at once."""
        hits = [requirement for requirement, item in self.served(unit)
                if requirement.priority in {"must", "title", "task"} and (item.direct or item.confidence >= 75)]
        return any(requirement.key not in ACTIONS for requirement in hits) or len(hits) >= 2

    def build(self) -> tuple[dict[str, Any], list[Change]]:
        self.evidence()
        self.match_all()
        changes: list[Change] = []
        plan: dict[str, Any] = {"stations": {}, "skills": {}}
        bullets = [unit for unit in self.units if unit.kind == "bullet"]
        scores = {unit.id: unit_score((requirement, self.matches[requirement.key][unit.id])
                                      for requirement in self.matrix.requirements) for unit in bullets}
        station_ids = [item["id"] for item in self.base.get("stations") or []]
        family_bullets = {item["id"]: _bullets(item, self.cv) for item in self.base.get("stations") or []}
        # Lines a station may show: its family bullets, and further evidence only when it serves the ad strongly.
        eligible = {station: [unit for unit in bullets if unit.station == station and unit.printable
                              and (unit.text in family_bullets[station] or self.strong(unit))]
                    for station in station_ids}
        # Must-have floor: the best line for a must requirement that no fixed line, skill or profile shows.
        required: set[str] = set()
        for requirement in self.matrix.requirements:
            if requirement.priority not in {"must", "title", "task"}:
                continue
            _, fixed = self.best(requirement, kinds={"fixed", "skill", "project", "profile"})
            if fixed is not None and fixed.direct:
                continue
            pool = [unit for units in eligible.values() for unit in units]
            unit, found = self.best(requirement, units=pool)
            if unit is not None and found.direct and (found.literal or requirement.priority == "must"):
                required.add(unit.id)
        worth = {station: unit_score((requirement, max((self.matches[requirement.key][unit.id] for unit in eligible[station]),
                                                        key=lambda item: item.confidence, default=Match(requirement.key, "")))
                                     for requirement in self.matrix.requirements)
                 for station in station_ids}
        family_count = {station: len(family_bullets[station]) for station in station_ids}
        total = sum(family_count.values())
        top = max(worth.values(), default=0.0) or 1.0
        budget: dict[str, int] = {}
        for station in station_ids:
            ratio = worth[station] / top
            band = next((size for _, floor, size in BAND_BULLETS if ratio >= floor), 1) if worth[station] > 0 else 0
            budget[station] = min(len(eligible[station]), max(family_count[station], band))
        protected = {unit.station for unit in bullets if unit.id in required}
        limit = total + EXTRA_BULLETS
        for rounds in ((lambda station: station not in protected), (lambda station: True)):
            for station in sorted(station_ids, key=lambda value: (worth[value], -station_ids.index(value))):
                while sum(budget.values()) > limit and budget[station] > (1 if family_count[station] else 0) \
                        and rounds(station):
                    budget[station] -= 1
        for item in self.base.get("stations") or []:
            station = item["id"]
            family = family_bullets[station]
            units = eligible[station]
            if worth[station] == 0:
                chosen = [unit for unit in units if unit.text in family]
            else:
                ordered = sorted(units, key=lambda unit: (unit.id not in required, -scores[unit.id],
                                                          unit.text not in family, units.index(unit)))
                chosen = _without_repeats(ordered, family)[:budget[station]]
            ranked = [unit for unit in sorted(chosen, key=lambda unit: (-scores[unit.id], unit.text not in family,
                                                                        units.index(unit)))]
            style = _style(family)
            shown = {unit.id: (unit.text if unit.text in family else _punctuate(unit.text, style)) for unit in ranked}
            ranked_texts = [shown[unit.id] for unit in ranked]
            added = [shown[unit.id] for unit in ranked if unit.text not in family]
            dropped = [text for text in family if text not in {unit.text for unit in chosen}]
            plan["stations"][station] = {"base": family, "ranked": ranked_texts, "added": added, "dropped": dropped}
            entry = self.known[station]
            where = f"{entry['title']}, {entry['employer']}"
            for index, text in enumerate(added):
                unit = next(value for value in ranked if shown[value.id] == text)
                reason, terms = _reason(self.served(unit), f"add to {where} (from {unit.entry or unit.source})")
                changes.append(Change(f"bullet-add:{station}:{index}", "bullet-add", reason, terms, station, None, text))
            for text in dropped:
                unit = next((value for value in bullets if value.station == station and value.text == text), None)
                why = "serves no ad term" if unit is None or scores.get(unit.id, 0) == 0 else "serves the ad less"
                changes.append(Change(f"bullet-drop:{station}:{family.index(text)}", "bullet-drop",
                                      f"drop from {where}: {why}; makes room so the CV keeps its length", [], station, text, None))
            for unit in ranked:
                variant, phrases = self.wording(unit)
                if variant is None:
                    continue
                after = _punctuate(variant.text, style)
                gained = [(requirement, self.matches[requirement.key][variant.id]) for requirement in self.matrix.requirements
                          if requirement.key in self.literal(variant) - self.literal(unit)]
                reason, terms = _reason(gained, f"in {where}, the wording of {variant.entry or variant.source}")
                if phrases:
                    reason = (reason if gained else f"in {where}, the wording of {variant.entry or variant.source}: serves") \
                        + (", " if gained else " ") + "the ad's wording " + ", ".join(f"'{phrase}'" for phrase in phrases[:3])
                    terms += phrases[:3]
                changes.append(Change(f"bullet-wording:{station}:{ranked.index(unit)}", "bullet-wording", reason, terms,
                                      station, shown[unit.id], after))
            kept_order = [text for text in family if text not in dropped] + added
            if ranked_texts != kept_order and len(ranked_texts) > 1:
                moved = next(unit for unit, text, before in zip(ranked, ranked_texts, kept_order) if text != before)
                if not self.strong(moved):
                    # A new order needs a real reason: keep the family order, added lines at the end.
                    plan["stations"][station]["ranked"] = kept_order
                    continue
                reason, terms = _reason(self.served(moved), f"reorder {where}, moved up")
                changes.append(Change(f"bullet-order:{station}", "bullet-order", reason, terms, station, kept_order,
                                      ranked_texts))
        plan["skills"], skill_changes = self._skills()
        changes += skill_changes
        profile_change = self._profile()
        if profile_change is not None:
            changes.insert(0, profile_change)
        return plan, changes

    def _skills(self) -> tuple[dict[str, Any], list[Change]]:
        lines = list(self.base.get("competencies") or [])
        changes: list[Change] = []
        items = {str(index): split_items(line.get("details", "")) for index, line in enumerate(lines)}

        def skill_unit(text: str) -> Unit | None:
            return next((value for value in self.units if value.kind == "skill" and value.text == text), None)

        def item_score(text: str) -> float:
            unit = skill_unit(text)
            if unit is None:
                return 0.0
            return unit_score((requirement, self.matches[requirement.key][unit.id]) for requirement in self.matrix.requirements)

        ordered_items = {key: sorted(values, key=lambda text: (-item_score(text), values.index(text)))
                         for key, values in items.items()}
        line_scores = [sum(item_score(text) for text in items[str(index)]) for index in range(len(lines))]
        order = sorted(range(len(lines)), key=lambda index: (-line_scores[index], index))
        plan = {"order": order, "items": ordered_items}
        if order != list(range(len(lines))) or any(ordered_items[key] != items[key] for key in items):
            moved = [text for index in order for text in ordered_items[str(index)]]
            before_items = [text for index in range(len(lines)) for text in items[str(index)]]
            first = next((text for text, old in zip(moved, before_items) if text != old), moved[0] if moved else "")
            unit = skill_unit(first)
            served = self.served(unit, 60) if unit is not None else []
            if served:
                reason, terms = _reason(served, f"reorder Fachkompetenzen, moved up '{first}'")
                before = [f"{line['name']}: {line['details']}" for line in lines]
                after = [f"{lines[index]['name']}: {', '.join(ordered_items[str(index)])}" for index in order]
                changes.append(Change("skills-order", "skills-order", reason, terms, "", before, after))
            else:
                plan = {"order": list(range(len(lines))), "items": items}
        # Ad terms that only a skill backs and that the CV does not show yet: add the skill, as the evidence writes it.
        present = fold(" ".join(f"{line.get('name', '')} {line.get('details', '')}" for line in lines))
        for requirement in self.matrix.requirements:
            # Body text counts only when the ad has no headings at all; otherwise it is company text.
            if (requirement.priority == "body" and self.matrix.structure == "sections") or self._covered(requirement):
                continue
            unit, found = self.best(requirement, kinds={"skill"})
            backed = found is not None and (found.literal or found.contained)
            if unit is None or not backed or unit.source == "family" or fold(unit.text) in present:
                if unit is None or not backed:
                    self._basic(requirement, changes)
                continue
            target = self._line_for(unit, lines)
            changes.append(Change(f"skill-add:{fold(unit.text)}", "skill-add",
                                  f"add '{unit.text}' to {target or 'Fachkompetenzen'} (from {unit.entry or unit.source}): "
                                  f"serves '{requirement.term}' ({requirement.priority}, {found.category} {found.confidence} %)",
                                  [requirement.term], target, None, unit.text))
            present += " " + fold(unit.text)
        return plan, changes

    def _basic(self, requirement: Requirement, changes: list[Change]) -> None:
        """A T2 tool the ad asks for goes on the Grundkenntnisse line when the family CV does not name it there."""
        if requirement.kind != "tool":
            return
        unit, found = self.best(requirement, kinds={"basic"}, printable=None)
        basic = {fold(item) for item in self.base.get("basic_knowledge") or []}
        if unit is None or not found.literal or fold(unit.text) in basic \
                or any(change.after == unit.text for change in changes if change.kind == "basic-add"):
            return
        changes.append(Change(f"basic-add:{fold(unit.text)}", "basic-add",
                              f"add '{unit.text}' to Grundkenntnisse: serves {_label(requirement)}; basic knowledge only (T2)",
                              [requirement.term], "", None, unit.text))

    def _covered(self, requirement: Requirement) -> bool:
        """The requirement already has literal evidence in a line the CV keeps (fixed lines, family items, bullets)."""
        kept = set()
        for item in self.base.get("stations") or []:
            kept.update(_bullets(item, self.cv))
        for unit in self.units:
            if unit.kind in {"fixed", "project"} or (unit.kind == "skill" and unit.source == "family") \
                    or (unit.kind == "profile" and unit.id == "profile:family") or (unit.kind == "bullet" and unit.text in kept):
                if self.matches[requirement.key][unit.id].literal:
                    return True
        return False

    def _line_for(self, unit: Unit, lines: Sequence[Mapping[str, Any]]) -> str:
        if not lines:
            return ""
        def affinity(line: Mapping[str, Any]) -> tuple[int, int]:
            other = self.analyser.unit(Unit("line", "skill", f"{line.get('name', '')} {line.get('details', '')}"))
            kinds = {kind for tool in unit.tools for kind in _KINDS_OF.get(tool, ())}
            other_kinds = {kind for tool in other.tools for kind in _KINDS_OF.get(tool, ())}
            return (len(kinds & other_kinds) + len(unit.groups & other.groups), len(other.tools) if unit.tools else 0)
        best = max(lines, key=lambda line: (affinity(line), -list(lines).index(line)))
        return str(best.get("name", ""))

    def _profile(self) -> Change | None:
        candidates = [unit for unit in self.units if unit.kind == "profile" and unit.printable]
        family = next((unit for unit in candidates if unit.id == "profile:family"), None)
        if family is None or len(candidates) < 2:
            return None

        def value(unit: Unit) -> tuple[float, int]:
            # Activities alone ("Pflege" in a nursing ad and in "Pflege von Stammdaten") never choose a profile.
            score = unit_score((requirement, self.matches[requirement.key][unit.id]) for requirement in self.matrix.requirements
                               if self.matches[requirement.key][unit.id].direct and requirement.key not in ACTIONS)
            musts = sum(1 for requirement in self.matrix.requirements if requirement.is_must
                        and requirement.key not in ACTIONS and self.matches[requirement.key][unit.id].direct)
            return score, musts

        base_score, base_musts = value(family)
        best = max(candidates, key=lambda unit: (value(unit), unit.id == "profile:family"))
        score, musts = value(best)
        # Another family's profile only when it serves clearly more: half again the score and one more must-have.
        if best is family or score < 1.5 * base_score + 0.5 or musts <= base_musts:
            return None
        served = [(requirement, self.matches[requirement.key][best.id]) for requirement in self.matrix.requirements
                  if self.matches[requirement.key][best.id].direct]
        reason, terms = _reason(served, f"profile of family {best.source}")
        return Change("profile", "profile", reason, terms, "", family.text, best.text)

    # -- report ---------------------------------------------------------------------------------------

    def report(self, selection: Mapping[str, Any]) -> list[dict[str, Any]]:
        """Per requirement: the verdict for this CV and the best evidence with its confidence."""
        from .cvbuild import body_text, cv_content
        text_units = [self.analyser.unit(Unit(f"line:{index}", "line", line))
                      for index, line in enumerate(body_text(cv_content(self.cv, selection, self.profile_data)).split("\n"))]
        rows = []
        for requirement in self.matrix.requirements:
            in_cv = [match(requirement, unit, self.analyser) for unit in text_units]
            shown = max(in_cv, key=lambda item: (item.literal, item.confidence), default=None)
            own = [unit for unit in self.units if unit.kind != "profile" or unit.id == "profile:family"]
            unit, found = self.best(requirement, printable=True, units=own)
            pending, pending_match = self.best(requirement, printable=False,
                                               units=[unit for unit in self.units if unit.entry and unit.why_not.startswith("ledger")])
            basic, basic_match = self.best(requirement, kinds={"basic"}, printable=None)
            if basic is not None and basic_match.literal:
                verdict = "basic"         # basic knowledge (T2): the Grundkenntnisse line only
            elif shown is not None and shown.literal:
                verdict = "present"
            elif shown is not None and shown.direct:
                verdict = "covered"
            elif found is not None and found.literal:
                verdict = "add"
            elif pending is not None and pending_match.direct:
                verdict = "confirm"
            elif shown is not None and shown.confidence >= 45:
                verdict = "related"
            else:
                verdict = "gap"
            rows.append({
                "term": requirement.term, "key": requirement.key, "priority": requirement.priority,
                "weight": requirement.weight, "kind": requirement.kind, "verdict": verdict,
                "confidence": shown.confidence if shown is not None else 0,
                "band": shown.band if shown is not None else "gap",
                "evidence": unit.text if unit is not None and found.confidence >= 45 else "",
                "pending": pending.why_not if verdict == "confirm" and pending is not None else "",
            })
        return rows


def coverage(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Of the ad terms the evidence backs, how many the CV shows: literally (present) or by its compound parts
    (covered). Terms the evidence does not back (gap, related, basic, confirm) are not counted."""
    backed = [row for row in rows if row["verdict"] in {"present", "covered", "add"} and row["priority"] != "body"]
    shown = [row for row in backed if row["verdict"] in {"present", "covered"}]
    must = [row for row in backed if row["priority"] in {"must", "title"}]
    must_shown = [row for row in must if row["verdict"] in {"present", "covered"}]
    return {"backed": len(backed), "shown": len(shown), "percent": round(100 * len(shown) / len(backed), 1) if backed else None,
            "must_backed": len(must), "must_shown": len(must_shown),
            "missing": [row["term"] for row in backed if row not in shown],
            "confirm": [row["term"] for row in rows if row["verdict"] == "confirm"],
            "basic": [row["term"] for row in rows if row["verdict"] == "basic"],
            "gaps": [row["term"] for row in rows if row["verdict"] == "gap" and row["priority"] in {"must", "title"}]}


def tailor(
    cv_data: Mapping[str, Any], selection: Mapping[str, Any], profile: Mapping[str, Any], matrix: Matrix, *,
    ledger: Mapping[str, Any] | None = None, tier2: Iterable[str] = (), other_profiles: Mapping[str, str] | None = None,
    ad: str = "", title: str = "", employer: str = "",
) -> Tailoring:
    """The tailored selection for one job, its changes with reasons, and the coverage before and after.

    The evidence checker must be configured (``evidence.configure`` or ``configure_data``); every candidate line is
    checked on its own, the finished CV again. A change whose line the checker blocks is not made; if the finished
    CV still has a finding, the tailoring falls back to the family's selection.
    """
    from . import evidence
    from .cvbuild import body_text, check_cv, cv_content, validate_selection
    from .suites import extra_lines
    facts = evidence.facts(ad=ad, title=title, employer=employer, extra=extra_lines())

    def check(text: str) -> list:
        return evidence.check(text, facts, kind="cv")

    base = validate_selection(selection, cv_data)
    worker = Tailor(cv_data, base, matrix, ledger=ledger, tier2=tier2, other_profiles=other_profiles, check=check,
                    profile=profile)
    plan, changes = worker.build()
    tailored = validate_selection(apply(base, plan, changes), cv_data)
    family_content, content = cv_content(cv_data, base, profile), cv_content(cv_data, tailored, profile)
    pages = {"family": page_count(family_content), "family_lines": estimate_lines(family_content)}
    # Page limit: drop the weakest additions until the tailored CV has no more pages than the family CV.
    while page_count(content) > pages["family"]:
        additions = [change for change in changes if change.active and change.kind in {"bullet-add", "skill-add"}]
        if not additions:
            break
        additions[-1].active = False
        additions[-1].reason += " (undone: the CV would get longer than the family CV)"
        tailored = validate_selection(apply(base, plan, changes), cv_data)
        content = cv_content(cv_data, tailored, profile)
    findings = check_cv(content, ad=ad, title=title, employer=employer)
    notes: list[str] = []
    if findings:
        notes = [getattr(item, "message", str(item)) for item in findings]
        for change in changes:
            change.active = False
            change.reason += " (undone: the evidence checker found a problem in the tailored CV)"
        tailored = validate_selection(apply(base, plan, changes), cv_data)
        content = cv_content(cv_data, tailored, profile)
    pages.update({"tailored": page_count(content), "tailored_lines": estimate_lines(content)})
    rows_before = worker.report(base)
    rows_after = worker.report(tailored)
    result = Tailoring(
        family=str(base.get("family") or ""), base=base, selection=tailored, plan=plan, changes=changes,
        requirements=rows_after, pages=pages, findings=notes, matrix=matrix.as_dict(),
        coverage={"before": coverage(rows_before), "after": coverage(rows_after)},
    )
    result.coverage["unchanged"] = body_text(family_content) == body_text(content)
    return result


RECORD_NAME = "cv_tailoring.json"
RECORD_VERSION = 1


def cv_version(family: str, content: Mapping[str, Any]) -> str:
    """The CV version a package uses: the family code when the CV is the family CV, else the family code and a short
    hash of the CV text ("B01-3fa9c2"), so the tracker and the archive name the exact CV that was sent."""
    import hashlib
    from .cvbuild import body_text
    return f"{family}-{hashlib.sha256(body_text(content).encode('utf-8')).hexdigest()[:6]}"


def record(result: Tailoring, content: Mapping[str, Any], family_content: Mapping[str, Any]) -> dict[str, Any]:
    """What the package keeps (cv_tailoring.json): the family selection, the plan, every change with its reason and
    state, the verdict per ad term, the coverage and the page count. The app shows it and applies undo and approve
    to it; nothing in it is new text, every line is one of the person's own."""
    from datetime import datetime, timezone
    from .cvbuild import body_text
    unchanged = body_text(content) == body_text(family_content)
    data = result.as_dict()
    data.pop("selection", None)
    data.pop("matrix", None)
    return {
        "version": RECORD_VERSION, "family": result.family,
        "cv_version": result.family if unchanged else cv_version(result.family, content),
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "approved": "", "rephrased": "",
        **data, "matrix": {key: result.matrix.get(key) for key in ("title", "employer", "language", "structure", "languages",
                                                                  "degree", "years")},
    }


def changes_of(data: Mapping[str, Any]) -> list[Change]:
    return [Change(**{key: value for key, value in item.items() if key in Change.__dataclass_fields__})
            for item in data.get("changes") or []]


def rescore(
    cv_data: Mapping[str, Any], record: Mapping[str, Any], selection: Mapping[str, Any], profile: Mapping[str, Any], *,
    ad: str, title: str = "", employer: str = "", ledger: Mapping[str, Any] | None = None, tier2: Iterable[str] = (),
) -> dict[str, Any]:
    """The coverage of the CV as it is now (after the person undid or restored changes)."""
    from .requirements import build
    matrix = build(ad, title, employer, tools=[*tier2, *(str(skill) for skill in cv_data.get("skills") or [])])
    worker = Tailor(cv_data, record["base"], matrix, ledger=ledger, tier2=tier2, profile=profile)
    worker.evidence()
    worker.match_all()
    return coverage(worker.report(selection))


def summary_lines(result: Tailoring) -> list[str]:
    """Plain English for the report and the app: coverage, changes and what the person could confirm."""
    before, after = result.coverage["before"], result.coverage["after"]
    lines = [f"Ad terms backed by evidence shown in the CV: {before['percent']} % -> {after['percent']} % "
             f"({after['shown']} of {after['backed']}); pages {result.pages['family']} -> {result.pages['tailored']}"]
    lines += [f"- {change.reason}" for change in result.changes if change.active]
    if after["confirm"]:
        lines.append("Would serve the ad once confirmed in the ledger: " + ", ".join(after["confirm"]))
    if after["basic"]:
        lines.append("Basic knowledge only (Grundkenntnisse line): " + ", ".join(after["basic"]))
    if after["gaps"]:
        lines.append("Must-haves without evidence (never added): " + ", ".join(after["gaps"]))
    return lines
