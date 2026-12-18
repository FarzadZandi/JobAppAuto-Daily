"""Every question an application form asks (HQ 14 Dec afternoon, Farzad's priority C).

The form session (Claude in Chrome, .claude/skills/jobappauto-form) answers each question beyond name, contact and
uploads from these sources, and lists every question it saw in form_result.json ("questions": label, kind, required,
answer, source, status "answered" or "waiting" with the reason):
- her data (``person``: salary, earliest start, notice period, work permit, language levels, relocation, travel,
  driving licence, "how did you hear of us" = the job's real source);
- the two free-text answers writer B wrote for this job from her files and the ad (answers.json, checked like a
  letter paragraph: "Warum möchten Sie bei uns arbeiten?", "Was qualifiziert Sie?");
- answers given before to the same question (out/form_answers.json, with their source), so she checks each once.
A dropdown or yes/no question gets the option that is true for her; without a true option the question waits for
her with the reason. No required question is left empty without a reason.

This module keeps the answer bank, names the kind of a question, and counts the questions of past form results.
"""
from __future__ import annotations

import json
import re
import time
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterable, Mapping

BANK = "form_answers.json"
KINDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("salary", re.compile(r"gehalt|verg(?:ü|ue)tung|salary|einkommen|jahresbrutto", re.I)),
    ("start", re.compile(r"eintritt|fr(?:ü|ue)hest|starttermin|verf(?:ü|ue)gbar|ab wann|start date|available", re.I)),
    ("notice", re.compile(r"k(?:ü|ue)ndigungsfrist|notice period", re.I)),
    ("work_permit", re.compile(r"arbeitserlaubnis|aufenthalt|arbeitsgenehmigung|work permit|visa|visum|"
                               r"berechtigt.*arbeiten", re.I)),
    ("language", re.compile(r"deutsch|englisch|sprach|german|english|language", re.I)),
    ("relocation", re.compile(r"umzug|umzugsbereit|relocat", re.I)),
    ("travel", re.compile(r"reisebereit|reisen|travel", re.I)),
    ("licence", re.compile(r"f(?:ü|ue)hrerschein|driving|driver", re.I)),
    ("source", re.compile(r"aufmerksam|erfahren|quelle|wie haben sie|where did you hear|how did you hear|"
                          r"source", re.I)),
    ("why", re.compile(r"warum|weshalb|wieso|motivation|why do you|why would you", re.I)),
    ("qualification", re.compile(r"qualifiziert|eignung|was bringen sie|qualif|why are you a good", re.I)),
    ("hours", re.compile(r"wochenstunden|arbeitszeit|vollzeit|teilzeit|hours", re.I)),
)
PERSON_KEYS = {"salary": "salary", "start": "start_date", "notice": "notice_period", "work_permit": "work_authorisation_text",
               "relocation": "relocation", "travel": "travel_willingness", "licence": "driving_licence", "source": "source"}


def kind_of(label: object) -> str:
    text = str(label or "")
    return next((name for name, pattern in KINDS if pattern.search(text)), "other")


def key(label: object) -> str:
    """The bank's key of a question: lower case, letters and digits only, the asterisk of required fields dropped."""
    return " ".join(re.findall(r"[a-zäöüß0-9]+", str(label or "").casefold()))


def bank_path(folder: Path) -> Path:
    return Path(folder) / "out" / BANK


def load_bank(folder: Path) -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(bank_path(folder).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def known(folder: Path, limit: int = 40) -> list[dict[str, Any]]:
    """Answers given before (not free text written for one job), newest first, for the form session."""
    rows = [{"question": item.get("question"), "answer": item.get("answer"), "source": item.get("source")}
            for item in sorted(load_bank(folder).values(), key=lambda item: str(item.get("at") or ""), reverse=True)
            if item.get("answer") and item.get("kind") not in {"why", "qualification", "other_free"}]
    return rows[:limit]


def remember(folder: Path, application_id: str, questions: Iterable[Mapping[str, Any]]) -> int:
    """Each answered question with its source, for the same question later; returns the number stored."""
    bank = load_bank(folder)
    stored = 0
    for item in questions:
        if not isinstance(item, Mapping) or not answered(item):
            continue
        label = str(item.get("label") or "")
        kind = str(item.get("kind") or kind_of(label))
        if kind in {"why", "qualification"} or str(item.get("source") or "").startswith("free_text"):
            continue          # written for one job: never reused for another
        bank[key(label)] = {"question": label, "kind": kind, "answer": str(item.get("answer"))[:300],
                            "source": str(item.get("source") or "")[:120], "job": application_id,
                            "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        stored += 1
    if stored:
        path = bank_path(folder)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(bank, ensure_ascii=False, indent=1), encoding="utf-8")
    return stored


SOURCES = ("person.", "answers.", "free_text", "letter_text")
NOT_QUESTIONS = re.compile(r"\b(vorname|nachname|name|e-?mail|telefon(?:nummer)?|rufnummer|"
                           r"(?:l(?:ä|ae)nder)?vorwahl|phone|mobil(?:nummer|telefon)?|handy(?:nummer)?|stra(?:ß|ss)e|adresse|anschrift|plz|"
                           r"postleitzahl|ort|stadt|wohnort|land|anrede|titel|lebenslauf|anschreiben|anlage\w*|"
                           r"datei\w*|upload\w*|dokument\w*|zeugnis\w*|cv|resume)\b", re.I)


def answered(item: Mapping[str, Any]) -> bool:
    """HQ review P1.7: a question counts as answered only with a non-empty answer and a named source."""
    source = str(item.get("source") or "").strip()
    return str(item.get("status") or "") == "answered" and bool(str(item.get("answer") or "").strip()) \
        and any(source.startswith(prefix) for prefix in SOURCES)


def check_record(result: dict[str, Any]) -> list[str]:
    """Before a form is listed as ready: every required control the session read again at the end
    (``required_seen``, later steps and fields that appeared after an earlier answer included) has an answer record
    with an answer and a source. Downgrades a question marked answered without them, adds a waiting record for each
    required control without one and names it in fields_open, so the job goes to FOR HER with the field named.
    Returns the labels that are open."""
    questions = [item for item in result.get("questions") or [] if isinstance(item, dict)]
    for item in questions:
        if str(item.get("status") or "") == "answered" and not answered(item):
            item["status"] = "waiting"
            item["why"] = "marked answered without " + ("an answer" if not str(item.get("answer") or "").strip()
                                                         else "a named source")
    done = {key(str(item.get("label") or "")) for item in questions if answered(item)}
    open_labels = [str(item.get("label")) for item in questions if item.get("required") and not answered(item)]
    for label in result.get("required_seen") or []:
        label = str(label or "").strip()
        if not label or NOT_QUESTIONS.search(label) or key(label) in done or label in open_labels:
            continue
        questions.append({"label": label, "required": True, "status": "waiting", "answer": "", "source": "",
                          "why": "a required field on the page has no answer record"})
        open_labels.append(label)
    result["questions"] = questions
    if open_labels:
        result["fields_open"] = list(dict.fromkeys([*(result.get("fields_open") or []), *open_labels]))
    return open_labels


def _norm(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip().casefold()


def _source_values(source: str, entry: Mapping[str, Any]) -> list[str] | None:
    """The values a named source allows; None when the source cannot be checked here (a choice of the session)."""
    person = entry.get("person") or {}
    answers = entry.get("answers") or {}
    if source.startswith("person."):
        field = source[len("person."):].split(".", 1)[0].split("[", 1)[0]
        if field == "languages":
            return [f"{item.get('language')} {item.get('level')}" for item in person.get("languages") or []
                    if isinstance(item, Mapping)] + [str(item.get("language")) for item in person.get("languages") or []
                                                     if isinstance(item, Mapping)]
        value = person.get(field)
        return [] if value in (None, "") else [str(value)]
    if source.startswith("answers.free_text"):
        key_ = source[len("answers.free_text"):].lstrip(".")
        free = answers.get("free_text") or {}
        return [str(value) for name, value in free.items() if not key_ or name == key_]
    if source.startswith("answers.confirmed_experience"):
        key = source.removeprefix("answers.confirmed_experience").lstrip(".")
        fact = (answers.get("confirmed_experience") or {}).get(key) or {}
        return [str(fact["statement"])] if fact.get("statement") else []
    if source.startswith("answers.known"):
        return [str(item.get("answer")) for item in answers.get("known") or [] if isinstance(item, Mapping)]
    if source.startswith("letter_text"):
        return [str(entry.get("letter_text") or "")]
    return None


NUMBER = re.compile(r"(?<![\w.,])[+-]?(?:\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?)(?![\w.,])")
LEVEL = re.compile(r"\b(?:[abc][12]|muttersprache|native(?: speaker)?)\b")
BOOLEAN_FIELDS = {"work_permit", "relocation", "travel", "licence"}
CLEAR_BOOLEAN_QUESTIONS = {
    "work_permit": r"arbeitserlaubnis|arbeitsgenehmigung|work permit|authori[sz]ed to work|berechtigt.*arbeiten",
    "relocation": r"umzugsbereit|umzugsbereitschaft|bereit.*umzuziehen|willing to relocate",
    "travel": r"reisebereit|reisebereitschaft|bereit.*zu reisen|willing to travel",
    "licence": r"f(?:ü|ue)hrerschein|driving licen[cs]e|driver.s licen[cs]e",
}


def _boolean(text: str, kind: str) -> bool | None:
    if re.match(r"^(?:nein|no)\b", text) or re.search(r"\b(?:keine[rnms]?|nicht|not|without)\b", text):
        return False
    if re.match(r"^(?:ja|yes)\b", text):
        return True
    positive = {
        "work_permit": r"(?:arbeitserlaubnis[^.;]*vorhanden|unbeschr[aä]nkt[^.;]*arbeit|authori[sz]ed to work)",
        "licence": r"(?:f(?:ü|ue)hrerschein )?(?:klasse )?b(?: vorhanden)?",
        "travel": r"(?:reisebereit|willing to travel)",
        "relocation": r"(?:umzugsbereit|willing to relocate)",
    }
    return True if re.fullmatch(positive.get(kind, r"(?!)"), text) else None


def _date(text: str) -> date | None:
    signed = re.fullmatch(r"(\d{2})\.(\d{2})\.(\d{4})", text)
    try:
        if signed:
            day, month, year = map(int, signed.groups())
            return date(year, month, day)
        return date.fromisoformat(text) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text) else None
    except ValueError:
        return None


def _number(text: str) -> Decimal | None:
    values = NUMBER.findall(text)
    if len(values) != 1:
        return None
    value = values[0]
    if re.fullmatch(r"[+-]?\d{1,3}(?:\.\d{3})+(?:,\d+)?", value):
        value = value.replace(".", "")
    return Decimal(value.replace(",", "."))


def _notice(text: str) -> tuple[int, str, str] | None:
    match = re.fullmatch(r"(\d+) (tage?|wochen?|monate?|jahre?)(?: (zum monatsende|zum quartalsende|zum 15\.))?", text)
    if not match:
        return None
    return int(match[1]), match[2].rstrip("en"), match[3] or ""


def _period(text: str) -> str:
    if re.search(r"monatlich|pro monat|je monat|monthly|per month", text):
        return "month"
    if re.search(r"jährlich|jaehrlich|jahres|pro jahr|per year|annual", text):
        return "year"
    if re.search(r"pro stunde|stundenlohn|hourly|per hour", text):
        return "hour"
    return ""


def _matches(answer: str, values: list[str], kind: str, question: str, field_kind: str) -> bool:
    said = _norm(answer)
    label = _norm(question)
    if not said:
        return False
    if field_kind in BOOLEAN_FIELDS:
        if not re.search(CLEAR_BOOLEAN_QUESTIONS[field_kind], label) or re.search(
            r"\b(?:nicht|kein\w*|not|without|require|need|benötig\w*|benoetig\w*|visa|visum|sponsor\w*|"
            r"unbefristet\w*|uneingeschr[aä]nkt\w*|international\w*|\d+)\b", label
        ):
            return False
        return any(said == _norm(value) or (_boolean(said, field_kind) is not None
                   and _boolean(said, field_kind) == _boolean(_norm(value), field_kind)) for value in values)
    for value in values:
        wanted = _norm(value)
        if not wanted:
            continue
        if said == wanted and field_kind != "salary":
            return True
        if field_kind == "notice" and _notice(said) is not None and _notice(said) == _notice(wanted):
            return True
        if field_kind == "start" and _date(said) is not None and _date(said) == _date(wanted):
            return True
        if field_kind == "language" and "nicht" not in said and "not" not in said:
            canonical = lambda word: "native" if word.startswith(("mutter", "native")) else word
            levels = LEVEL.findall(said)
            expected = LEVEL.findall(wanted)
            if len(levels) == len(expected) == 1 and canonical(levels[0]) == canonical(expected[0]):
                return True
        if field_kind == "salary" and _number(said) is not None and _number(said) == _number(wanted):
            amount_text = NUMBER.sub("", said).strip()
            if said != wanted and amount_text and not re.fullmatch(r"(?:eur|€)?\s*(?:brutto)?\s*(?:jährlich|monatlich|pro jahr|pro monat)?",
                                                amount_text):
                continue
            period = _period(wanted) or "year"  # salary in the profile is yearly gross in EUR
            if all(item in {"", period} for item in (_period(label), _period(said))) and not re.search(
                r"\b(?:usd|gbp|chf|netto|net salary)\b|\$", label + " " + said + " " + wanted
            ):
                return True
        if field_kind in {"other", "why", "qualification"} and kind in {"free", "textarea"} and said in wanted:
            return True  # a verbatim excerpt of a checked letter or free-text answer
    return False


def source_check(result: dict[str, Any], entry: Mapping[str, Any]) -> list[str]:
    """Codex review 3, P1-B: before a form counts as ready (and before send), every answered question's value must
    be found in the source it names, in the data given to the form session for this job. A yes/no or choice
    question answered from a person field is checked only for a value the field holds; an answer that is not found
    in its source goes back to waiting with the reason, so the job is listed for her. Returns the labels moved."""
    moved = []
    for item in result.get("questions") or []:
        if not isinstance(item, dict) or not answered(item):
            continue
        source = str(item.get("source") or "").strip()
        label = str(item.get("label") or "")
        field_kind = kind_of(label)
        values = _source_values(source, entry)
        if field_kind in PERSON_KEYS and field_kind != "source":
            field = PERSON_KEYS[field_kind]
            canonical = (entry.get("person") or {}).get(field)
            values = [str(canonical)] if canonical not in (None, "") else []
            if field_kind == "start" and re.fullmatch(r"(?i)(?:ab )?(?:sofort|immediately|asap)", str(canonical or "")):
                values += [str((entry.get("person") or {}).get("start_date_iso") or "")]
        elif field_kind == "language":
            field = {"deutsch": "german_level", "german": "german_level",
                     "englisch": "english_level", "english": "english_level"}
            named = {v for k, v in field.items() if re.search(rf"\b{k}\w*", _norm(label))}
            if len(named) == 1:
                values = [str((entry.get("person") or {}).get(named.pop()) or "")]
            else:
                values = []  # without a single language in the question, a level alone is ambiguous
        if values is None:
            continue
        if not _matches(str(item.get("answer") or ""), values, str(item.get("kind") or ""), label, field_kind):
            item["status"] = "waiting"
            item["why"] = f"the answer is not what {item.get('source')} holds"
            moved.append(str(item.get("label")))
    result["source_checked"] = True
    if moved:
        required = [label for label in moved for item in result.get("questions") or []
                    if isinstance(item, dict) and str(item.get("label")) == label and item.get("required")]
        result["fields_open"] = list(dict.fromkeys([*(result.get("fields_open") or []), *required]))
    return moved


def summary(results: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Questions seen, answered and waiting (with why), from form results."""
    seen = answered_count = 0
    answered_ok = answered
    waiting: list[str] = []
    empty_without_reason: list[str] = []
    for result in results:
        for item in result.get("questions") or []:
            if not isinstance(item, Mapping):
                continue
            seen += 1
            if answered_ok(item):
                answered_count += 1
            else:
                why = str(item.get("why") or "").strip()
                waiting.append(f"{item.get('label')}: {why or 'no reason given'}")
                if not why and item.get("required"):
                    empty_without_reason.append(str(item.get("label")))
        for label in result.get("fields_open") or []:
            if not any(str(label) == str(item.get("label")) for item in result.get("questions") or [] if isinstance(item, Mapping)):
                empty_without_reason.append(str(label))
    return {"seen": seen, "answered": answered_count, "waiting": waiting, "empty_without_reason": empty_without_reason}
