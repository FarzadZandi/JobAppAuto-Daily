"""Chance: how likely the person is invited for one ad, 0 to 100 (Winnability chat, 2026-12-10; setting ``queue_order``).

Local, no model, no network and no tokens. Built from what the app already reads:
- ``keywords.extract``: the ad's must-haves, languages, degree and years;
- ``atsmatch.facts_of`` and ``atsmatch.match``: which must-haves the person's confirmed facts back ("basic" for
  Grundkenntnisse);
- the CV data (stations, degrees, languages), the profile (languages, relocation, driving licence, work
  authorisation, nationality), the seniority (config.yaml, else the setup intake, else the CV data) and scoring.py's
  relevance score.

Five parts, each from 0 to 1 (fuzzy means partial credit, never yes or no), weighted with the task's start values
(HQ, 2026-12-10; the person's own in config.yaml ``chance_weights``):
- must-haves (0.35): share of the ad's must-haves the facts back; "basic" counts half; alternatives ("Python oder
  R") are one must-have; soft skills, fields of study, languages, the place, knock-out words and one-word terms that
  are no tool, method, standard, certificate, field or ESCO skill ("Detail", "Structure") are left out; none = 0.6.
  Fewer than three must-haves: low confidence, the band is at most Good;
- experience (0.20): years asked against the person's years in the same field (Filter quality, 2026-12-11): when the
  ad names the field of its years ("3 Jahre Erfahrung im Vertrieb"), every station in that field counts in full (its
  title names the field or another name of it, FIELD_GROUPS: "Vertrieb" is also "Sales", "Verkauf", "Inside Sales";
  a title that names no field, "Aushilfe", is read from its employer and description), a station next to the field
  (it backs the ad's keyword of that field) half;
  without a field ("3 Jahre Berufserfahrung") every station counts; student jobs half, never more than all working
  years, never scaled by the share of must-haves a station backs. A title above the person's seniority (Senior;
  Lead, Head, Principal, Director, Leiter) lowers it and makes the job a Stretch at most (54), Junior, Graduate,
  Trainee, Werkstudent and Praktikum do not;
- language (0.20): each language the ad requires, its level against the person's (CEFR); the lowest counts; a
  nice-to-have language never lowers it; "Fluent German", "German speaking", "fließend Deutsch" in the title or a
  line count as C1 required; an ad without a level for its own language asks for that language at B2;
- degree (0.10): level and field asked against the person's degrees;
- closeness (0.15): scoring.py's relevance score (review threshold = 0.4, priority threshold = 0.8).
Score = 100 x weighted mean, then limited by the weakest of must-haves, experience and language
(at most 100 x (w + (1 - w) x weakest), w tuned), then the caps: a required language one level below 54 (Stretch at
most), two or more levels below 30 (Long shot); 5 or more years short or a title two levels above the person 30;
a knock-out the ad states and the profile clearly misses (work permit or citizenship, driving licence, security
clearance, on-site work far away where the person does not relocate) 15. Unknown is never a knock-out. A job of
another profession or the other side of the person's field that Prepare keeps (jobfilter.fitgate, REVIEW) is a
Stretch at most (54), with that reason. Fewer than three must-haves read (low confidence, "Few requirements could be
read from this ad"): at most 40 to 69 by the title and field closeness (the relevance score, a target title), so
such jobs are ordered by how close they are instead of one flat 69 (without a relevance score: 69).

Shown to the person only, never in anything an employer sees, and it never claims anything about the person: it
is an estimate for the order of the queue.
"""
from __future__ import annotations

import copy
import re
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any, Iterable, Mapping, Sequence

from .keywords import LANGUAGE_NAMES, Extraction, fold, heading, raw_lines

VERSION = "2026-12-13b"   # equivalents (HQ 2026-12-13) and the ad reader without noise (13 Dec late)
PARTS = ("must", "experience", "language", "degree", "closeness")
# The start values of the task (Farzad and HQ, 2026-12-09). HQ's review (2026-12-10) set the weights back to them and
# decided the language caps; the remaining values below were tuned on the tuning set of tools/bench/chance.py only.
# Every value can be set in config.yaml (``chance_weights``).
START: dict[str, Any] = {
    "weights": {"must": 0.35, "experience": 0.20, "language": 0.20, "degree": 0.10, "closeness": 0.15},
    "must_basic": 0.5, "years_shortfall": [1.0, 0.6, 0.35, 0.15], "caps": {"language": 35, "knockout": 15},
}
DEFAULTS: dict[str, Any] = {
    "weights": {"must": 0.35, "experience": 0.20, "language": 0.20, "degree": 0.10, "closeness": 0.15},
    "must_none": 0.6,            # no must-have found in the ad
    "must_basic": 0.5,           # a must-have backed by basic knowledge only
    "min_musts": 3,              # fewer must-haves read from the ad: low confidence, the band is at most Good
    "years_shortfall": [1.0, 0.6, 0.35, 0.15],   # 0, 1, 2, 3 or more years short (linear in between)
    "title_gap": [1.0, 0.6, 0.35, 0.15],         # title 0, 1, 2, 3 levels above the person's seniority
    "half_weight": 0.5,          # internships, working-student and student-assistant months
    # No longer used (Filter quality, 2026-12-11: years in the same field count in full, never scaled by the share
    # of the must-haves a station backs); kept so that a config.yaml that sets it still loads.
    "relevant": {"min_share": 0.2, "full_share": 0.75},
    "language_steps": [1.0, 0.5, 0.15, 0.05],    # meets, one level below, two, three or more
    "implicit_level": "B2",      # the ad's own language, and a required language named without a level
    "phrase_level": "C1",        # "Fluent German", "German speaking", "fließend Deutsch" in the title or a line
    "no_languages": 0.6,         # the person has no language level recorded
    "degree": {"other_field": 0.6, "one_below": 0.4, "two_below": 0.15, "not_enrolled": 0.15,
               "nice_share": 0.5},   # a degree the ad only welcomes counts with half its gap
    "closeness": {"review": 0.4, "priority": 0.8, "none": 0.5},
    "weakest": 0.45,             # score <= 100 x (weakest + (1 - weakest) x the weakest of must, experience, language)
    "long_shot": {"years": 5, "title_gap": 2},   # this many years short, or a title this many levels above: Long shot
    # low_confidence 50 (HQ Monday test, item 5): a job whose must-haves could not be read stays below confident ones.
    "caps": {"language": 30, "language_one_below": 54, "long_shot": 30, "knockout": 15, "low_confidence": 50,
             "gate": 54, "title_one_above": 54},
    # Filter quality (2026-12-11): a low-confidence job's cap runs from this (far from the person's targets) to
    # caps.low_confidence (a target title or a close relevance score). 40 orders the inside-sales tuning set best
    # (fit before borderline 93.2 % of pairs; 55: 90.2 %; the flat 69 of before: 75.7 %).
    "low_confidence_floor": 40,
    "onsite_km": 60,
    "bands": {"Strong": 70, "Good": 55, "Stretch": 35},
}
BANDS = ("Strong", "Good", "Stretch", "Long shot")

# ------------------------------------------------------------------------------------------------- settings


def settings(overrides: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The defaults with the person's own values (config.yaml ``chance_weights``) on top; a wrong value is an error."""
    merged = copy.deepcopy(DEFAULTS)
    for name, value in (overrides or {}).items():
        if name not in DEFAULTS:
            raise ValueError(f"chance_weights: unknown key {name!r} (known: {', '.join(DEFAULTS)})")
        if isinstance(DEFAULTS[name], dict):
            if not isinstance(value, Mapping):
                raise ValueError(f"chance_weights.{name} must be a mapping")
            unknown = set(value) - set(DEFAULTS[name])
            if unknown:
                raise ValueError(f"chance_weights.{name}: unknown key(s) {', '.join(sorted(unknown))}")
            merged[name].update(value)
        else:
            merged[name] = value
    weights = merged["weights"]
    if any(not isinstance(weights[name], (int, float)) or weights[name] < 0 for name in PARTS) or not sum(weights.values()):
        raise ValueError("chance_weights.weights must be numbers of 0 or more, not all 0")
    for name in ("years_shortfall", "title_gap", "language_steps"):
        steps = merged[name]
        if not isinstance(steps, list) or len(steps) != 4 or any(not 0 <= float(step) <= 1 for step in steps):
            raise ValueError(f"chance_weights.{name} must be four numbers from 0 to 1")
    for name in ("implicit_level", "phrase_level"):
        if _rank(merged[name]) == 0:
            raise ValueError(f"chance_weights.{name} must be a CEFR level (A1 to C2)")
    if not 0 <= float(merged["weakest"]) <= 1:
        raise ValueError("chance_weights.weakest must be from 0 to 1")
    return merged


# ------------------------------------------------------------------------------------------------- the person

RANK = {"A1": 1, "A2": 2, "B1": 3, "B2": 4, "C1": 5, "C2": 6, "MUTTERSPRACHE": 7}
LEVEL_NAMES = {1: "A1", 2: "A2", 3: "B1", 4: "B2", 5: "C1", 6: "C2", 7: "native"}
ENGLISH_NAMES = {"de": "German", "en": "English", "fr": "French", "es": "Spanish", "it": "Italian", "pl": "Polish",
                 "ru": "Russian", "ar": "Arabic", "zh": "Chinese", "tr": "Turkish", "nl": "Dutch", "pt": "Portuguese"}
SENIORITY = ("entry", "professional", "senior", "lead")
DEGREE_RANK = {"vocational": 1, "bachelor": 2, "master": 3, "doctorate": 4}
DEGREE_NAMES = {1: "vocational training", 2: "Bachelor", 3: "Master", 4: "doctorate"}
_CODES = {fold(name): code for name, (code, _) in LANGUAGE_NAMES.items()}


def _rank(level: object) -> int:
    """CEFR rank of a level as people write it ("C1", "Muttersprache", "native", "fließend", "A2 oder weniger")."""
    text = fold(str(level or "")).strip()
    if not text:
        return 0
    found = re.search(r"\b([abc][12])\b", text)
    if found:
        return RANK[found.group(1).upper()]
    if re.search(r"mutter|native|erstsprach|first language", text):
        return 7
    if re.search(r"verhandlungssicher|fliessend|fluent|sehr gut|very good|business", text):
        return 5
    if re.search(r"\bgut|\bgood", text):
        return 4
    if re.search(r"grundkenntnis|basic", text):
        return 2
    return 0


@dataclass
class Person:
    languages: dict[str, int]                     # language code -> CEFR rank (native = 7)
    level: int                                    # 0 entry, 1 professional, 2 senior, 3 lead
    degrees: list[tuple[int, str]]                # completed degrees: (rank, field)
    enrolled: bool
    stations: list[dict[str, Any]]
    nationality: str = ""
    needs_visa: bool | None = None                # None = unknown
    driving_licence: bool | None = None
    security_clearance: bool | None = None
    relocates: bool | None = None
    home: tuple[float, float] | None = None
    level_source: str = ""                        # "config.yaml", "setup" or "CV data"
    level_years: float | None = None              # working years outside studies, when the CV data decided


def _seniority(value: object) -> int | None:
    text = fold(" ".join(value) if isinstance(value, (list, tuple)) else str(value or ""))
    if not text.strip():
        return None
    if re.search(r"lead|leitung|fuehrung|head", text):
        return 3
    if re.search(r"senior|mehr als 5|more than 5", text):
        return 2
    if re.search(r"professional|2 bis 5|2 to 5", text):
        return 1
    if re.search(r"einstieg|entry|junior|keine|bis 2|graduate|student", text):
        return 0
    return None


def _yes_no(text: object) -> bool | None:
    """True for a clear yes, False for a clear no, None when the text says neither."""
    folded = fold(str(text or "")).strip()
    if not folded:
        return None
    if re.match(r"(?:nein|no|none|kein\w*|ohne|nicht)\b", folded):
        return False
    if re.match(r"(?:ja|yes|klasse|class|[a-z]{1,2}\d?\b|vorhanden)", folded):
        return True
    return None


def _needs_visa(text: object) -> bool | None:
    folded = fold(str(text or ""))
    if not folded.strip():
        return None
    if re.search(r"keine? (?:arbeitserlaubnis|visum|visa)\w* (?:noetig|erforderlich|needed|required)|not need|"
                 r"no (?:work permit|visa) (?:needed|required)|unbefristet|niederlassungserlaubnis|eu-buerger|"
                 r"staatsangehoerigkeit|citizen", folded):
        return False
    if re.search(r"(?:benoetige|brauche|need|require|beantrag|apply for|sponsor)", folded) and re.search(
            r"visum|visa|blaue karte|blue card|aufenthaltstitel|work permit|arbeitserlaubnis|sponsor", folded):
        return True
    return None


def person_of(cv_data: Mapping[str, Any] | None, profile: Mapping[str, Any] | None, *, applicant_status: str = "",
              seniority: object = "", seniority_source: str = "setup", home: Sequence[float] | None = None,
              relocation: object = None, today: date | None = None) -> Person:
    """The person as the score sees them, from the files the app reads (nothing is asked, nothing is written).
    ``seniority``: config.yaml's or the setup's answer (``seniority_source`` names which); empty = from the CV data."""
    cv_data, profile = cv_data or {}, profile or {}
    today = today or date.today()
    languages: dict[str, int] = {}
    for entry in cv_data.get("languages") or []:
        if isinstance(entry, Mapping):
            code = _CODES.get(fold(entry.get("language") or entry.get("name") or "").strip())
            if code:
                languages[code] = max(languages.get(code, 0), _rank(entry.get("level")))
    for key, code in (("german_level", "de"), ("english_level", "en")):
        if _rank(profile.get(key)):
            languages[code] = max(languages.get(code, 0), _rank(profile.get(key)))
    degrees: list[tuple[int, str]] = []
    enrolled = applicant_status in {"enrolled", "graduating"}
    studying: set[tuple[int, int]] = set()
    for entry in cv_data.get("education") or []:
        if not isinstance(entry, Mapping):
            continue
        studying |= _period(entry, today)
        rank = _degree_rank(str(entry.get("degree") or ""))
        end = _month(entry.get("end"))
        current = bool(entry.get("current")) or (end is not None and end > (today.year, today.month))
        if current:
            enrolled = enrolled or rank >= 2
            continue
        if rank:
            degrees.append((rank, str(entry.get("field") or entry.get("degree") or "")))
    stations = [dict(station) for station in cv_data.get("work") or [] if isinstance(station, Mapping)]
    # Winnability 2 (HQ, 2026-12-10): config.yaml's seniority wins, the setup's is next, else the CV data decides.
    # The status (enrolled, graduating, exams_done) never lowers the level: a person finishing a second degree after
    # years of work keeps those years.
    level, source, counted = _seniority(seniority), seniority_source, None
    if level is None:
        # Working years outside studies: stations that are no student job, months outside every study period.
        worked = set().union(*(_period(station, today) for station in stations
                               if not HALF_TITLE.search(str(station.get("title") or ""))), set())
        counted = len(worked - studying) / 12
        level, source = (0 if counted < 2 else 1 if counted <= 5 else 2), "CV data"
    relocates = _yes_no(profile.get("relocation")) if relocation is None else (
        relocation if isinstance(relocation, bool) else _yes_no(relocation))
    return Person(
        languages=languages, level=level, degrees=degrees, enrolled=enrolled, stations=stations,
        nationality=str(profile.get("nationality") or ""),
        needs_visa=_needs_visa(profile.get("work_authorisation_text")),
        driving_licence=_yes_no(profile.get("driving_licence")),
        security_clearance=_yes_no(profile.get("security_clearance")),
        relocates=relocates,
        home=(float(home[0]), float(home[1])) if home and len(home) == 2 else None,
        level_source=source,
        level_years=counted,
    )


def _degree_rank(text: str) -> int:
    folded = fold(text)
    if re.search(r"promotion|ph\.?\s?d|doktor|dr\.", folded):
        return 4
    if re.search(r"master|m\.?\s?sc|m\.?\s?a\.|m\.?\s?eng|mba|diplom|magister|staatsexamen", folded):
        return 3
    if re.search(r"bachelor|b\.?\s?sc|b\.?\s?a\.|b\.?\s?eng|llb", folded):
        return 2
    if re.search(r"ausbildung|gesell|fachkraft|kaufmann|kauffrau|meister|techniker|apprentice", folded):
        return 1
    return 0


def _month(value: object) -> tuple[int, int] | None:
    from .cvdata import parse_month_year
    found = parse_month_year(value)
    return (found[0], found[1] or 12) if found else None


HALF_TITLE = re.compile(r"praktik|intern\b|internship|werkstudent|working student|student employee|hilfskraft|"
                        r"studentische|tutor|hiwi", re.IGNORECASE)


def _period(entry: Mapping[str, Any], today: date) -> set[tuple[int, int]]:
    """The months of a station or a study period (an open end runs to today)."""
    start = _month(entry.get("start"))
    if start is None:
        return set()
    start = (start[0], start[1] if str(entry.get("start") or "").count("/") else 1)
    end = (today.year, today.month) if entry.get("current") or not entry.get("end") else _month(entry.get("end"))
    if end is None:
        return set()
    months, (year, month) = set(), start
    while (year, month) <= end:
        months.add((year, month))
        month += 1
        if month > 12:
            month, year = 1, year + 1
    return months


def _months(stations: Iterable[Mapping[str, Any]], weights: Mapping[str, float] | None, today: date, *,
            half_weight: float) -> float:
    """Months of the stations, each month once with its largest weight: the station's weight (all 1 when ``weights``
    is None; a station missing from ``weights`` counts 0), times ``half_weight`` for a student job."""
    counted: dict[tuple[int, int], float] = {}
    for station in stations:
        weight = 1.0 if weights is None else float(weights.get(str(station.get("id") or ""), 0.0))
        if HALF_TITLE.search(str(station.get("title") or "")):
            weight *= half_weight
        if weight <= 0:
            continue
        for month in _period(station, today):
            counted[month] = max(counted.get(month, 0.0), weight)
    return sum(counted.values())


# ------------------------------------------------------------------------------------------------- the result


@dataclass
class Part:
    value: float
    weight: float
    reason: str


@dataclass
class Chance:
    score: int
    band: str
    parts: dict[str, Part]
    caps: list[dict[str, Any]] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    unbacked_must: list[str] = field(default_factory=list)
    confident: bool = True          # at least min_musts must-haves could be read from the ad
    musts: int = 0                  # must-haves the must part judged
    version: str = VERSION

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["parts"] = {name: {"value": round(part.value, 3), "weight": part.weight, "reason": part.reason}
                         for name, part in self.parts.items()}
        return data

    @property
    def label(self) -> str:
        return f"Chance {self.score} · {self.band}" + ("" if self.confident else " (low confidence)")


def band(score: float, bands: Mapping[str, float] | None = None) -> str:
    bands = bands or DEFAULTS["bands"]
    for name in BANDS[:-1]:
        if score >= bands[name]:
            return name
    return BANDS[-1]


def _step(table: Sequence[float], gap: float) -> float:
    """Linear between the four steps (0, 1, 2, 3 or more)."""
    if gap <= 0:
        return float(table[0])
    if gap >= 3:
        return float(table[3])
    low = int(gap)
    return float(table[low]) + (float(table[low + 1]) - float(table[low])) * (gap - low)


def _years_text(value: float) -> str:
    rounded = round(value * 2) / 2
    return f"{rounded:g}"


# ------------------------------------------------------------------------------------------------- the parts


def _must_groups(found, location: str = "") -> dict[str, list]:
    """The ad's must-haves that the must part judges, alternatives together ("Python oder R" is one)."""
    groups: dict[str, list] = {}
    place = fold(location)
    for row in found.rows:
        keyword = row.keyword
        if not keyword.is_must or keyword.kind in {"soft", "field"} or row.status == "hidden" or _not_skill(keyword.term):
            continue
        if (place and fold(keyword.term) in place) or noise(keyword):
            continue   # the place of work ("Bremen") and generic single words ("Detail") are no skill
        groups.setdefault(keyword.group or keyword.concept, []).append(row)
    return groups


def _must(groups: Mapping[str, list], rules: Mapping[str, Any]) -> tuple[Part, list[str]]:
    weight = rules["weights"]["must"]
    if not groups:
        return Part(rules["must_none"], weight, "No must-haves found in the ad"), []
    values, missing, basic = [], [], []
    for rows in groups.values():
        statuses = {row.status for row in rows}
        if "backed" in statuses:
            values.append(1.0)
        elif "basic" in statuses:
            values.append(rules["must_basic"])
            basic.append(" or ".join(row.keyword.term for row in rows))
        else:
            values.append(0.0)
            missing.append(" or ".join(row.keyword.term for row in rows))
    backed = sum(value == 1.0 for value in values)
    reason = f"{backed} of {len(values)} must-haves backed"
    notes = []
    if missing:
        notes.append("missing: " + ", ".join(missing[:3]) + (" ..." if len(missing) > 3 else ""))
    if basic:
        notes.append("basic only: " + ", ".join(basic[:2]) + (" ..." if len(basic) > 2 else ""))
    if notes:
        reason += f" ({'; '.join(notes)})"
    return Part(sum(values) / len(values), weight, reason), missing + basic


# A one-word term of the ad's own (no glossary, tool or ESCO concept) counts as a must-have only when it names a
# method, a field of work, a standard or a certificate; generic words ("Detail", "Structure", "Mitarbeitenden") do not.
METHOD_HEADS = ("management", "analyse", "analys", "planung", "planning", "forschung", "research", "controlling",
                "pflege", "modellierung", "modelling", "modeling", "engineering", "entwicklung", "development",
                "testing", "reporting", "accounting", "buchhaltung", "pruefung", "audit", "optimierung", "steuerung",
                "disposition", "forecast", "prognose", "statisti", "recht", "betrieb", "branche", "wesen",
                "wirtschaft", "technik", "projekt", "vertrieb", "logisti", "beratung", "consulting", "programmier",
                "programming", "pricing", "procurement", "einkauf", "marketing", "finance", "finanz", "fuehrung",
                "leadership", "versicherung", "insurance", "medizin", "elektro", "mechani", "chemie", "chemistry")
_STANDARD = re.compile(r"zertifi|certif|lizenz|licen[cs]|schein\b|norm\b")


def noise(keyword) -> bool:
    """True for a one-word must-have that is no tool, method, standard, certificate, field or ESCO skill."""
    term = str(keyword.term or "").strip()
    if " " in term or keyword.kind in {"tool", "field"} or not str(keyword.concept).startswith("t:") or keyword.esco:
        return False
    if "-" in term or re.search(r"\d|[A-ZÄÖÜ]{2,}", term):
        return False          # "CRM-Systeme", "ISO 9001", "HACCP", "Ü2": specific
    folded = fold(term)
    return not (_STANDARD.search(folded) or any(head in folded for head in METHOD_HEADS))


def _not_skill(term: str) -> bool:
    """Words the other parts or the knock-outs judge (citizenship, licence, clearance, languages): not a must-have."""
    folded = fold(term)
    return any(pattern.search(folded) for pattern in TOPICS.values()) or bool(re.fullmatch(
        r"(?:sprach\w*|language\w*|deutsch\w*|englisch\w*|german|english|reisebereitschaft|"
        r"willingness to travel|travel|on-?site|vor ort|remote|hybrid|home ?office|praesenz\w*)", folded.strip()))


TITLE_LEVEL = (
    (3, re.compile(r"\b(?:lead|head|principal|director|direktor\w*|chief|vp|vice president|"
                   r"\w*(?<!beg)leit(?:er|erin|ung|ende[rn]?))\b", re.IGNORECASE)),
    (2, re.compile(r"\b(?:senior|sr\.?|staff)\b", re.IGNORECASE)),
)


def title_level(title: str) -> int:
    """2 for a senior title, 3 for a lead title, 0 for every other (Junior, Trainee, Werkstudent and plain titles)."""
    for level, pattern in TITLE_LEVEL:
        if pattern.search(title or ""):
            return level
    return 0


# Fields of work as ads and CVs write them (folded): a station whose title is in one of the field's words is in the
# field ("Vertrieb" is also "Sales", "Verkauf", "Inside Sales").
# Folded words (ä = ae): "Verkäufer" is verkaeufer, so the stems of Verkauf and Einkauf come twice.
FIELD_GROUPS: tuple[tuple[str, ...], ...] = (
    ("vertrieb", "sales", "verkauf", "verkaeuf", "akquise", "kundenbetreu", "kundenberat", "key account",
     "account manag", "innendienst", "business develop"),
    ("einzelhandel", "einzelhaendler", "verkauf", "verkaeuf", "kasse", "kassier", "regal", "warenauslage", "filiale",
     "supermarkt", "frischemarkt", "lebensmittelmarkt", "drogeriemarkt", "baumarkt", "discounter"),
    ("pflege", "krankenpfleg", "altenpfleg", "nursing"),
    ("datenanaly", "analyst", "analytics", "analysis", "analyse", "business intelligence", "statistik", "reporting"),
    ("einkauf", "einkaeuf", "beschaffung", "purchas", "procure"),
    ("kundenservice", "kundendienst", "customer service", "hotline"),
    ("kommunikation", "presse", "redaktion", "marketing", "oeffentlichkeitsarbeit"),
    ("buchhaltung", "accounting", "rechnungswesen", "finanzbuchhalt", "controlling", "controller"),
    ("holz", "tischler", "schreiner", "zimmerer", "moebel"),
    ("logistik", "lager", "spedition", "disposition", "versand"),
    ("personalwesen", "recruiting", "human resources", "personalabteilung"),
    # HQ 2026-12-13: a station "Vertrieb & Kundenbetreuung" or "Kundenservice" is experience in Vertriebsinnendienst,
    # Kundenbetreuung and Customer Service, and the other way round.
    ("innendienst", "kundenbetreu", "kundenservice", "kundendienst", "customer service", "kundenberat", "customer support"),
)
# "Berufserfahrung im kaufmännischen Bereich": commercial work of any kind counts. One way only: an ad that asks for
# years in Vertrieb does not take a station in Buchhaltung.
COMMERCIAL = ("kaufmaenn", "commercial")
COMMERCIAL_FIELDS = ("vertrieb", "verkauf", "einkauf", "buchhaltung", "kundenbetreu", "kundenservice", "innendienst",
                     "auftragsabwickl", "sachbearbeit", "disposition", "rechnungswesen", "controlling", "office manag")
_FIELD_STOP = frozenset("""bereich bereichen umfeld vergleichbar vergleichbaren vergleichbarer position positionen funktion
aehnlich aehnlichen rolle idealerweise mindestens jahre jahren erfahrung erfahrungen sowie oder einem einer eines
unternehmen firma team aufgaben umgang davon mehrere mehreren entsprechend entsprechender branche arbeit taetigkeit
leitung fuehrung fuehrungsverantwortung beispiel zumindest moeglichst wunschenswert erste ersten gerne within with
their they this that from have years year experience role similar field area least plus""".split())
# Words too wide to place a station in a field on their own ("data" in "data science" and "Data Analyst").
_FIELD_WIDE = frozenset("""data daten business product produkt development entwicklung engineering engineer management
manager project projekt digital online international technical technisch office leading""".split())
_FIELD_HEADS = ("handwerk", "bereich", "umfeld", "branche", "sektor", "segment", "wesen")
_ACRONYM = re.compile(r"\b(?:BI|ML|KI|AI|IT|HR|QA|UX|UI|CRM|ERP|SAP|SEO|SEA)\b")


def years_field(ad: str) -> list[str]:
    """The words of the field the ad's years are asked in ("3 Jahre Erfahrung im Vertrieb" -> ["vertrieb"],
    "5 Jahre Erfahrung in der BI-Beratung" -> ["bi-beratung", "bi", "beratung"]); empty when the years name no field
    ("3 Jahre Berufserfahrung")."""
    from .keywords import _YEARS
    section = ""
    for raw in raw_lines(ad):
        found = heading(raw) if raw.strip() else None
        if found is not None:
            section = found[0]
            if not found[1]:
                continue
            raw = found[1]
        if section in _SKIP_SECTIONS or not raw.strip():
            continue
        for sentence in re.split(r"(?<=[.!?;])\s+", raw):
            folded = fold(sentence)
            if not re.search(r"erfahrung|experience|praxis", folded):
                continue
            if not (_YEARS.search(sentence) or re.search(r"mehrjaehrig|langjaehrig|several years", folded)):
                continue
            match = re.search(r"(?:erfahrung|experience|praxis)\w*\s+(?:[a-z]+\s+){0,2}?(?:im|in der|in den|in|als|mit|"
                              r"bei|auf dem gebiet|as|with|within)\s+([^,.;:()]+)", folded)
            if not match:
                return []
            acronyms = {item.casefold() for item in _ACRONYM.findall(sentence)}
            words = []
            for word in re.findall(r"[a-z0-9][a-z0-9-]*", match.group(1)):
                parts = [word, *word.split("-")] if "-" in word else [word]
                for part in parts:
                    if part in acronyms or (len(part) >= 4 and part not in _FIELD_STOP):
                        for head in _FIELD_HEADS:
                            if part.endswith(head) and len(part) > len(head) + 3:
                                part = part[:-len(head)]
                        if part not in words:
                            words.append(part)
            return words
    return []


def _field_words(words: Iterable[str]) -> set[str]:
    """The words a station title of these fields may be written in: each word and its groups (FIELD_GROUPS)."""
    found: set[str] = set()
    for word in words:
        if word in _FIELD_WIDE:
            continue
        found.add(word)
        if any(member in word for member in COMMERCIAL):
            found |= set(COMMERCIAL_FIELDS)
        for group in FIELD_GROUPS:
            if any(member in word or (len(word) >= 5 and word in member) for member in group):
                found |= set(group)
    return found


def _names(text: str, word: str) -> bool:
    """The folded text names the word: a short one (an acronym) as a word of its own, a longer one anywhere."""
    if len(word) <= 3:
        return re.search(rf"(?<![a-z0-9]){re.escape(word)}(?![a-z0-9])", text) is not None
    return word in text


def _stem(word: str) -> str:
    return re.sub(r"(?:ing|ung|s)$", "", word)


def _field_stations(stations: Sequence[Mapping[str, Any]], words: Sequence[str]) -> dict[str, float]:
    """Stations in the field of the ad's years (weight 1 each, by id): the title names the field, another name of
    it (FIELD_GROUPS) or two of its words in a row ("Data Engineer"). A title that names no field at all ("Aushilfe",
    "Geschäftsführerin") is read from the employer and the description. The description of a title in another field
    does not count: a Data Analyst who reports "für den Vertrieb" has no sales years."""
    wanted = _field_words(words)
    plain = [word for word in words if "-" not in word]
    pairs = [f"{_stem(first)} {_stem(second)}" for first, second in zip(plain, plain[1:])]
    every_field = {member for group in FIELD_GROUPS for member in group}
    weights = {}
    for station in stations:
        title = fold(str(station.get("title") or ""))
        stemmed = " ".join(_stem(word) for word in re.findall(r"[a-z0-9]+", title))
        found = any(_names(title, word) for word in wanted) or any(pair in stemmed for pair in pairs)
        if not found and not any(_names(title, member) for member in every_field):
            text = fold(" ".join([str(station.get("employer") or ""),
                                  *(str(line) for line in station.get("description") or [])]))
            found = any(_names(text, word) for word in wanted if len(word) >= 4)
        if found:
            weights[str(station.get("id") or "")] = 1.0
    return weights


def _backing_stations(found, words: Sequence[str], weight: float) -> dict[str, float]:
    """Stations next to the field: they back one of the ad's keywords that names the field of its years (the
    Controller who built the "Power BI" reports, for "BI-Beratung"). Each counts with ``weight`` (half), never scaled
    by a share of the must-haves (Filter quality, 2026-12-11)."""
    own = [word for word in words if word not in _FIELD_WIDE]
    weights = {}
    for row in found.rows:
        if row.status == "hidden":
            continue
        names = fold(f"{row.keyword.term} {row.keyword.canonical}")
        if not any(_names(names, word) for word in own):
            continue
        for backing in row.backings:
            if backing.station and backing.level == "applied":
                weights[str(backing.station)] = weight
    return weights


def _experience(extraction: Extraction, found, groups: Mapping[str, list], person: Person, title: str,
                rules: Mapping[str, Any], today: date, ad: str = "") -> tuple[Part, dict[str, Any] | None]:
    weight = rules["weights"]["experience"]
    stations = [station if station.get("id") else {**station, "id": f"#{number}"}
                for number, station in enumerate(person.stations)]
    every = _months(stations, None, today, half_weight=rules["half_weight"]) / 12
    words = years_field(ad)
    # The ad names the field of its years: the stations in it count in full, the stations next to it (they back the
    # ad's keyword of that field) half. No field named ("3 Jahre Berufserfahrung"): every station counts.
    field = None
    if words:
        field = _backing_stations(found, words, float(rules["half_weight"]))
        field.update(_field_stations(stations, words))
    have = every if field is None else _months(stations, field, today, half_weight=rules["half_weight"]) / 12
    have = min(have, every)
    asked = extraction.years
    value, reasons, cap = 1.0, [], None
    long_shot = rules["long_shot"]
    if asked:
        value = _step(rules["years_shortfall"], asked - have)
        reasons.append(f"{asked} year{'s' if asked != 1 else ''} asked, you have about {_years_text(have)}")
        if asked - round(have * 2) / 2 >= float(long_shot["years"]):
            cap = {"kind": "long_shot", "cap": rules["caps"]["long_shot"], "reason": reasons[-1]}
    level = title_level(title)
    gap = level - person.level if level >= 2 else 0
    if gap > 0:
        value *= _step(rules["title_gap"], gap)
        if person.level_years is not None:
            source = f" (about {_years_text(person.level_years)} working years, from {person.level_source})"
        else:
            source = f" (from {person.level_source})" if person.level_source else ""
        reasons.insert(0, f"{'Lead' if level == 3 else 'Senior'} role, you are at {SENIORITY[person.level]} level{source}")
        if gap >= int(long_shot["title_gap"]):
            cap = {"kind": "long_shot", "cap": rules["caps"]["long_shot"], "reason": reasons[0]}
        elif cap is None:
            # Filter quality (2026-12-11): with the years in full, a role one level above is a Stretch at most (as one
            # language level below is); the share of the must-haves no longer holds such jobs down.
            cap = {"kind": "title_gap", "cap": rules["caps"]["title_one_above"], "reason": reasons[0]}
    if not reasons:
        shown = _years_text(have)
        reasons.append("No years of experience asked" + (f", about {shown} year{'' if shown == '1' else 's'} of yours fit"
                                                         if have >= 0.5 else ""))
    return Part(value, weight, "; ".join(reasons)), cap


_LANGUAGE_WORDS = "|".join(sorted((re.escape(fold(name)) for name in LANGUAGE_NAMES), key=len, reverse=True))
PHRASES = (
    re.compile(rf"(?:fluent|fliessend\w*|verhandlungssicher\w*|business[- ]fluent|native|muttersprachlich\w*)\s+"
               rf"(?:in\s+)?((?:{_LANGUAGE_WORDS})\b(?:\s*(?:and|und|&|,|/)\s*(?:{_LANGUAGE_WORDS})\b)*)"),
    re.compile(rf"((?:{_LANGUAGE_WORDS})\b(?:\s*(?:and|und|&|,|/)\s*(?:{_LANGUAGE_WORDS})\b)*)\s*[(,:-]?\s*"
               rf"(?:fluent|fliessend|verhandlungssicher|\(?c[12]\b)"),
    re.compile(rf"((?:{_LANGUAGE_WORDS})\b(?:\s*(?:and|und|&|,|/)\s*(?:{_LANGUAGE_WORDS})\b)*)[\s-]+"
               rf"(?:speaking|sprachig)"),
)


def phrase_languages(title: str, ad: str = "") -> set[str]:
    """Languages the title or a requirement line asks for by a bare phrase ("Fluent German", "German speaking",
    "(French and German Speaking)", "fließend Deutsch", "Deutsch verhandlungssicher"), as language codes."""
    found: set[str] = set()
    for line in [fold(title)] + [line for line in requirement_lines(ad) if not _NICE.search(line)]:
        for pattern in PHRASES:
            for match in pattern.finditer(line):
                for word in re.finditer(_LANGUAGE_WORDS, match.group(1)):
                    # "Fluent English, German B2 or higher": German is asked at its own, lower level (Filter quality,
                    # 2026-12-11; read since an ad on one line is cut into its lines).
                    if re.match(r"\s*\(?(?:a[12]|b[12])\b", line[match.start(1) + word.end():]):
                        continue
                    code = _CODES.get(word.group(0))
                    if code:
                        found.add(code)
    return found


def _language(extraction: Extraction, person: Person, rules: Mapping[str, Any], *, title: str = "",
              ad: str = "") -> tuple[Part, dict[str, Any] | None]:
    weight = rules["weights"]["language"]
    asked: dict[str, tuple[int, bool]] = {}          # code -> (rank, stated by the ad)
    mentioned = set()
    for entry in extraction.languages:
        mentioned.add(entry["code"])
        if entry.get("priority") != "must":
            continue                                  # a nice-to-have language never lowers the score
        asked[entry["code"]] = (_rank(entry.get("level")) or _rank(rules["implicit_level"]), True)
    for code in phrase_languages(title or extraction.title, ad):
        mentioned.add(code)
        asked[code] = (max(asked.get(code, (0, True))[0], _rank(rules["phrase_level"])), True)
    if extraction.language in ENGLISH_NAMES and extraction.language not in mentioned:
        asked[extraction.language] = (_rank(rules["implicit_level"]), False)
    if not asked:
        return Part(1.0, weight, "No language asked"), None
    if not person.languages:
        return Part(rules["no_languages"], weight, "No language levels recorded in your profile"), None
    worst: tuple[float, str, int, bool] | None = None
    for code, (rank, stated) in asked.items():
        mine = person.languages.get(code, 0)
        gap = max(0, rank - mine)
        value = float(rules["language_steps"][min(gap, 3)])
        name = ENGLISH_NAMES.get(code, code)
        level = LEVEL_NAMES.get(rank, "")
        have = LEVEL_NAMES.get(mine, "none recorded")
        text = f"{name} {level} asked, you have {have}" if stated else f"Ad in {name} ({level} assumed), you have {have}"
        if worst is None or (value, -gap) < (worst[0], -worst[2]):
            worst = (value, text, gap, stated)
    assert worst is not None
    # HQ (2026-12-10): two or more levels below is a Long shot, one level below a Stretch at most, also for the
    # language the ad is written in.
    cap = None
    if worst[2] >= 2:
        cap = {"kind": "language", "cap": rules["caps"]["language"], "reason": worst[1]}
    elif worst[2] == 1:
        cap = {"kind": "language", "cap": rules["caps"]["language_one_below"], "reason": worst[1]}
    return Part(worst[0], weight, worst[1]), cap


DEGREE_LEVELS = (
    ("enrolled", r"eingeschrieben\w*|immatrikuliert\w*|enrolled"),
    ("doctorate", r"\bphd\b|ph\.d|promotion\b|doktor\w*|doctorate"),
    ("master", r"master\w*|\bm\.?\s?sc\b|diplom\b(?!,)"),
    ("bachelor", r"bachelor\w*|\bb\.?\s?sc\b|studium\w*|hochschulabschluss|hochschulstudium|\bdegree\b"),
    ("vocational", r"ausbildung\w*|apprenticeship|training as|berufsausbildung"),
)
FIELDS: dict[str, tuple[str, ...]] = {   # field -> group; the words as they are written in ads and CVs (folded)
    "quant": ("informatik", "computer science", "mathemati", "statisti", "physik", "physics", "data science",
              "wirtschaftsinformatik", "information systems", "naturwissenschaft", "natural science", "econometric",
              "oekonometrie", "operations research", "quantitativ", "quantitative", "mint", "stem", "ingenieur",
              "engineering", "data analytics", "volkswirtschaft", "economics", "vwl"),
    "business": ("betriebswirtschaft", "bwl", "business administration", "wirtschaftswissenschaft", "management",
                 "kaufmaennisch", "marketing", "finance", "finanz", "controlling", "wirtschaftsingenieur",
                 "volkswirtschaft", "economics", "vwl", "wirtschaftsinformatik"),
    "health": ("pflege", "medizin", "gesundheit", "nursing", "medicine", "health"),
    "humanities": ("geschichte", "germanistik", "kulturwissenschaft", "history", "literatur", "philosophie",
                   "sprachwissenschaft", "linguistics"),
}
_COMPARABLE = re.compile(r"vergleichbar|aehnlich|related|similar|comparable|o\.\s?ae\.|or equivalent|entsprechend")


def _fields(text: str) -> set[str]:
    folded = fold(text)
    return {word for words in FIELDS.values() for word in words if re.search(rf"\b{re.escape(word)}", folded)}


def _groups(words: Iterable[str]) -> set[str]:
    """The groups of the fields (economics is both quantitative and business)."""
    return {name for word in words for name, group in FIELDS.items() if word in group}


def _degree(extraction: Extraction, person: Person, rules: Mapping[str, Any]) -> Part:
    weight = rules["weights"]["degree"]
    asked = extraction.degree or {}
    if not asked.get("level"):
        return Part(1.0, weight, "No degree asked")
    text = str(asked.get("text") or "")
    folded = fold(text)
    rules_degree = rules["degree"]
    if asked["level"] == "enrolled":
        if person.enrolled:
            return Part(1.0, weight, "Enrolment asked, you are enrolled")
        return Part(rules_degree["not_enrolled"], weight, "Enrolment asked, you are not enrolled")
    levels = [DEGREE_RANK[name] for name, pattern in DEGREE_LEVELS if name in DEGREE_RANK and re.search(pattern, folded)]
    alternatives = re.search(r"\b(?:oder|or|bzw|alternativ)\b", folded)
    rank = min(levels) if levels and alternatives else DEGREE_RANK.get(asked["level"], 2)
    best = max((degree[0] for degree in person.degrees), default=0)
    value, reasons = 1.0, []
    gap = rank - best
    if gap >= 2:
        value = rules_degree["two_below"]
    elif gap == 1:
        value = rules_degree["one_below"]
    if gap > 0:
        have = DEGREE_NAMES.get(best, "no degree recorded")
        reasons.append(f"{DEGREE_NAMES[rank]} asked, your highest is {have}" if best else
                       f"{DEGREE_NAMES[rank]} asked, no degree recorded")
    # "Ausbildung oder Studium der Informatik": an alternative that names no field asks for none.
    pieces = [piece for piece in re.split(r"\b(?:oder|or|bzw)\b", folded)
              if any(re.search(pattern, piece) for name, pattern in DEGREE_LEVELS)]
    wanted = set() if any(not _fields(piece) for piece in pieces[1:]) or not pieces else _fields(text)
    if wanted:
        mine = set().union(*(_fields(field_) for _, field_ in person.degrees)) if person.degrees else set()
        same = bool(wanted & mine) or bool(_groups(wanted) & _groups(mine))
        if not same:
            value *= rules_degree["other_field"]
            fields_mine = ", ".join(field_ for _, field_ in person.degrees[:1]) or "none recorded"
            reasons.append(f"Other field of study than asked (yours: {fields_mine})")
    if not asked.get("required") or _NICE.search(folded):
        value = 1 - rules_degree["nice_share"] * (1 - value)
    if not reasons:
        reasons.append(f"{DEGREE_NAMES[rank]} asked, you have it" + (" in a fitting field" if wanted else ""))
    elif _COMPARABLE.search(folded) and value < 1:
        reasons[-1] += " (the ad accepts comparable ones)"
    return Part(value, weight, "; ".join(reasons))


def _closeness(relevance: float | None, thresholds: Mapping[str, Any] | None, rules: Mapping[str, Any]) -> Part:
    weight = rules["weights"]["closeness"]
    close = rules["closeness"]
    if relevance is None:
        return Part(close["none"], weight, "No relevance score yet")
    thresholds = thresholds or {"priority": 12, "review": 6}
    review = float(thresholds.get("review", 6)) or 6.0
    priority = max(float(thresholds.get("priority", 12)), review + 1)
    if relevance <= 0:
        value = 0.0
    elif relevance < review:
        value = close["review"] * relevance / review
    elif relevance < priority:
        value = close["review"] + (close["priority"] - close["review"]) * (relevance - review) / (priority - review)
    else:
        top = priority + (priority - review) / 2
        value = min(1.0, close["priority"] + (1 - close["priority"]) * (relevance - priority) / (top - priority))
    where = "close to" if relevance >= priority else "partly in" if relevance >= review else "far from"
    return Part(value, weight, f"Relevance {relevance:g}: {where} your target fields")


# ------------------------------------------------------------------------------------------------- knock-outs

_REQUIRED = re.compile(r"erforderlich|zwingend|voraussetzung|benoetigt|notwendig|\bmuss|muessen|required|\bmust\b|"
                       r"mandatory|\bonly\b|need to|needs to|essential|necessary|cannot sponsor|can't sponsor|"
                       r"unable to sponsor|not able to sponsor|no visa sponsorship|keine visa|kein visum")
_NICE = re.compile(r"von vorteil|wuenschenswert|nice to have|a plus|is a plus|preferred|ideally|idealerweise|gerne|"
                   r"waere schoen|optional")
_NOT = re.compile(r"nicht erforderlich|not required|keine voraussetzung|not necessary|nicht notwendig|not needed|"
                  r"\b(?:we|wir) (?:can |will |do |gladly |gerne )?(?:offer|provide|support|sponsor|unterstuetzen)|"
                  r"sponsorship (?:is )?(?:available|possible|offered)")
_EU = ("deutsch", "german", "oesterreich", "austria", "belgi", "bulgar", "daen", "dan", "eston", "finn", "franz", "fren",
       "griech", "greek", "irisch", "irish", "ital", "kroat", "croat", "lett", "latvi", "litau", "lithuan", "luxem",
       "malt", "niederl", "dutch", "poln", "polish", "portug", "rumaen", "roman", "schwed", "swed", "slowak", "slovak",
       "slowen", "sloven", "span", "tschech", "czech", "ungar", "hungar", "zypr", "cypr", "norweg", "norw", "island",
       "icel", "liechtenstein", "schweiz", "swiss")
TOPICS = {
    "citizenship": re.compile(r"staatsangehoerigkeit|staatsbuergerschaft|citizenship|staatsbuerger|eu-buerger|"
                              r"eu citizens?\b"),
    "work_permit": re.compile(r"arbeitserlaubnis|arbeitsgenehmigung|aufenthaltstitel|work permit|right to work|"
                              r"eligible to work|authori[sz](?:ation|ed) to work|visa sponsorship|sponsor (?:a |your )?visas?|"
                              r"keine visa|kein visum"),
    "driving_licence": re.compile(r"fuehrerschein|fahrerlaubnis|driving licen[cs]e|driver'?s licen[cs]e"),
    "clearance": re.compile(r"sicherheitsueberpruefung|\bue[23]\b|\bsue[23]?\b|security clearance|geheimschutz"),
    "onsite": re.compile(r"fully on-?site|on-?site[^.]{0,40}(?:five|5) days|(?:five|5) days[^.]{0,30}(?:on-?site|in "
                         r"(?:the|our) office)|no remote|kein(?:e)? (?:home ?office|remote|mobiles arbeiten)|"
                         r"100\s?% (?:vor ort|on-?site|praesenz)|praesenzpflicht|(?:ausschliesslich|nur|komplett) vor ort|"
                         r"(?:fuenf|5) tage (?:pro woche |die woche )?(?:vor ort|im buero)"),
}
_SKIP_SECTIONS = {"offer", "about", "legal", "apply", "contact", "benefits"}


def requirement_lines(ad: str) -> list[str]:
    """The ad's lines outside the company text, the benefits and the legal text, folded (an ad the lists keep on one
    line is cut before its headings and bullets first, Filter quality 2026-12-11)."""
    lines, section = [], ""
    for raw in raw_lines(ad):
        found = heading(raw) if raw.strip() else None
        if found is not None:
            section = found[0]
            if not found[1]:
                continue
        if section in _SKIP_SECTIONS or not raw.strip():
            continue
        lines += [fold(part) for part in re.split(r"(?<=[.!?])\s+", raw) if part.strip()]
    return lines


def knockouts(ad: str, person: Person, *, location: str = "", onsite_km: float = 60) -> list[str]:
    """Knock-outs the ad states and the profile clearly misses (plain reasons); unknown is never one."""
    found: list[str] = []
    seen: set[str] = set()
    for line in requirement_lines(ad):
        if _NICE.search(line) or _NOT.search(line):
            continue
        for topic, pattern in TOPICS.items():
            if topic in seen or not pattern.search(line):
                continue
            reason = _missed(topic, line, person, location, onsite_km, ad)
            if reason:
                seen.add(topic)
                found.append(reason)
    return found


def _missed(topic: str, line: str, person: Person, location: str, onsite_km: float, ad: str = "") -> str:
    required = bool(_REQUIRED.search(line))
    if topic == "citizenship":
        nationality = fold(person.nationality)
        if not nationality.strip():
            return ""
        if re.search(r"deutsche|german", line) and not re.search(r"\beu\b|european", line):
            if not re.search(r"deutsch|german", nationality):
                return "German citizenship required, your profile names another"
        elif re.search(r"\beu\b|european|eu-", line):
            if not any(name in nationality for name in _EU):
                return "EU citizenship required, your profile names another"
        return ""
    if topic == "work_permit":
        if person.needs_visa and (required or re.search(r"sponsor", line)):
            return "A work permit without sponsorship is required, your profile says you need one"
        return ""
    if topic == "driving_licence":
        if person.driving_licence is False and (required or re.search(r"klasse|class", line)):
            return "Driving licence required, your profile says none"
        return ""
    if topic == "clearance":
        if person.security_clearance is False and required:
            return "Security clearance required, your profile says no"
        return ""
    if topic == "onsite":
        if person.relocates is not False or person.home is None or not location.strip():
            return ""
        from .geography import locate
        try:
            # Search fix (2026-12-12): "verschiedene Orte" counts with the nearest place the ad names.
            place = locate(location, ad, person.home)
        except Exception:  # noqa: BLE001 - an unknown place is never a knock-out
            return ""
        distance = place.distance_from_home_km
        if distance is not None and distance > onsite_km:
            where = f"{place.place}, the nearest of the ad's places" if place.place else location
            return f"On-site work in {where} (about {distance:.0f} km), your profile says you do not relocate"
    return ""


# ------------------------------------------------------------------------------------------------- the score


LOW_CONFIDENCE = "Few requirements could be read from this ad"


def score(extraction: Extraction, found, person: Person, *, title: str = "", ad: str = "", location: str = "",
          relevance: float | None = None, thresholds: Mapping[str, Any] | None = None,
          rules: Mapping[str, Any] | None = None, today: date | None = None, gate: Any = None,
          title_close: float | None = None) -> Chance:
    """The chance of one ad from its extraction and match (see the module text). ``gate``: the profession or split
    verdict of jobfilter.fitgate for a job Prepare keeps; ``title_close``: 1 when the title is one of the person's
    target titles, else 0 (orders the low-confidence jobs with the relevance score)."""
    rules = rules or DEFAULTS
    today = today or date.today()
    title = title or extraction.title
    groups = _must_groups(found, location)
    must, unbacked = _must(groups, rules)
    language, language_cap = _language(extraction, person, rules, title=title, ad=ad)
    experience, experience_cap = _experience(extraction, found, groups, person, title, rules, today, ad)
    parts = {
        "must": must,
        "experience": experience,
        "language": language,
        "degree": _degree(extraction, person, rules),
        "closeness": _closeness(relevance, thresholds, rules),
    }
    total = sum(part.weight for part in parts.values()) or 1.0
    raw = 100 * sum(part.value * part.weight for part in parts.values()) / total
    # HQ (2026-12-10): the weakest of must-haves, experience and language limits the result.
    floor = float(rules["weakest"])
    raw = min(raw, 100 * (floor + (1 - floor) * min(must.value, experience.value, language.value)))
    caps = [cap for cap in (language_cap, experience_cap) if cap]
    caps += [{"kind": "knockout", "cap": rules["caps"]["knockout"], "reason": reason}
             for reason in knockouts(ad, person, location=location, onsite_km=float(rules["onsite_km"]))]
    if gate is not None:
        caps.append({"kind": "gate", "cap": rules["caps"]["long_shot"] if getattr(gate, "out", False)
                     else rules["caps"]["gate"], "reason": str(getattr(gate, "reason", "") or gate)})
    confident = len(groups) >= int(rules["min_musts"])
    if not confident:
        # Filter quality (2026-12-11): ordered by title and field closeness instead of one flat number; without a
        # relevance score and a target title there is nothing to order by (the flat cap as before).
        high = float(rules["caps"]["low_confidence"])
        if relevance is None and title_close is None:
            cap = high
        else:
            close = max(parts["closeness"].value if relevance is not None else 0.0, float(title_close or 0.0))
            low = float(rules["low_confidence_floor"])
            cap = low + (high - low) * max(0.0, min(1.0, close))
        caps.append({"kind": "low_confidence", "cap": round(cap), "reason": LOW_CONFIDENCE})
    value = min([raw, *(float(cap["cap"]) for cap in caps)])
    final = int(round(value))
    weakest = sorted(parts.values(), key=lambda part: part.value)
    reasons = [cap["reason"] for cap in sorted(caps, key=lambda cap: cap["cap"]) if cap["kind"] != "low_confidence"]
    reasons = list(dict.fromkeys(reasons))
    if not confident:
        reasons.insert(min(len(reasons), 1), LOW_CONFIDENCE)   # always among the three reasons
    for part in weakest:   # a part's reason without the pieces a cap already says
        pieces = [piece for piece in part.reason.split("; ") if piece not in reasons]
        if pieces:
            reasons.append("; ".join(pieces))
    return Chance(final, band(final, rules["bands"]), parts, caps, reasons[:3], unbacked, confident, len(groups))


def score_ad(ad: str, *, title: str, employer: str = "", location: str = "", person: Person, facts: Sequence[Any],
             cv_data: Mapping[str, Any] | None = None, relevance: float | None = None,
             thresholds: Mapping[str, Any] | None = None, rules: Mapping[str, Any] | None = None,
             hidden: Iterable[str] = (), today: date | None = None, gate: Any = None,
             title_close: float | None = None) -> Chance:
    """Extract, match and score one ad (no model, no network)."""
    from . import atsmatch, keywords
    cv_data = cv_data or {}
    extraction = keywords.extract(ad, title, employer, tools=[str(skill) for skill in cv_data.get("skills") or []])
    found = atsmatch.match(extraction, facts, hidden=hidden, cv_data=cv_data)
    return score(extraction, found, person, title=title, ad=ad, location=location, relevance=relevance,
                 thresholds=thresholds, rules=rules, today=today, gate=gate, title_close=title_close)


# ------------------------------------------------------------------------------------------------- for the app


def _yaml(path: Any) -> Any:
    import yaml
    from pathlib import Path
    try:
        return yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    except (OSError, ValueError, TypeError):
        return {}


def _intake(config) -> Mapping[str, Any]:
    """workspace/intake.yaml of the setup (seniority, relocation), next to the person's folders."""
    from pathlib import Path
    for base in (Path(config.applicant_profile_path).parent.parent, Path(config.keywords_path).parent):
        found = _yaml(base / "workspace" / "intake.yaml")
        if isinstance(found, Mapping) and found:
            return found
    return {}


def context(config, *, today: date | None = None) -> dict[str, Any]:
    """What scoring many ads needs, read once: the person, the facts, the CV data, the weights and the keywords the
    person marked "Not mine". Raises nothing: without CV data the person is built from the profile alone."""
    from . import atsmatch, evidence
    from .cvdata import CvDataError, load_cv_data
    profile = _yaml(config.applicant_profile_path)
    profile = profile if isinstance(profile, Mapping) else {}
    configured = evidence.configured()
    bank = configured.get("bank") if isinstance(configured.get("bank"), Mapping) else _yaml(config.answer_bank_path)
    tier2 = [str(item) for item in (bank or {}).get("tier2_skills") or []] if isinstance(bank, Mapping) else []
    try:
        cv_data = load_cv_data(config.cv_data_path, tier2_skills=tier2, profile=profile)
    except (CvDataError, OSError):
        cv_data = {}
    intake = _intake(config)
    region = intake.get("region") if isinstance(intake.get("region"), Mapping) else {}
    try:
        from .atswriter import hidden_keywords
        hidden = hidden_keywords(config)
    except Exception:  # noqa: BLE001 - no list of hidden keywords: none hidden
        hidden = []
    own = str(getattr(config, "seniority", "") or "")
    seniority, source = (own, "config.yaml") if own else (intake.get("seniority") or "", "setup")
    try:
        from .scoring import load_keywords
        keywords = load_keywords(config.keywords_path)
    except (OSError, ValueError, TypeError, AttributeError):
        keywords = {}
    from .fitgate import background
    return {
        "person": person_of(cv_data, profile, applicant_status=str(config.applicant_status or ""),
                            seniority=seniority, seniority_source=source,
                            home=config.home_coordinates, relocation=region.get("relocation"), today=today),
        "facts": atsmatch.facts_of(cv_data, configured.get("ledger"), tier2=tier2),
        "cv_data": cv_data, "rules": settings(getattr(config, "chance_weights", None) or {}),
        "thresholds": dict(config.thresholds), "hidden": hidden, "today": today,
        # Filter quality (2026-12-11): the profession and split gates, and the target titles for low confidence.
        "background": background(cv_data, keywords) if (cv_data or keywords) else None, "keywords": keywords,
    }


def _title_close(title: str, keywords: Mapping[str, Any] | None) -> float | None:
    """1 when the title is one of the person's target titles (keywords.json priority_title_evidence), 0.5 for a
    boosted title word, else 0; None without keywords."""
    if not keywords or "priority_title_evidence" not in keywords:
        return None
    from .scoring import _hits, normalize, priority_title_hits
    if priority_title_hits(title, keywords):
        return 1.0
    return 0.5 if _hits(normalize(title), keywords.get("title_boost") or []) else 0.0


def for_job(job: Any, found: Mapping[str, Any]) -> dict[str, Any] | None:
    """The chance of one job of the lists (an ApplicationJob or a manifest), as kept in the package manifest; None
    when the job has no ad text or the score fails (the job keeps its place in the list order)."""
    get = job.get if isinstance(job, Mapping) else (lambda name, default="": getattr(job, name, default))
    ad = str(get("full_text", "") or "")
    if not ad.strip():
        return None
    try:
        relevance = get("score", None)
        title = str(get("title", "") or "")
        gate = None
        if found.get("background") is not None and str(get("board", "") or "").casefold() != "manual":
            from .fitgate import check, far_from_targets
            gate = check(title, ad, found["background"])
            if gate is None or not gate.out:
                # HQ's review of #10 (B): a job far from the person's targets is never above Long shot.
                gate = far_from_targets(title, ad, found["background"]) or gate
        result = score_ad(ad, title=title, employer=str(get("employer", "") or ""),
                          location=str(get("location", "") or ""), person=found["person"], facts=found["facts"],
                          cv_data=found["cv_data"],
                          relevance=None if relevance in (None, "") else float(relevance),
                          thresholds=found["thresholds"], rules=found["rules"], hidden=found["hidden"],
                          today=found["today"], gate=gate, title_close=_title_close(title, found.get("keywords")))
    except Exception:  # noqa: BLE001 - a score that fails never stops Prepare
        return None
    return result.as_dict()


def package_ad(folder: Any) -> str:
    """The ad text kept in a package (stellenanzeige.txt, else the letter brief)."""
    from pathlib import Path
    import json
    folder = Path(folder)
    try:
        return (folder / "stellenanzeige.txt").read_text(encoding="utf-8")
    except OSError:
        pass
    try:
        brief = json.loads((folder / "letter_brief.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return ""
    return str(brief.get("ad_text_full") or brief.get("ad_text") or "")


def fill_missing(output_dir: Any, config, found: Mapping[str, Any] | None = None) -> int:
    """Open packages prepared before the setting was on get their chance (read from the ad kept in the package), and
    open packages scored by an older version of these rules get it again (HQ 2026-12-13: packages scored before the
    MS Office and customer-care equivalents kept their old score and fell under daily_min_chance). A package she
    already confirmed keeps its score (chance_at_confirmation is the one compared with outcomes)."""
    from pathlib import Path
    import json
    from .safeio import atomic_write_json
    found = found or context(config)
    filled = 0
    for path in sorted(Path(output_dir).glob("*/application.json")):
        try:
            manifest = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        earlier = manifest.get("chance")
        if manifest.get("submission_status") in {"submitted", "skipped", "expired"}:
            continue
        if isinstance(earlier, Mapping) and (earlier.get("version") == VERSION or manifest.get("confirmed_at")):
            continue
        result = for_job({**manifest, "full_text": package_ad(path.parent)}, found)
        if result is None:
            continue
        manifest["chance"] = result
        atomic_write_json(path, manifest)
        filled += 1
    return filled


def preview(output_dir: Any, config, found: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    """Every open package with its chance, best first (queue order with ``chance``), computed now and written
    nowhere: for checking a real queue before the setting is switched on (``python -m jobfilter chance-preview``)."""
    from pathlib import Path
    import json
    found = found or context(config)
    rows = []
    for path in sorted(Path(output_dir).glob("*/application.json")):
        try:
            manifest = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if manifest.get("submission_status") in {"submitted", "skipped", "expired"}:
            continue
        result = for_job({**manifest, "full_text": package_ad(path.parent) or manifest.get("full_text") or ""}, found)
        rows.append({"id": str(manifest.get("application_id") or ""), "title": str(manifest.get("title") or ""),
                     "employer": str(manifest.get("employer") or ""), "manual": str(manifest.get("board") or "")
                     .casefold() == "manual", "chance": result})
    order = {name: index for index, name in enumerate(BANDS)}
    rows.sort(key=lambda row: (row["chance"] is None,
                               order.get((row["chance"] or {}).get("band"), len(BANDS)),
                               0 if (row["chance"] or {}).get("confident", True) else 1,
                               -int((row["chance"] or {}).get("score") or 0), row["title"].casefold()))
    return rows


def preview_lines(rows: Sequence[Mapping[str, Any]], order: str) -> list[str]:
    lines = [f"Chance preview (read-only, nothing written; queue_order is {order}): {len(rows)} open package(s), "
             "best first. Shown to you only, never to an employer."]
    for rank, row in enumerate(rows, 1):
        found = row["chance"]
        head = f"{rank:>3}. " + (f"{found['score']:>3} {found['band']:<9} {'confident' if found.get('confident', True) else 'low confidence'}"
                                 if found else "  - no ad text in the package, no score")
        lines.append(f"{head}  {row['title']}, {row['employer']} [{row['id']}]" + ("  (manual job: first in the queue)"
                                                                                  if row["manual"] else ""))
        for reason in (found or {}).get("reasons") or []:
            lines.append(f"       - {reason}")
    return lines
