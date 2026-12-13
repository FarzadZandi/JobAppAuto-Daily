"""One fact store for the whole setup (Fast Setup, 2026-12-04): ``workspace/facts.yaml``.

Every fact about the person that the setup needs besides the evidence ledger is kept here once: contact data,
languages, the kinds of positions and where, the start date, wishes, the salutation, the work-authorisation wording
and the settings. Each fact says where it came from: an answer of the person, a document (the old CV) or a profile, a
default the person accepted in a list, or an earlier setup. A stored fact is never asked again: the questions of each
step come from ``open_questions``, which leaves out every stored fact, and ``write_files`` fills
``workspace/intake.yaml``, ``Job App Docs/bewerberprofil.yaml``, ``Job App Docs/antworten.yaml`` and ``config.yaml``
from it, so no later stage asks what a document or an earlier stage answered.

A fact read from a document or proposed as a default is the person's only once they confirmed it in a list
(``how: list``) or answered it (``how: answer``); until then ``confirmed`` is empty, ``check`` names it and
``write_files`` leaves it out of the files forms and letters use. A person with the files of an earlier setup starts
from them (``copy_earlier``, ``import_earlier``; Fast Setup step 5): what that setup settled is stored as ``how:
earlier`` and never asked again. Rules and data only: no model, no network.
"""
from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Mapping

import yaml

from .config import APPLICATION_FORMATS

HEADER = ("# One fact store for the whole setup, written by tools/setup_facts.py (guide stages 1, 2 and 11).\n"
          "# A fact stored here is never asked again. confirmed: the date the person answered it or confirmed it in a\n"
          "# list (how: answer, list or earlier); empty: read from a document or proposed, not yet confirmed.\n")
HOWS = ("answer", "list", "document", "earlier", "lookup")
BOX = 4
STUDENT = ("enrolled", "graduating", "exams_done")
FORMAT_CODES = (*APPLICATION_FORMATS, "promotion")


class SetupFactsError(ValueError):
    """A fact or a store that cannot be used; the message says why."""


@dataclass(frozen=True)
class Key:
    """One fact: its label for the person (German, as the lists show it), where it is written and whether a document
    may state it. Targets: "intake:<dotted path>[:type]", "profile:<key>", "answers:<fact>", "config:<key>[:type]";
    types: list, int, bool, coords."""
    name: str
    label: str
    targets: tuple[str, ...] = ()
    document: bool = False
    required: bool = False
    lookup: bool = False    # looked up by Claude from a confirmed fact (coordinates of the home town)


@dataclass(frozen=True)
class Question:
    """A question for the person. It is asked only while its first key is not stored; its answer sets ``keys``."""
    id: str
    step: str
    keys: tuple[str, ...]
    text: str
    options: tuple[str, ...] = ()
    example: str = ""
    multi: bool = False
    when: str = ""      # "student": only when applicant_status is enrolled or graduating
    each: bool = False  # every key is its own fact (a name, an address): asked while one of them is missing

    def triggers(self) -> tuple[str, ...]:
        return self.keys if self.each else self.keys[:1]

    def as_dict(self, store: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """The question for the guide chat; ``asks``: the facts it asks for (never a stored one)."""
        missing = [key for key in self.triggers() if not store or not known(store, key)]
        found = {"id": self.id, "question": self.text, "options": list(self.options), "example": self.example,
                 "multi": self.multi, "keys": [key for key in self.keys if not store or not known(store, key)],
                 "asks": missing}
        if store and self.each and len(missing) < len(self.triggers()):
            found["known"] = {key: _shown(value(store, key)) for key in self.triggers() if key not in missing}
            found["note"] = "ask only for the parts not known: " + ", ".join(missing)
        return found


@dataclass(frozen=True)
class Default:
    """A setting proposed in the settings list (one yes or change for the whole list)."""
    key: str
    value: str


KEYS: tuple[Key, ...] = (
    Key("chat_language", "Sprache im Chat", ("intake:chat_language",), required=True),
    Key("employment_formats", "Stellenarten", ("intake:employment_formats:list", "config:application_formats:formats"), required=True),
    Key("region", "Wo Sie arbeiten möchten", (), required=True),
    Key("region.cities", "Orte", ("intake:region.cities:list",)),
    Key("region.radius_km", "Umkreis in km", ("intake:region.radius_km:int",)),
    Key("region.relocation", "Umzug für eine Stelle", ("intake:region.relocation:bool", "profile:relocation", "answers:relocation")),
    Key("region.remote", "Lieber remote", ("intake:region.remote:bool",)),
    Key("start_date", "Frühester Start", ("intake:start_date", "profile:start_date", "answers:start_date"), required=True),
    Key("wishes", "Was Sie nicht möchten, Stunden, Reisen", ()),
    Key("exclusions.professions", "Berufe, die Sie nicht möchten", ("intake:exclusions.professions:list",)),
    Key("exclusions.industries", "Branchen, die Sie nicht möchten", ("intake:exclusions.industries:list",)),
    Key("exclusions.employers", "Arbeitgeber, die Sie nicht möchten", ("intake:exclusions.employers:list",)),
    Key("constraints.hours", "Stunden", ("intake:constraints.hours",)),
    Key("travel", "Reisebereitschaft", ("intake:constraints.travel", "profile:travel_willingness", "answers:travel_willingness")),
    Key("driving_licence", "Führerschein", ("intake:constraints.driving_licence", "profile:driving_licence", "answers:driving_licence"), document=True),
    Key("preferences", "Bevorzugte Branchen oder Firmengrößen", ("intake:preferences.sectors:list",)),
    Key("hidden", "Was Arbeitgeber nicht sehen sollen", ("intake:hidden",)),
    Key("cv_photo", "Foto im Lebenslauf", ("intake:cv_photo:bool",)),
    Key("salutation", "Anrede", ("profile:salutation",), required=True),
    Key("academic_title", "Akademischer Titel", ("profile:academic_title",), document=True),
    Key("first_name", "Vorname", ("profile:first_name",), document=True, required=True),
    Key("last_name", "Nachname", ("profile:last_name",), document=True, required=True),
    Key("email", "E-Mail", ("profile:email", "config:contact_email"), document=True, required=True),
    Key("phone", "Telefon", ("profile:phone",), document=True, required=True),
    Key("street", "Straße", ("profile:street",), document=True, required=True),
    Key("house_number", "Hausnummer", ("profile:house_number",), document=True, required=True),
    Key("postal_code", "Postleitzahl", ("profile:postal_code",), document=True, required=True),
    Key("city", "Wohnort", ("profile:city", "config:home_city"), document=True, required=True),
    Key("country", "Land", ("profile:country",), document=True, required=True),
    Key("home_coordinates", "Koordinaten des Wohnorts (für Entfernungen)", ("config:home_coordinates:coords",), lookup=True),
    Key("birth_date", "Geburtsdatum", ("profile:birth_date",), document=True),
    Key("birth_place", "Geburtsort", ("profile:birth_place",), document=True),
    Key("nationality", "Staatsangehörigkeit", ("profile:nationality",), document=True),
    Key("linkedin", "LinkedIn", ("intake:profiles.linkedin", "profile:linkedin"), document=True),
    Key("xing", "Xing", ("intake:profiles.xing", "profile:xing"), document=True),
    Key("github", "GitHub", ("intake:profiles.github", "profile:github"), document=True),
    Key("website", "Website", ("profile:website",), document=True),
    Key("languages.de", "Deutsch", ("intake:languages.de", "profile:german_level"), document=True, required=True),
    Key("languages.en", "Englisch", ("intake:languages.en", "profile:english_level"), document=True, required=True),
    Key("languages.others", "Weitere Sprachen", ("intake:languages.others:list", "answers:other_languages"), document=True),
    Key("applicant_status", "Was Sie gerade tun", ("intake:applicant_status", "config:applicant_status"), document=True, required=True),
    Key("graduation_date", "Abschluss (Monat und Jahr)", ("intake:graduation_date", "config:graduation_date"), document=True),
    # Winnability 3: also written to config.yaml as entry, professional, senior or lead (the chance's level).
    Key("seniority", "Berufserfahrung", ("intake:seniority:list", "config:seniority:level"), document=True, required=True),
    Key("work_authorisation", "Arbeitserlaubnis, in Ihren Worten", ("intake:work_authorisation.wording", "profile:work_authorisation_text",
                                                                    "answers:work_authorisation_text")),
    Key("notice_period", "Kündigungsfrist", ("intake:notice_period", "profile:notice_period", "answers:notice_period")),
    Key("salary", "Gehaltsvorstellung", ("profile:salary", "answers:salary")),
    Key("language_statement_de", "Satz zu Ihren Sprachen", ("profile:language_statement_de",)),
)
KEY = {item.name: item for item in KEYS}

LEVELS = ("A2 oder weniger", "B1", "B2", "C1", "C2", "Muttersprache")
QUESTIONS: tuple[Question, ...] = (
    # Sitting 1, the first box: what the documents cannot tell.
    Question("chat_language", "start", ("chat_language",), "Which language should we use in this chat?",
             ("Deutsch", "English", "andere"), "Deutsch"),
    Question("employment_formats", "start", ("employment_formats",), "Which kinds of positions do you want?",
             ("Vollzeit", "Teilzeit", "Ausbildung oder duales Studium", "Werkstudent", "Praktikum",
              "Studentische oder wissenschaftliche Hilfskraft", "Trainee, Volontariat oder Berufseinstieg",
              "Promotion oder Forschung"), "Teilzeit und Vollzeit", multi=True),
    Question("region", "start", ("region", "region.cities", "region.radius_km", "region.relocation", "region.remote"),
             "Where do you want to work?", ("Nur in der Nähe meines Wohnorts", "Überall in Deutschland",
                                            "Am liebsten remote", "anders"), "Nur in der Nähe von Kassel, bis 25 km"),
    Question("start_date", "start", ("start_date",), "From when can you start?",
             ("Sofort", "In einem Monat", "In drei Monaten", "Weiß ich noch nicht"), "ab 1. März 2027"),
    # Facts a CV usually states: asked only when no document states them.
    Question("name", "about", ("first_name", "last_name"), "What are your first and last name?", (), "Jonas Beispiel",
             each=True),
    Question("email", "about", ("email",), "Which e-mail address should employers use?", (), "jonas.beispiel@example.org"),
    Question("phone", "about", ("phone",), "Which phone number should employers use?", (), "+49 151 23456789"),
    Question("address", "about", ("street", "house_number", "postal_code", "city", "country"),
             "What is your address: street, house number, postal code and town?", (), "Lindenweg 3, 34117 Kassel",
             each=True),
    Question("languages.de", "about", ("languages.de",), "How good is your German?", LEVELS, "Muttersprache"),
    Question("languages.en", "about", ("languages.en",), "How good is your English?", LEVELS, "B1, aus der Schule"),
    Question("applicant_status", "about", ("applicant_status",), "What are you doing right now?",
             ("Ich gehe zur Schule oder studiere", "Ich schließe gerade ab", "Alle Prüfungen abgeschlossen, Zeugnis ausstehend", "Abschluss vorhanden, ich suche", "Ich arbeite"),
             "Ich arbeite"),
    Question("graduation_date", "about", ("graduation_date",), "What is your completion date for school, training or studies?", (),
             "Juni 2027", when="student"),
    Question("seniority", "about", ("seniority",), "How much work experience do you have?",
             ("Keine oder bis 2 Jahre", "2 bis 5 Jahre", "mehr als 5 Jahre", "Mit Führungserfahrung (Lead)"),
             "Keine, ich komme gerade von der Schule"),
    # Sitting 1, with the questions one by one: what no document and no default can answer.
    Question("wishes", "more", ("wishes", "exclusions.professions", "exclusions.industries", "exclusions.employers",
                                "constraints.hours", "travel"),
             "Is there work you do not want, or anything about hours or travel?", (),
             "Keine Nachtschichten, höchstens 30 Stunden"),
    Question("salutation", "more", ("salutation",), "How should employers address you?",
             ("Frau", "Herr", "Divers", "nur mit Namen", "Später"), "Frau"),
    Question("work_authorisation", "more", ("work_authorisation",),
             "How should forms say that you may work in Germany, in your own words?", (),
             "Deutsche Staatsangehörigkeit"),
)
QUESTION = {item.id: item for item in QUESTIONS}
STEPS = ("start", "about", "more")

# The settings list: proposals the person sees once and changes where they are wrong (never a silent decision).
DEFAULTS: tuple[Default, ...] = (
    Default("cv_photo", "Nein (empfohlen: Bewerbungsportale lesen den Lebenslauf so am sichersten)"),
    Default("languages.others", "keine weiteren"),
    Default("driving_licence", "nicht angegeben (Formulare lassen das Feld leer)"),
    Default("travel", "nicht angegeben (Formulare lassen das Feld leer)"),
    Default("preferences", "keine Vorliebe"),
    Default("hidden", "nichts"),
    Default("salary", "keine Angabe (solche Fragen in Formularen beantworten Sie selbst)"),
    Default("notice_period", "keine Angabe (solche Fragen in Formularen beantworten Sie selbst)"),
    Default("birth_date", "nicht gespeichert (Formulare lassen das Feld leer)"),
    Default("nationality", "nicht gespeichert (Formulare lassen das Feld leer)"),
    Default("language_statement_de", ""),   # proposed from the languages, see settings_list
)
# The value a default stands for in the files ("" leaves a field to the person).
DEFAULT_MEANS = {"cv_photo": "nein", "languages.others": "", "driving_licence": "", "travel": "", "preferences": "",
                 "hidden": "", "salary": "", "notice_period": "", "birth_date": "", "nationality": ""}
SETTINGS_QUESTION = {"id": "settings", "question": "Are these settings right?", "options": ["Ja", "Ändern"],
                     "example": "Ja"}
LIST_QUESTION = {"id": "about_you", "question": "Is everything about you in this list right?",
                 "options": ["Ja", "Korrektur"], "example": "Korrektur: die Hausnummer ist 5"}


# ------------------------------------------------------------------------------------------------- the store

def empty() -> dict[str, Any]:
    return {"facts": {}}


def load(path: str | Path) -> dict[str, Any]:
    store = Path(path)
    if not store.is_file():
        return empty()
    try:
        data = yaml.safe_load(store.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as error:
        raise SetupFactsError(f"{store} is not valid YAML: {error}") from error
    if not isinstance(data, Mapping) or not isinstance(data.get("facts") or {}, Mapping):
        raise SetupFactsError(f"{store}: the file must hold facts: {{key: {{value, source, confirmed, how}}}}")
    facts = {}
    for name, item in (data.get("facts") or {}).items():
        if name not in KEY:
            raise SetupFactsError(f"{store}: unknown fact {name!r} (tools/setup_facts.py keys lists them)")
        if not isinstance(item, Mapping) or "value" not in item:
            raise SetupFactsError(f"{store}: fact {name} needs value, source, confirmed and how")
        facts[name] = {"value": item.get("value"), "source": str(item.get("source") or ""),
                       "confirmed": str(item.get("confirmed") or ""), "how": str(item.get("how") or "document"),
                       **({"en": str(item["en"])} if item.get("en") else {})}
    return {"facts": facts}


def save(path: str | Path, store: Mapping[str, Any]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    body = yaml.safe_dump({"facts": dict(store.get("facts") or {})}, allow_unicode=True, sort_keys=False, width=1000)
    target.write_text(HEADER + body, encoding="utf-8")


def known(store: Mapping[str, Any], key: str) -> bool:
    return key in (store.get("facts") or {})


def value(store: Mapping[str, Any], key: str, default: Any = "") -> Any:
    item = (store.get("facts") or {}).get(key)
    return item["value"] if item else default


def store_how(store: Mapping[str, Any], key: str) -> str:
    """How a fact came into the store: answer, list, document, earlier or lookup ("" when it is not stored)."""
    item = (store.get("facts") or {}).get(key)
    return str(item.get("how") or "") if item else ""


def confirmed(store: Mapping[str, Any], key: str) -> bool:
    item = (store.get("facts") or {}).get(key)
    return bool(item and item.get("confirmed"))


def add(store: dict[str, Any], facts: Mapping[str, Any], *, how: str, source: str = "", day: str = "",
        english: Mapping[str, str] | None = None) -> list[str]:
    """Store facts; return notes for the guide chat. ``how``: answer (the person said it: confirmed today), list (the
    person accepted it in a list: confirmed today), document (read from a document or profile, or proposed: not
    confirmed until the list), earlier (from the files of an earlier setup: confirmed as they were), lookup (looked
    up by Claude from a confirmed fact, such as the coordinates of the home town: no fact about the person)."""
    if how not in HOWS:
        raise SetupFactsError(f"how must be one of {', '.join(HOWS)}")
    if how == "lookup" and any(not KEY[name].lookup for name in facts if name in KEY):
        raise SetupFactsError("only " + ", ".join(key.name for key in KEYS if key.lookup) + " may be looked up; "
                              "a fact about the person is their answer or comes from a document")
    today = day or date.today().isoformat()
    notes: list[str] = []
    facts_now = store.setdefault("facts", {})
    for name, given in facts.items():
        if name not in KEY:
            raise SetupFactsError(f"unknown fact {name!r}; tools/setup_facts.py keys lists them")
        old = facts_now.get(name)
        if how == "document" and old and old.get("confirmed"):
            if str(old["value"]) != str(given):
                notes.append(f"{name}: kept the person's {old['value']!r}; the document says {given!r} (ask only if it matters)")
            continue
        entry = {"value": given, "source": source or {"answer": f"Antwort der Person, {today}",
                                                      "list": f"Liste, von der Person bestätigt, {today}",
                                                      "lookup": f"nachgeschlagen, {today}"}.get(how, ""),
                 "confirmed": today if how in ("answer", "list", "lookup") else "", "how": how}
        if how == "earlier":
            entry["confirmed"] = str(day or today)
        if english and english.get(name):
            entry["en"] = str(english[name])
        if old and how in ("answer", "list") and str(old["value"]) != str(given):
            notes.append(f"{name}: {old['value']!r} replaced by the person's {given!r}")
        facts_now[name] = entry
    if how == "answer":
        # An answer settles every fact its question named: what the person did not mention stays empty (forms leave
        # it to them) and is not asked again, not even as a proposal in the settings list.
        for question in QUESTIONS:
            if question.keys[0] in facts and not question.each:
                for name in question.keys[1:]:
                    if name not in facts_now:
                        facts_now[name] = {"value": "", "source": f"Antwort der Person auf: {question.text}",
                                           "confirmed": today, "how": "answer"}
    return notes


# ------------------------------------------------------------------------------------------------- questions

def _applies(question: Question, store: Mapping[str, Any]) -> bool:
    if question.when == "student":
        return str(value(store, "applicant_status")) in STUDENT
    return True


def open_questions(store: Mapping[str, Any], step: str) -> list[dict[str, Any]]:
    """The questions of ``step`` still to ask: never one whose first fact is stored (an answer, a document, a profile,
    an accepted default or an earlier setup)."""
    if step not in STEPS:
        raise SetupFactsError(f"step must be one of {', '.join(STEPS)}")
    return [question.as_dict(store) for question in QUESTIONS
            if question.step == step and any(not known(store, key) for key in question.triggers())
            and _applies(question, store)]


def boxes(questions: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    return [questions[start:start + BOX] for start in range(0, len(questions), BOX)]


def language_statement(store: Mapping[str, Any]) -> str:
    """A proposed sentence about German and English (the person approves or changes it in the settings list)."""
    german, english = str(value(store, "languages.de")), str(value(store, "languages.en"))
    if not german:
        return ""
    if german.casefold().startswith("mutter"):
        first = "Deutsch ist meine Muttersprache"
    else:
        first = f"Deutsch spreche ich auf dem Niveau {german}"
    if english and not english.casefold().startswith(("a2", "keine")):
        level = "als Muttersprache" if english.casefold().startswith("mutter") else f"auf dem Niveau {english}"
        return f"{first}, Englisch spreche ich {level}."
    return f"{first}."


def settings_list(store: Mapping[str, Any]) -> list[dict[str, str]]:
    """The settings the person has not answered yet, each with its proposal."""
    found = []
    for item in DEFAULTS:
        if known(store, item.key):
            continue
        proposal = language_statement(store) if item.key == "language_statement_de" else item.value
        if item.key == "language_statement_de" and not proposal:
            continue
        found.append({"key": item.key, "label": KEY[item.key].label, "value": proposal})
    return found


def accept_settings(store: dict[str, Any], changes: Mapping[str, str] | None = None, *, day: str = "") -> list[str]:
    """The person said yes to the settings list (``changes``: what they changed): every proposal is stored as
    confirmed in the list, a change as their answer."""
    changes = dict(changes or {})
    listed = settings_list(store)
    unknown = sorted(set(changes) - {item["key"] for item in listed} - set(KEY))
    if unknown:
        raise SetupFactsError(f"not a setting: {', '.join(unknown)}")
    notes = []
    for item in listed:
        if item["key"] in changes:
            notes += add(store, {item["key"]: changes.pop(item["key"])}, how="answer", day=day)
        else:
            meant = DEFAULT_MEANS.get(item["key"], item["value"])
            notes += add(store, {item["key"]: meant}, how="list", day=day)
    for key, given in changes.items():
        notes += add(store, {key: given}, how="answer", day=day)
    return notes


PLAIN = {"applicant_status": {"enrolled": "Sie studieren oder gehen zur Schule", "graduating": "Sie schließen gerade ab", "exams_done": "Alle Prüfungen abgeschlossen, Zeugnis ausstehend",
                                "graduated": "Abschluss vorhanden, Sie suchen", "professional": "Sie arbeiten"},
         "seniority": {"berufseinstieg": "keine oder bis 2 Jahre", "professional": "2 bis 5 Jahre", "senior": "mehr als 5 Jahre",
                       "lead": "mit Führungserfahrung"}}


def shown(name: str, given: Any) -> str:
    """A fact in plain words for the person (codes such as "professional" become words)."""
    text = _shown(given)
    return PLAIN.get(name, {}).get(text.casefold(), text)


def to_confirm(store: Mapping[str, Any]) -> list[dict[str, str]]:
    """Facts read from documents or profiles that the person has not confirmed yet (shown once, in the list)."""
    return [{"key": name, "label": KEY[name].label, "value": shown(name, item["value"]), "source": item["source"]}
            for name, item in (store.get("facts") or {}).items() if not item.get("confirmed")]


def confirm(store: dict[str, Any], *, except_keys: Iterable[str] = (), day: str = "") -> int:
    """The person read the list and said it is right (apart from ``except_keys``, which Claude settles with them)."""
    skip = set(except_keys)
    today = day or date.today().isoformat()
    count = 0
    for name, item in (store.get("facts") or {}).items():
        if not item.get("confirmed") and name not in skip:
            item["confirmed"], item["how"] = today, "list"
            count += 1
    return count


# Setup for anyone (2026-12-11): facts a CV seldom states. Each is asked once as a short question; a person who does not
# know yet (or skips it) is not stopped: the fact stays empty, forms leave its field to them, and the checks name it
# as an open point instead of a problem.
OPEN_POINT_KEYS = ("start_date", "salutation")
UNKNOWN = re.compile(r"^(?:weiss ich (?:noch )?nicht|weiß ich (?:noch )?nicht|noch offen|offen|spaeter|später|"
                     r"unbekannt|keine angabe|don'?t know(?: yet)?|later|not sure)\.?$", re.IGNORECASE)


def open_points(store: Mapping[str, Any]) -> list[dict[str, str]]:
    """The facts of OPEN_POINT_KEYS that are not known: never asked, skipped, or answered with "Weiß ich noch nicht".
    They never stop a check; forms leave their fields to the person until they tell the setup chat."""
    found = []
    for name in OPEN_POINT_KEYS:
        given = str(value(store, name) or "").strip()
        if not known(store, name) or not given or UNKNOWN.match(given):
            if name == "salutation" and known(store, name) and given.casefold().startswith(("nur mit", "keine")):
                continue  # "nur mit Namen" is the person's answer: no Herr or Frau, nothing open
            asked = "not asked yet" if not known(store, name) else "not known yet"
            found.append({"key": name, "label": KEY[name].label, "state": asked,
                          "todo": f"forms leave {KEY[name].label} to you; tell the setup chat when you know it"})
    return found


def check(store: Mapping[str, Any]) -> list[str]:
    """Problems that keep the setup from writing the files: a required fact missing or not confirmed. A fact of
    OPEN_POINT_KEYS is never a problem: ``open_points`` names it."""
    problems = []
    for item in KEYS:
        needed = item.required or (item.name == "graduation_date" and str(value(store, "applicant_status")) in STUDENT)
        if needed and item.name not in OPEN_POINT_KEYS and not known(store, item.name):
            problems.append(f"{item.name} ({item.label}) is missing: ask it with setup_facts.py ask")
    for name, item in (store.get("facts") or {}).items():
        if not item.get("confirmed"):
            problems.append(f"{name} ({KEY[name].label}) is not confirmed yet: show it in the list")
    return problems


def _shown(given: Any) -> str:
    if isinstance(given, (list, tuple)):
        return ", ".join(str(part) for part in given)
    return str(given)


# ------------------------------------------------------------------------------------------------- the files

_YES = {"ja", "yes", "true", "1", "y", "j"}
_NO = {"nein", "no", "false", "0", "n", ""}


def _as_bool(given: Any) -> bool:
    if isinstance(given, bool):
        return given
    text = str(given).strip().casefold()
    if text in _YES or text.startswith(("ja", "yes")):
        return True
    return False


def _yes_no(given: Any) -> bool | None:
    """True or False only for a clear yes or no of the person; None when they did not say (Setup for anyone,
    2026-12-11: an unanswered yes-or-no fact is never written as "Nein")."""
    if isinstance(given, bool):
        return given
    text = str(given if given is not None else "").strip().casefold()
    if not text:
        return None
    if text in _YES or text.startswith(("ja", "yes")):
        return True
    if text in (_NO - {""}) or text.startswith(("nein", "no ", "kein")):
        return False
    return None


def _as_list(given: Any) -> list[str]:
    if isinstance(given, (list, tuple)):
        return [str(part).strip() for part in given if str(part).strip()]
    text = str(given or "").strip()
    if not text or text.casefold() in {"keine", "keine weiteren", "nichts", "none", "-"}:
        return []
    return [part.strip() for part in re.split(r"\s*[,;]\s*", text) if part.strip()]


def _as_int(given: Any) -> int:
    match = re.search(r"\d+", str(given or ""))
    return int(match.group(0)) if match else 0


def _as_coords(given: Any) -> list[float]:
    if isinstance(given, (list, tuple)):
        return [float(part) for part in given][:2]
    found = re.findall(r"-?\d+(?:\.\d+)?", str(given or ""))
    return [float(found[0]), float(found[1])] if len(found) >= 2 else []


def _as_formats(given: Any) -> list[str]:
    """Format codes for config.yaml in the queue's order; promotion is scored through industry_phd (guide stage 11)."""
    codes = [part.casefold() for part in _as_list(given)]
    chosen = [code for code in APPLICATION_FORMATS if code in codes]
    if not chosen and "promotion" in codes:
        chosen = ["vollzeit"]
    return chosen


def _as_level(value: Any) -> str:
    """The experience level for config.yaml's ``seniority``: entry, professional, senior or lead; "" when the answer
    names none (the app then derives the level from the CV data)."""
    from .chance import SENIORITY, _seniority
    level = _seniority(value)
    return "" if level is None else SENIORITY[level]


CONVERT = {"list": _as_list, "int": _as_int, "bool": _as_bool, "coords": _as_coords, "formats": _as_formats,
           "level": _as_level}


def _set_dotted(data: dict, path: str, given: Any) -> None:
    parts = path.split(".")
    for part in parts[:-1]:
        if not isinstance(data.get(part), dict):
            data[part] = {}
        data = data[part]
    data[parts[-1]] = given


def _is_bool(name: str) -> bool:
    return any(target.endswith(":bool") for target in KEY[name].targets)


def _targets(store: Mapping[str, Any], kind: str) -> list[tuple[str, Any, Mapping[str, Any]]]:
    """(path, converted value, fact) of every fact written to ``kind`` (intake, profile, answers, config): only
    confirmed facts go into the files employers' forms and letters use; the intake, the setup's own working file,
    also gets what a document says before the person confirmed it (the comparison of stage 2 needs the CV's
    languages). A yes or no fact is "Ja" or "Nein" in the profile and the answer bank (English "Yes" or "No")."""
    found = []
    for name, item in (store.get("facts") or {}).items():
        if not item.get("confirmed") and kind != "intake":
            continue
        for target in KEY[name].targets:
            where, _, rest = target.partition(":")
            if where != kind:
                continue
            path, _, typ = rest.partition(":")
            given = item["value"]
            if typ == "bool" and _yes_no(given) is None:
                continue  # the person did not say: the intake keeps its default, nothing is written as "no"
            if typ:
                given = CONVERT[typ](given)
                if name == "languages.others":  # "Türkisch: Muttersprache" -> "Türkisch Muttersprache"
                    given = [" ".join(part.replace(":", " ").split()) for part in given]
            elif _is_bool(name):
                yes = _yes_no(given)
                if yes is None:  # not said: empty in the profile and the answer bank, asked later (a form holds it)
                    given, item = "", {**item, "en": ""}
                else:
                    given, item = ("Ja" if yes else "Nein"), {**item, "en": "Yes" if yes else "No"}
            else:
                given = "" if given is None else str(given)
                if name == "salutation" and given.casefold().startswith(("nur mit", "keine")):
                    given = ""
                if name in OPEN_POINT_KEYS and UNKNOWN.match(given.strip()):
                    given = ""  # "Weiß ich noch nicht": an open point, never written as a value
            found.append((path, given, item))
    return found


def _merge(base: dict, extra: Mapping) -> dict:
    for key, given in extra.items():
        if isinstance(given, Mapping) and isinstance(base.get(key), dict):
            _merge(base[key], given)
        else:
            base[key] = given
    return base


def write_intake(store: Mapping[str, Any], path: str | Path, *, template: str | Path | None = None) -> int:
    """The intake: the template's fields, what the file holds already (the profile links of stage 1), the facts."""
    target = Path(path)
    data = (yaml.safe_load(Path(template).read_text(encoding="utf-8")) or {}) if template and Path(template).is_file() else {}
    if target.is_file():
        _merge(data, yaml.safe_load(target.read_text(encoding="utf-8")) or {})
    count = 0
    for dotted, given, item in _targets(store, "intake"):
        if dotted == "seniority" and given and not isinstance(given, list):
            given = [given]
        _set_dotted(data, dotted, given)
        count += 1
    if confirmed(store, "work_authorisation"):
        _set_dotted(data, "work_authorisation.verified", True)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=1000), encoding="utf-8")
    return count


def links_from_intake(store: dict[str, Any], intake: str | Path) -> list[str]:
    """The profile links the person pasted in stage 1 (tools/profiles.py links writes them into the intake): their
    answers, so they are never asked again and go into the profile."""
    data = yaml.safe_load(Path(intake).read_text(encoding="utf-8")) or {}
    links = {kind: str(link) for kind, link in (data.get("profiles") or {}).items()
             if kind in ("linkedin", "xing", "github") and str(link or "").strip() and not known(store, kind)}
    return add(store, links, how="answer", source="Antwort der Person (Profil-Links)") if links else []


def write_profile(store: Mapping[str, Any], path: str | Path) -> int:
    from .autofill import PROFILE_TEMPLATE
    target = Path(path)
    data = yaml.safe_load(target.read_text(encoding="utf-8")) if target.is_file() else None
    if not isinstance(data, dict):
        # A new profile has every field of the template, all empty: a value comes only from a fact of the store with
        # its source (Setup for anyone, 2026-12-11; the template's own example values are no facts about the person).
        data = {key: "" for key in (yaml.safe_load(PROFILE_TEMPLATE) or {})}
    count = 0
    for key, given, _ in _targets(store, "profile"):
        data[key] = given
        count += 1
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("# Applicant profile, written by tools/setup_facts.py from workspace/facts.yaml (guide stage 11).\n"
                      + yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=1000), encoding="utf-8")
    return count


def unsourced(store: Mapping[str, Any], profile: Mapping[str, Any]) -> list[str]:
    """Profile values no confirmed fact of the store gives (Setup for anyone, 2026-12-11): each value needs a source
    line, a document or an answer of the person; one without stays empty and is asked later."""
    def plain(value: Any) -> str:
        text = ", ".join(map(str, value)) if isinstance(value, (list, tuple)) else str(value or "")
        return " ".join(text.split()).casefold()

    # A value is sourced when a confirmed fact with its source gives this very value: a fact settled as "not said"
    # (relocation never mentioned) is a source for an empty field, never for a "Nein" an older setup wrote.
    sourced: dict[str, set[str]] = {}
    for key, given, item in _targets(store, "profile"):
        if str(item.get("source") or "").strip() and plain(given):
            sourced.setdefault(key, set()).add(plain(given))
    return [f"{key}: {str(given)!r} has no source (no document line and no answer)"
            for key, given in profile.items() if plain(given) and plain(given) not in sourced.get(key, set())
            and key not in {"disability"}]


def write_answers(store: Mapping[str, Any], path: str | Path, *, example: str | Path | None = None) -> int:
    target = Path(path)
    data = yaml.safe_load(target.read_text(encoding="utf-8")) if target.is_file() else None
    if not isinstance(data, dict):
        data = (yaml.safe_load(Path(example).read_text(encoding="utf-8")) if example and Path(example).is_file() else None) or {}
    facts = data.get("facts")
    if not isinstance(facts, dict):
        facts = data["facts"] = {}
    count = 0
    for key, given, item in _targets(store, "answers"):
        if isinstance(given, list):
            given = ", ".join(given)
        facts[key] = {"de": given, "en": str(item.get("en") or given)}
        count += 1
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=1000), encoding="utf-8")
    return count


def write_config(store: Mapping[str, Any], path: str | Path, *, example: str | Path | None = None) -> int:
    """Set the person's values in config.yaml line by line, keeping every comment and every other setting."""
    target = Path(path)
    if target.is_file():
        text = target.read_text(encoding="utf-8")
    elif example and Path(example).is_file():
        text = Path(example).read_text(encoding="utf-8")
    else:
        text = ""
    text = text.replace("\r\n", "\n")
    count = 0
    for key, given, _ in _targets(store, "config"):
        line = f"{key}: {json.dumps(given, ensure_ascii=False)}"
        pattern = re.compile(rf"^{re.escape(key)}:.*$", re.M)
        text = pattern.sub(lambda _: line, text, count=1) if pattern.search(text) else text.rstrip("\n") + f"\n{line}\n"
        count += 1
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return count


def write_files(store: Mapping[str, Any], *, root: str | Path, intake: str | Path | None = None,
                profile: str | Path | None = None, answers: str | Path | None = None,
                config: str | Path | None = None) -> dict[str, int]:
    """Write the confirmed facts into the files given (paths relative to ``root`` unless absolute)."""
    base = Path(root)

    def where(path):
        return Path(path) if Path(path).is_absolute() else base / path

    written = {}
    if intake and where(intake).is_file():
        links_from_intake(store, where(intake))
    if intake:
        written[str(intake)] = write_intake(store, where(intake), template=base / "templates" / "intake.template.yaml")
    if profile:
        written[str(profile)] = write_profile(store, where(profile))
    if answers:
        written[str(answers)] = write_answers(store, where(answers), example=base / "answers.example.yaml")
    if config:
        written[str(config)] = write_config(store, where(config), example=base / "config.example.yaml")
    return written


# ------------------------------------------------------------------------------------------------- an earlier setup

# The person's own files of a setup: everything Claude and the person made, never the package's files. STATE.md is not
# copied: the new version writes its own (the earlier one stays in the earlier folder).
PERSON_FILES = ("workspace", "Job App Docs", "Bewerbungen", "config.yaml", "keywords.json", "companies.yaml", "urls.txt")
NOT_COPIED = ("workspace/STATE.md",)
PLACEHOLDERS = ("replace-with", "needs_confirmation")


def copy_earlier(earlier: str | Path, root: str | Path) -> list[str]:
    """Copy the person's files of an earlier setup that ``root`` lacks; a file that exists is never overwritten. Its
    folders come along even when empty (an empty ``Job App Docs/Attachements`` is the setup of a person without
    attachments, and the app expects the folder)."""
    source, target = Path(earlier).resolve(), Path(root).resolve()
    if source == target:
        return []
    copied = []
    for name in PERSON_FILES:
        start = source / name
        if start.is_dir():
            for folder in [start, *sorted(path for path in start.rglob("*") if path.is_dir())]:
                if "__pycache__" not in folder.relative_to(source).parts:
                    (target / folder.relative_to(source)).mkdir(parents=True, exist_ok=True)
        paths = [start] if start.is_file() else sorted(path for path in start.rglob("*") if path.is_file()) if start.is_dir() else []
        for path in paths:
            relative = path.relative_to(source).as_posix()
            if relative in NOT_COPIED or "__pycache__" in relative.split("/"):
                continue
            destination = target / relative
            if destination.exists():
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, destination)
            copied.append(relative)
    return copied


def _yaml(path: Path) -> Any:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8")) if path.is_file() else None
    except yaml.YAMLError:
        return None


def _dig(data: Any, dotted: str) -> tuple[bool, Any]:
    for part in dotted.split("."):
        if not isinstance(data, Mapping) or part not in data:
            return False, None
        data = data[part]
    return True, data


def _as_text(given: Any, typ: str = "") -> str:
    if isinstance(given, bool):
        return "Ja" if given else "Nein"
    if isinstance(given, (list, tuple)):
        return ", ".join(str(part).strip() for part in given if str(part).strip())
    if typ == "int" and str(given).strip() in ("0", ""):
        return ""
    return "" if given is None else str(given).strip()


def _ordered(item: Key) -> list[str]:
    """Where an earlier fact is read first: a fact a document states from the files written from confirmed facts
    (profile, answer bank, config.yaml), the person's own answers from the intake."""
    intake_first = not item.document
    return sorted(item.targets, key=lambda target: target.startswith("intake:") != intake_first)


def import_earlier(store: dict[str, Any], earlier: str | Path, *, day: str = "") -> dict[str, list[str]]:
    """Take the facts of an earlier setup into the store; a stored fact is never replaced. From its own
    ``workspace/facts.yaml`` every fact comes as it was. Otherwise from the files it wrote: the profile, the answer bank
    and config.yaml hold confirmed facts only (how: earlier); the intake holds the person's answers of stage 1 (how:
    earlier) and what a document said (how: earlier once the earlier profile was written, which comes after the list of
    stage 2; before that how: document, shown in the list once). An empty field counts as settled only where the
    earlier setup asked about it: in the files written from confirmed facts, and in the intake for the person's own
    answers. Returns the keys per how ("earlier", "document") and the keys still missing ("missing")."""
    base = Path(earlier)
    today = day or date.today().isoformat()
    facts_now = store.setdefault("facts", {})
    found: dict[str, list[str]] = {"earlier": [], "document": [], "missing": []}
    own = base / "workspace" / "facts.yaml"
    if own.is_file():
        for name, item in load(own)["facts"].items():
            if name not in facts_now:
                facts_now[name] = dict(item)
                found["earlier" if item.get("confirmed") else "document"].append(name)
    profile = _yaml(base / "Job App Docs" / "bewerberprofil.yaml") or {}
    answers = (_yaml(base / "Job App Docs" / "antworten.yaml") or {}).get("facts") or {}
    files = {"intake": _yaml(base / "workspace" / "intake.yaml") or {}, "profile": profile if isinstance(profile, Mapping) else {},
             "answers": answers if isinstance(answers, Mapping) else {}, "config": _yaml(base / "config.yaml") or {}}
    listed = bool(str(files["profile"].get("first_name") or "").strip())
    answered = bool(_as_text(_dig(files["intake"], "employment_formats")[1]))
    source = f"frühere Einrichtung ({base.name or base.resolve().name})"

    def put(name: str, given: str, how: str, english: str = "") -> None:
        entry = {"value": given, "source": source, "confirmed": today if how == "earlier" else "", "how": how}
        if english and english != given:
            entry["en"] = english
        facts_now[name] = entry
        found[how].append(name)

    for item in KEYS:
        if item.name in facts_now:
            continue
        settled_empty = False
        hit = None
        for target in _ordered(item):
            where, _, rest = target.partition(":")
            path, _, typ = rest.partition(":")
            data = files.get(where) or {}
            present, raw = _dig(data, path) if where in ("intake", "config") else (path in data, data.get(path))
            if not present:
                continue
            english = ""
            if where == "answers" and isinstance(raw, Mapping):
                raw, english = raw.get("de"), str(raw.get("en") or "")
            if typ == "coords" and isinstance(raw, (list, tuple)):
                text = ", ".join(str(part) for part in raw)
            else:
                text = _as_text(raw, typ)
            if any(mark in text for mark in PLACEHOLDERS):
                continue
            if text:
                own_answer = where == "intake" and not item.document
                hit = (text, "earlier" if where != "intake" or own_answer or listed else "document", english)
                break
            if (where != "intake" and listed) or (where == "intake" and answered and not item.document):
                settled_empty = True
        if hit:
            put(item.name, hit[0], hit[1], hit[2])
        elif settled_empty:
            put(item.name, "", "earlier")
    # The two questions of stage 1 whose first fact no file holds: where and what the person does not want.
    intake = files["intake"]
    if answered and "region" not in facts_now:
        cities = _as_text(_dig(intake, "region.cities")[1])
        radius = _as_text(_dig(intake, "region.radius_km")[1], "int")
        remote = _dig(intake, "region.remote")[1] is True
        put("region", ", ".join(part for part in (cities or ("überall in Deutschland" if not remote else "remote"),
                                                    f"bis {radius} km" if radius else "") if part), "earlier")
    if answered and "wishes" not in facts_now:
        parts = [_as_text(_dig(intake, path)[1]) for path in ("exclusions.professions", "exclusions.industries",
                                                               "exclusions.employers", "constraints.hours", "constraints.travel")]
        put("wishes", "; ".join(part for part in parts if part) or "nichts", "earlier")
    found["missing"] = [item.name for item in KEYS if item.required and item.name not in facts_now]
    return found
