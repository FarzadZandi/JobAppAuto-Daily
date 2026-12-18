"""Every CV statement traces to a line of her files (HQ's CV review, 2026-12-13).

Writer B may now write the CV in the ad's words: a headline after the ad's job title, a profile whose first sentence
names the ad's main tasks she has done, bullets reworded with the ad's term for the same activity, and a skills block
in the ad's wording. In exchange, each such statement names the lines of her files it comes from, and this check
reads them without a model:

- a source is one of her own lines: a line of her approved family CV (``<station id>:<n>``, ``profile``, ``headline``,
  ``competency:<name>``), a confirmed fact (``fact:E004``), a skill or a station title of her CV data
  (``skill:Excel``, ``station:<id>``);
- every number in the statement stands in a source;
- every tool or system in it (SAP, ERP, Salesforce, Excel, ...) stands in a source or in her skills;
- every language level in it stands in a source;
- every activity term in it (Bestellungen, Reklamationen, Termine, Auftragsabwicklung, Rechnungen, Einkauf, ...)
  is shown by a source: its own word, or the word her line uses for the same activity (an "Angebot" by her
  "Konditionsgestaltung", "Kundenservice" by her "Kundenbetreuung" or "Anfragenbearbeitung");
- a word of a "no" answer in her profile interview never appears;
- a basic-knowledge fact (tier T2) is never told as experience.

A statement that fails keeps her original line instead; the reason is recorded. Nothing here uses the network or a model.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence


def fold(text: object) -> str:
    value = str(text or "").casefold()
    for old, new in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss"), ("\u2013", "-"), ("\u2014", "-")):
        value = value.replace(old, new)
    return " ".join(value.split())


# (name, pattern in the statement, words of which one must stand in a source). The patterns are on folded text.
ACTIVITIES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("Angebot", r"angebot", ("angebot", "konditionsgestaltung", "preisgestaltung", "preis- und konditionsgestaltung")),
    ("Auftrag", r"auftrag|auftraege", ("auftrag", "auftraege", "bestellung")),
    ("Bestellung", r"bestell", ("bestell", "auftrag", "order")),
    ("Reklamation", r"reklamation|beschwerde", ("reklamation", "beschwerde")),
    ("Termin", r"termin", ("termin",)),
    ("Rechnung", r"rechnung|faktur", ("rechnung", "faktur")),
    ("Lieferung", r"liefer|versand", ("liefer", "versand")),
    ("Einkauf", r"einkauf|beschaffung", ("einkauf", "beschaffung")),
    ("Disposition", r"disposition|disponier", ("disposition", "disponier")),
    ("Zoll und Spedition", r"zoll|spedition|logistik", ("zoll", "spedition", "logistik")),
    ("Buchhaltung", r"buchhaltung|buchung|debitor|kreditor", ("buchhaltung", "buchung", "debitor", "kreditor")),
    ("Kalkulation", r"kalkul", ("kalkul",)),
    ("Kundenservice", r"kundenservice|customer service|kundendienst",
     ("kundenservice", "customer service", "kundendienst", "kundenbetreuung", "anfragenbearbeitung", "kundenanfrage")),
    ("Kundenanfragen", r"anfrage", ("anfrage",)),
    ("Vertriebsinnendienst", r"innendienst", ("innendienst", "vertrieb")),
    ("Aussendienst", r"aussendienst", ("aussendienst",)),
    ("Telefon", r"telefon", ("telefon",)),
    ("Verhandlung", r"verhandl", ("verhandl", "abstimmung der konditionen")),
    ("Leitung", r"\bleiter|\bleitung|teamlead|head of|personalverantwortung|fuehrungs", ("leiter", "leitung", "fuehrung")),
    ("Senior", r"\bsenior\b", ("senior",)),
    ("Manager", r"manager", ("manager",)),
    ("Kaufmaennische Ausbildung", r"kauffrau|kaufmann|ausbildung", ("kauffrau", "kaufmann", "ausbildung")),
    ("Projektleitung", r"projektleitung|projektmanagement", ("projektleitung", "projektmanagement", "projekt")),
    ("Messe", r"messe", ("messe",)),
    ("Marketing", r"marketing", ("marketing", "kampagne", "content", "seo")),
)
TOOLS = ("SAP", "ERP", "Salesforce", "HubSpot", "Navision", "DATEV", "Dynamics", "Oracle", "Lexware", "abas", "proALPHA",
         "Excel", "PowerPoint", "Word", "Outlook", "Teams", "MS Office", "Microsoft Office", "CRM", "CMS", "SEO",
         "Google Analytics", "Google Ads", "Power BI", "Tableau", "SQL", "Python", "Shopify", "WordPress", "Jira")
OFFICE = ("excel", "powerpoint", "word", "outlook", "ms office", "microsoft office")
LEVEL = re.compile(r"\b(A1|A2|B1|B2|C1|C2|Muttersprache|verhandlungssicher|fliessend|fließend)\b", re.I)
NUMBER = re.compile(r"\d[\d.,]*")


@dataclass
class Sources:
    """Her own lines, by the name a statement cites them with."""
    lines: dict[str, str] = field(default_factory=dict)
    station_of: dict[str, str] = field(default_factory=dict)     # source name -> station id (bullets and facts)
    station_titles: dict[str, str] = field(default_factory=dict)
    competency_names: list[str] = field(default_factory=list)
    basic: set[str] = field(default_factory=set)                 # tier T2 facts
    skills: list[str] = field(default_factory=list)
    no: list[str] = field(default_factory=list)                  # "no" answers of her profile interview

    def get(self, name: str) -> str | None:
        key = str(name or "").strip()
        if key in self.lines:
            return self.lines[key]
        folded = {fold(k): k for k in self.lines}
        return self.lines.get(folded.get(fold(key), ""), None)

    def all_text(self) -> str:
        return "\n".join(self.lines.values())


def sources(selection: Mapping[str, Any], cv_data: Mapping[str, Any], facts: Mapping[str, Any] | None = None,
            no: Sequence[str] = ()) -> Sources:
    """Her lines: the approved family CV (selection), her confirmed facts, her CV data's skills and station titles."""
    from .cvdata import stations as known_stations
    result = Sources(skills=[str(item) for item in cv_data.get("skills") or []], no=[str(item) for item in no])
    known = known_stations(cv_data)
    for station in selection.get("stations") or []:
        station_id = str(station.get("id"))
        lines = station.get("bullets") if station.get("bullets") is not None else (known.get(station_id) or {}).get("description") or []
        for number, line in enumerate(lines):
            result.lines[f"{station_id}:{number}"] = str(line)
            result.station_of[f"{station_id}:{number}"] = station_id
    # Her CV data's own bullets count too (2026-12-18, Muster Personal: the writer cited "<station>:5", her sixth
    # line in lebenslauf_daten, while the family CV holds five; the verbatim line was refused as untraced).
    for station_id, entry in known.items():
        for number, line in enumerate(entry.get("description") or []):
            key = f"{station_id}:{number}"
            if key not in result.lines:
                result.lines[key] = str(line)
                result.station_of[key] = station_id
    result.station_titles = {sid: str(item["title"]).strip() for sid, item in known.items()
                             if item.get("section") == "work" and str(item.get("title") or "").strip()}
    result.competency_names = [str(item["name"]).strip() for item in selection.get("competencies") or []
                               if str(item.get("name") or "").strip()]
    for station_id, entry in known.items():
        result.lines[f"station:{station_id}"] = " ".join(str(entry.get(key) or "") for key in
                                                          ("title", "employer", "start", "end")).strip()
        result.station_of[f"station:{station_id}"] = station_id
    for item in cv_data.get("languages") or []:
        if isinstance(item, Mapping) and item.get("language"):
            result.lines[f"language:{item['language']}"] = f"{item['language']} {item.get('level') or ''}".strip()
    if selection.get("profile"):
        result.lines["profile"] = str(selection["profile"])
    headline = str((selection.get("header") or {}).get("headline") or "")
    if not headline:
        # HQ Monday test, item 7a: a family CV without a headline refused every headline; one built from her station
        # titles and competency names is hers.
        titles = [str(entry.get("title") or "") for entry in known.values()]
        names = [str(item.get("name") or "") for item in selection.get("competencies") or []]
        headline = " | ".join(part for part in [*titles, *names] if part.strip())
    if headline:
        result.lines["headline"] = headline
    for item in selection.get("competencies") or []:
        result.lines[f"competency:{item.get('name')}"] = f"{item.get('name')}: {item.get('details') or ''}"
    for skill in result.skills:
        result.lines[f"skill:{skill}"] = skill
    for item in (facts or {}).get("entries") or []:
        if not isinstance(item, Mapping) or not item.get("confirmed") or not item.get("id"):
            continue
        name = f"fact:{item['id']}"
        tools = ", ".join(str(tool) for tool in item.get("tools") or [])
        result.lines[name] = " ".join([str(item.get("statement") or ""), tools]).strip()
        if item.get("station"):
            result.station_of[name] = str(item["station"])
        if str(item.get("tier") or "") == "T2":
            result.basic.add(name)
    return result


def _numbers(text: str) -> set[str]:
    """The numbers of a text; language levels (B2, C1) are checked as levels."""
    return {re.sub(r"[.,]", "", value) for value in NUMBER.findall(LEVEL.sub(" ", text))}


# A sentence that declares one qualification the same as another ("eine mit einer kaufmännischen Ausbildung
# vergleichbare Qualifikation"): hers to decide, never a fact of the CV (HQ 14 Dec).
EQUIVALENCE = re.compile(r"vergleichbar\w*\s+(?:qualifikation|abschluss|ausbildung)|qualifikation\w*\s+vergleichbar|"
                         r"(?:mit|zu)\s+(?:einer|einem|der|dem)\s+[\w\s-]{0,40}(?:ausbildung|abschluss|studium)\s+vergleichbar|"
                         r"gleichwertig|entspricht\s+(?:einer|einem)\s+[\w\s-]{0,30}(?:ausbildung|abschluss)|"
                         r"equivalent\s+(?:to|qualification)|comparable\s+qualification", re.I)


_ROLE_WORDS = {"manager", "managerin", "mitarbeiter", "mitarbeiterin", "specialist", "spezialist", "spezialistin",
               "referent", "referentin", "sachbearbeiter", "sachbearbeiterin", "berater", "beraterin", "assistent",
               "assistentin", "junior", "senior", "und", "for", "the", "der", "die", "das", "im", "in"}


def headline_problem(text: str, known: Sources, *, ad_title: str = "") -> str:
    """Only copy her own titles and competency names, or an ad title supported by a station title."""
    from .occurrence import _title_form

    def title_form(value: str) -> str:
        # Feminine title variants may end in -in without changing the role.
        return re.sub(r"(?<=ist)in\b|(?<=ent)in\b", "", _title_form(value))

    allowed = {fold(item) for item in [*known.station_titles.values(), *known.competency_names]}
    ad = title_form(ad_title)
    if ad and ad in {title_form(value) for value in known.station_titles.values()}:
        allowed.add(fold(ad_title))
        allowed.add(fold(re.sub(r"\s*\([mwdx/]+\)\s*$", "", ad_title, flags=re.I)))
    # The ad title as the target role (2026-12-18, an employer "Digital Marketing Manager" for a co-founder whose titles cover its words
    # "Business Development & Digital Marketing"): allowed when every subject word of the title is in her own station
    # titles or competency names; the role word itself (Manager, Mitarbeiter, Specialist ...) is the target, no claim.
    core = re.sub(r"\s*\([^)]*\)", " ", ad_title or "")
    words = [w for w in re.findall(r"[\w&+-]{3,}", fold(core)) if w not in _ROLE_WORDS]
    hers = " ".join(fold(item) for item in [*known.station_titles.values(), *known.competency_names])
    if words and all(re.search(rf"(?<![\w]){re.escape(w)}", hers) for w in words):
        base = " ".join(fold(core).split())
        allowed.update({base, base + "in", re.sub(r"(manager|specialist|spezialist|referent|berater)\b", r"\1in", base)})
    if fold(text) in allowed:
        return ""
    parts = [fold(part) for part in re.split(r"\s*[·|•]\s*|\s+/\s+|\s+[-–]\s+", text)]
    return "" if parts and all(part in allowed for part in parts) else "headline names a role or competency her files do not support"


def check(text: str, cited: Iterable[str], known: Sources, *, station: str = "") -> list[str]:
    """Why the statement does not trace to her lines ([] when it does). ``station``: a bullet's station; then only
    that station's lines (and its facts) count, so an activity never moves to another employer."""
    problems: list[str] = []
    names = [str(name) for name in cited or [] if str(name).strip()]
    if not names:
        return ["names no line of her files"]
    found = []
    for name in names:
        line = known.get(name)
        if line is None:
            problems.append(f"cites {name}, which is not a line of her files")
            continue
        if station and known.station_of.get(name) not in {station, None} and not name.startswith(("skill:", "competency:")):
            problems.append(f"cites {name}, a line of another station")
            continue
        found.append((name, line))
    if not found:
        return problems or ["names no line of her files"]
    source = fold(" ".join(line for _, line in found))
    statement = fold(text)
    missing_numbers = sorted(_numbers(text) - _numbers(" ".join(line for _, line in found)))
    if missing_numbers:
        problems.append("numbers not in the cited lines: " + ", ".join(missing_numbers))
    skills = fold(" ".join(known.skills))
    for tool in TOOLS:
        if re.search(rf"(?<![\w-]){re.escape(fold(tool))}(?![\w-])", statement):
            ok = fold(tool) in source or fold(tool) in skills
            if fold(tool) in {"ms office", "microsoft office"}:
                ok = ok or any(name in source or name in skills for name in OFFICE)
            if not ok:
                problems.append(f"{tool} is not in her files")
    for level in {match.group(0) for match in LEVEL.finditer(text)}:
        if fold(level) not in source:
            problems.append(f"language level {level} is not in the cited lines")
    for name, pattern, evidence in ACTIVITIES:
        if re.search(pattern, statement) and not any(word in source for word in evidence):
            problems.append(f"no cited line shows {name}")
    for word in known.no:
        if fold(word) and fold(word) in statement:
            problems.append(f"she answered no to {word}")
    basic = [name for name, _ in found if name in known.basic]
    if basic and not re.search(r"grundkenntnis|grundlagen|basiswissen", statement):
        problems.append("basic knowledge told as experience: " + ", ".join(basic))
    if EQUIVALENCE.search(text) and not any(EQUIVALENCE.search(line) for _, line in found):
        problems.append("declares an equivalence her files do not state")
    return problems


def trace_all(statements: Iterable[Mapping[str, Any]], known: Sources) -> list[dict[str, Any]]:
    """Each {where, text, from, station?} with ok and why."""
    out = []
    for item in statements:
        why = check(str(item.get("text") or ""), item.get("from") or [], known, station=str(item.get("station") or ""))
        out.append({"where": item.get("where"), "text": item.get("text"), "from": list(item.get("from") or []),
                    "ok": not why, "why": why})
    return out
