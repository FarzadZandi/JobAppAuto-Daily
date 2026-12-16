"""Checked answers for non-personal questions on one application-form page.

Claude is reached only through the signed-in Claude Code command line.  Personal, legal and
consent questions are deliberately removed before a prompt is built.  Answers are cached by
application and field label so revisiting or progressively revealing a page does not spend another
request for a question that was already considered.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Callable, Mapping, Sequence

from .answerbank import empty_bank, load_bank, question_language, resolve_question, text_language
from .claude_writer import ask_claude, check_plan
from .hooks import GAP_STATEMENT
from .metrics import append_jsonl
from .requirements import compact_ad
from . import evidence
from .evidence import GERMAN_NOUN  # noqa: F401  (kept importable from here)
from .paragraph_bank import _dash_problems

JOB_DESCRIPTION_CHARS = 8000
OPTIONAL_FREE = re.compile(r"^\s*(?:anmerkungen?|bemerkungen?|notes?|additional information|sonstiges)\s*[:*.-]*\s*$", re.I)
# Topics an answer must not raise unasked. "date" and "Termin" only as a start date: "booking date" is ordinary English.
SENSITIVE_FREE = re.compile(
    r"relocat|umz(?:ug|ieh)|salary|gehalt|verg[uü]tung|\bvisa\b|visum|aufenthalt|start(?:ing)? date|available from|"
    r"eintritts(?:datum|termin)|starttermin|fr[uü]hester? (?:eintritt|beginn)|verf[uü]gbar ab", re.I)


LANGUAGE_NAMES = {"de": "Deutsch", "en": "Englisch"}


def language_rule(language: str) -> str:
    """The rule for one answer language. Since Real Use Fixes 2 an answer is always in the language of its question
    (an English form gets English answers) when the setting answer_language is "auto"; "de" or "en" set one language for all."""
    if language == "de":
        return "SPRACHE: Antworte auf Deutsch, in der Ich-Form, sachlich und formal (Sie-Form)."
    if language == "en":
        return ("SPRACHE: Antworte auf Englisch, in der Ich-Form, sachlich und klar. "
                "LANGUAGE: Write the answer in English, because the question is in English.")
    return "SPRACHE: Antworte in der Sprache der jeweiligen Frage; die Sprache steht bei jedem Feld."


def form_language(labels: Sequence[object], default: str = "de") -> str:
    """The language most questions of a form page are in; the default when none says (Germany first)."""
    found = [text_language(label) for label in labels]
    german, english = found.count("de"), found.count("en")
    if german == english:
        return default
    return "de" if german > english else "en"


def field_language(field: Mapping[str, object], page_language: str = "de", answer_language: str = "auto") -> str:
    """The language of one answer. With the setting answer_language "de" (the default: everything an employer in
    Germany sees is formal German) or "en", every answer is in that language, also on a form in another language.
    With "auto" it is the question's language; a label without clear words takes the page's."""
    if answer_language in {"de", "en"}:
        return answer_language
    return text_language(field.get("label")) or str(field.get("language") or "") or page_language


# Answer length (Real Use Fixes 2). A short question (a fact, a yes/no, a one-line text field) keeps 50 words. An
# open question in a text area (an example, a situation, a view, a reason) may take up to 150 words: about 1,000
# characters, what a recruiter reads per question and what a STAR answer needs (the panel chat had this limit already).
# At the 0.34 output tokens per character measured for Claude Haiku 4.5, 150 words are about 340 output tokens, so two
# such answers, the letter and the CV stay well under the 3,000 output tokens of an application. A field with its
# own character limit keeps that limit (up to 1,500 characters) and no word limit of its own.
SHORT_WORDS, SHORT_CHARS = 50, 600
OPEN_WORDS, OPEN_CHARS, FIELD_CHARS = 150, 1000, 1500
OPEN_QUESTION = re.compile(
    r"tell us|describe|explain|example|a time (?:when|you)|situation|why |what makes|what would|how would|how do you|"
    r"how did you|what did you|in your (?:view|opinion)|according to you|what do you think|walk us through|approach|"
    r"motivat|beschreib|schilder|erl[aä]uter|erkl[aä]r|beispiel|situation|warum|wieso|weshalb|was macht|wie w[uü]rden|"
    r"wie sind sie|ihrer meinung|aus ihrer sicht|vorgehen",
    re.I,
)
# A question about the employer, its market or the person's view: the answer holds no claim about the person.
OPINION_QUESTION = re.compile(
    r"in your (?:view|opinion)|according to you|what do you think|what makes .{1,80}(?:different|unique|special)|"
    r"how would (?:that|this|it) change|ihrer meinung|aus ihrer sicht|was (?:macht|unterscheidet) .{1,80}"
    r"(?:anders|besonders|aus)|wie sehen sie",
    re.I,
)


def is_open_question(field: Mapping[str, object]) -> bool:
    label = str(field.get("label") or "")
    return field.get("kind") == "textarea" and (bool(OPEN_QUESTION.search(label)) or len(label.split()) >= 12)


def answer_limits(field: Mapping[str, object]) -> tuple[int, int | None]:
    """(maximum characters, maximum words or None) for one free-text answer."""
    own = int(field.get("maxLength") or 0)
    if is_open_question(field):
        return (min(own, FIELD_CHARS), None) if own else (OPEN_CHARS, OPEN_WORDS)
    return (min(own, SHORT_CHARS) if own else SHORT_CHARS), SHORT_WORDS

PERSONAL = re.compile(
    r"gehalt|salary|verg[uü]tung|compensation|eintritt|start|verf[uü]gbar|k[uü]ndigungsfrist|notice|"
    r"geburt|birth|staatsangeh[oö]rig|nationality|citizenship|aufenthalt|visum|visa|arbeitserlaubnis|"
    r"work permit|behinderung|disability|health|gesundheit|religion|union|gewerkschaft|criminal|"
    r"straf|marital|familienstand|gender|geschlecht|password|passwort|captcha|datenschutz|privacy|"
    r"consent|einwilligung|terms|bedingungen|deutsch|german|englisch|english|sprach|language|"
    r"f[uü]hrerschein|driver|reise|travel|umzug|relocat|standort|location|verwandt|related|"
    r"erfahrung in jahren|years of experience|berufserfahrung|wie viele|how many|"
    r"rate your.{0,80}(?:scale|skala)|bewerte.{0,80}(?:scale|skala)|vorstrafe|schicht|shift|"
    r"highest (?:level of )?education|highest degree|bildungsabschluss|hochschulabschluss|current employment|current position|"
    r"derzeitige besch[aä]ftigung|aktuelle besch[aä]ftigung",
    re.IGNORECASE,
)
SUGGEST_FORBIDDEN = re.compile(
    r"gehalt|salary|verg[uü]tung|compensation|geburt|birth|staatsangeh[oö]rig|nationality|citizenship|"
    r"aufenthalt|residence|visum|visa|work permit|arbeitserlaubnis|behinderung|disability|health|gesundheit|"
    r"religion|union|gewerkschaft|criminal|straf|marital|familienstand|gender|geschlecht|password|passwort|"
    r"captcha|datenschutz|privacy|consent|einwilligung|terms|bedingungen",
    re.IGNORECASE,
)
# Choices that are the person's own, by their label (the extension also reads the description and the options).
SENSITIVE_CHOICE = re.compile(
    r"consent|einwillig|zustimm|i agree|privacy|datenschutz|stay in (?:touch|the know)|keep in touch|talent ?(?:pool|community)|"
    r"future (?:job )?opportunit|newsletter|marketing (?:e-?mails?|communications?)|gender|geschlecht|pronoun|divers|ethnic|"
    r"\brace\b|veteran|religio|disab|behinder|most accurately describe|self-?identif",
    re.IGNORECASE,
)
CONTACT_KEYS = (
    "first_name", "last_name", "email", "phone", "street", "house_number", "postal_code", "city", "country",
    "german_level", "english_level", "driving_licence", "travel", "relocation", "years_experience",
)
RULES = """Regeln:
1. Verwende ausschließlich die Fakten unten. Erfinde keine Arbeitgeber, Zahlen, Tools, Kurse, Sprachniveaus oder Erfahrungen.
2. Antworte in der Sprache der Feldbezeichnung. Deutsch: formell in der Sie-Form, {DE_STYLE}.
3. {DE_CAP} Verwende keine Gedankenstriche als Satzzeichen.
4. Verboten sind: hoch motiviert, hochmotiviert, leidenschaftlich, perfekt passend, freue mich sehr, dynamischer Teamplayer, ich brenne für, highly motivated, passionate about, excited to apply.
5. Verwende keine Zahl und kein Produkt oder Werkzeug, das nicht in den Fakten steht. Beachte jede Zeichenbegrenzung.
6. Wenn die Fakten nicht reichen, gib für value einen leeren Text zurück.
7. Antworte NUR als JSON: {"answers":[{"id":"<id>","value":"<Antwort>"}]}"""
PLAIN_SYSTEM = (
    "Du beantwortest Bewerbungsfragen ausschließlich aus verifizierten Fakten. Erfinde nichts. "
    "Beachte alle Regeln im Prompt und gib nur den Antworttext aus."
)
PLAIN_RULES = """Regeln:
1. Verwende ausschließlich die Fakten unten. Erfinde keine Arbeitgeber, Zahlen, Tools, Kurse, Sprachniveaus oder Erfahrungen.
2. Antworte in der Sprache der Feldbezeichnung. Deutsch: formell in der Sie-Form, {DE_STYLE}.
3. {DE_CAP} Verwende keine Gedankenstriche als Satzzeichen.
4. Verboten sind: hoch motiviert, hochmotiviert, leidenschaftlich, perfekt passend, freue mich sehr, dynamischer Teamplayer, ich brenne für, highly motivated, passionate about, excited to apply.
5. Verwende keine Zahl und keinen großgeschriebenen Fachbegriff, kein Produkt oder Werkzeug, das nicht wortgleich in den Fakten steht.
6. Wenn die Fakten nicht reichen, antworte mit leerem Text."""


def facts_text(profile: Mapping[str, object], package: Mapping[str, object]) -> str:
    """Stable applicant facts for one package; job-description text is a separate prompt block."""
    from .applications import exams_done_sentence
    education = (exams_done_sentence(str(package.get("graduation_date") or ""))
                 if package.get("applicant_status") == "exams_done" else "")
    contact = ", ".join(f"{key}: {profile.get(key, '')}" for key in CONTACT_KEYS if profile.get(key))
    return "\n\n".join(filter(None, [
        f"Kontaktdaten: {contact}", education,
        f"Stelle: {package.get('title', '')}",
        f"Arbeitgeber: {package.get('employer', '')}",
        f"Quelle: {package.get('source', '')}",
        f"Lebenslauf:\n{str(package.get('cv_text') or '')}",
        f"Anschreiben:\n{str(package.get('letter_text') or '')}",
    ]))


def job_description_text(package: Mapping[str, object]) -> str:
    """The fixed full-ad prompt block, bounded independently of applicant facts."""
    return str(package.get("job_description") or package.get("job_excerpt") or "")[:JOB_DESCRIPTION_CHARS]


EXPERIENCE_HINT = ("Erfahrungsfrage: nenne nur Erfahrung aus den Fakten; enthalten die Fakten keine solche Erfahrung, "
                   "schreibe ehrlich in ein bis zwei Sätzen, dass dazu noch keine praktische Erfahrung besteht, und nenne "
                   "die nächstliegende echte Erfahrung aus den Fakten, falls es eine gibt; erfinde nichts")


def build_prompt(
    fields: Sequence[Mapping[str, object]], facts: str, user_instruction: str = "", job_description: str = "",
    answer_language: str = "auto", page_language: str = "de",
) -> str:
    lines = []
    languages = set()
    for field in fields:
        language = field_language(field, page_language, answer_language)
        languages.add(language)
        characters, words = answer_limits(field)
        parts = [
            f"id: {field.get('uid', '')}", f"Feld: {json.dumps(str(field.get('label') or ''), ensure_ascii=False)}",
            f"Art: {field.get('kind', 'text')}", f"Sprache: {LANGUAGE_NAMES.get(language, language)}",
            f"maximal {characters} Zeichen" + (f", höchstens {words} Wörter" if words else ""),
        ]
        if OPINION_QUESTION.search(str(field.get("label") or "")):
            parts.append("Meinungsfrage: schreibe über das Unternehmen und dein Vorgehen, keine neuen Fakten über dich")
        if field.get("experienceQuestion"):
            parts.append(EXPERIENCE_HINT)
        if field.get("required"):
            parts.append("Pflichtfeld")
        lines.append("- " + "; ".join(parts))
    sections = [
        "Beantworte die offenen Fragen dieses Online-Bewerbungsformulars.", RULES,
        language_rule(languages.pop() if len(languages) == 1 else ""),
        "ANTWORTLÄNGE: Halte die Grenze bei jedem Feld ein. Kurze Faktenfragen: ein bis zwei Sätze. "
        "Offene Fragen (Beispiel, Situation, Vorgehen, Sicht): Situation, Vorgehen und Ergebnis aus den Fakten. "
        "Bei mehreren Punkten verwende kurze Zeilen mit '- '.",
        "FAKTEN\n" + facts,
    ]
    if job_description:
        sections.append("STELLENBESCHREIBUNG\n" + compact_ad(str(job_description)))
    sections.append("OFFENE FELDER\n" + "\n".join(lines))
    instruction = " ".join(str(user_instruction or "").split())[:1200]
    if instruction:
        sections.append("ZUSÄTZLICHE ANWEISUNG DES BEWERBERS\n" + instruction)
    return "\n\n".join(sections)


def build_plain_prompt(
    field: Mapping[str, object], facts: str, user_instruction: str = "", job_description: str = "",
    answer_language: str = "auto", page_language: str = "de",
) -> str:
    """Prompt for one free-text field; the CLI wrapper supplies usage, not answer structure."""
    characters, words = answer_limits(field)
    length = f"höchstens {words} Wörtern und {characters} Zeichen" if words else f"höchstens {characters} Zeichen"
    sections = [
        PLAIN_RULES, language_rule(field_language(field, page_language, answer_language)),
        f"Antworte mit {length}, außer der Bewerber verlangt ausdrücklich eine andere Länge. "
        + ("Bei einer offenen Frage: Situation, Vorgehen und Ergebnis aus den Fakten. " if words != SHORT_WORDS else "")
        + "Bei mehreren Punkten verwende kurze Zeilen mit '- '.",
        "FAKTEN\n" + facts,
    ]
    if OPINION_QUESTION.search(str(field.get("label") or "")):
        sections.append("Die Frage fragt nach deiner Sicht auf das Unternehmen: schreibe über das Unternehmen und dein "
                        "Vorgehen, nenne keine neuen Fakten über dich.")
    if field.get("experienceQuestion"):
        sections.append(EXPERIENCE_HINT + ".")
    if job_description:
        sections.append("STELLENBESCHREIBUNG\n" + compact_ad(str(job_description)))
    sections.extend([
        f"FELD\n{str(field.get('label') or '')}\nMaximal {characters} Zeichen.",
        f"Antworte nur mit dem Antworttext, ohne JSON, Erklärung oder Anführungszeichen, {length}.",
    ])
    instruction = " ".join(str(user_instruction or "").split())[:1200]
    if instruction:
        sections.append("ZUSÄTZLICHE ANWEISUNG DES BEWERBERS\n" + instruction)
    return "\n\n".join(sections)


def build_suggest_prompt(
    fields: Sequence[Mapping[str, object]], facts: str, user_instruction: str = "", job_description: str = "",
    answer_language: str = "auto",
) -> str:
    lines = []
    for field in fields:
        options = [str(value) for value in list(field.get("options") or [])[:60]]
        lines.append(
            f"- id: {field.get('uid', '')}; Feld: {json.dumps(str(field.get('label') or ''), ensure_ascii=False)}; "
            f"Optionen: {json.dumps(options, ensure_ascii=False)}"
        )
    instruction = " ".join(str(user_instruction or "").split())[:1200]
    sections = [
        "Schlage für jedes Auswahlfeld höchstens eine angebotene Option vor.",
        "Wähle nur, was Lebenslauf, Anschreiben oder Profil ausdrücklich belegt. Sprachniveaus laut Profil: {LEVELS}. "
        "Kopiere die Option exakt. Wenn die Fakten nicht entscheiden, value leer lassen. reason nennt in höchstens 200 Zeichen den verwendeten Fakt. "
        'Antworte NUR als JSON: {"answers":[{"id":"<id>","value":"<exakte Option oder leer>","reason":"<Fakt>"}]}',
        "FAKTEN\n" + facts,
    ]
    if job_description:
        sections.append("STELLENBESCHREIBUNG\n" + compact_ad(str(job_description)))
    sections.append("FELDER\n" + "\n".join(lines))
    if instruction:
        sections.append("ZUSÄTZLICHE ANWEISUNG DES BEWERBERS\n" + instruction)
    return "\n\n".join(sections)


def check_vocabulary(package: Mapping[str, object], field: Mapping[str, object]) -> str:
    """Full local text used only to reject invented names; this is never added to the prompt."""
    return "\n".join(str(value or "") for value in (
        package.get("cv_text"), package.get("letter_text"), package.get("job_description"), package.get("job_excerpt"),
        package.get("title"), package.get("employer"), field.get("label"),
    ))


def answer_facts(profile: Mapping[str, object], package: Mapping[str, object], field: Mapping[str, object]) -> evidence.Facts:
    """What an answer may rely on: the facts and vocabulary of the old checks, the ad apart, the CV and letter of
    the package as already checked texts. With a ledger the evidence checker adds its rules."""
    return evidence.facts(
        text=facts_text(profile, package), vocabulary=check_vocabulary(package, field),
        ad=job_description_text(package), title=str(package.get("title") or ""),
        employer=str(package.get("employer") or ""),
        extra=(str(package.get("cv_text") or ""), str(package.get("letter_text") or "")),
    )


def check_answer(
    field: Mapping[str, object], value: object, facts: str, vocabulary: str, *,
    evidence_facts: evidence.Facts | None = None, kind: str = "answer",
) -> tuple[str, list[str]]:
    """Normalize an answer and return (usable value, rule violations).

    Every fact rule is the evidence checker's (``evidence_facts`` from ``answer_facts``; without it ``facts`` and
    ``vocabulary`` are its facts, and with a ledger the vocabulary is also the ad). Length, gap statements,
    unasked sensitive topics and dashes stay here.
    """
    # Lines stay lines: the prompt asks for list lines starting with "- ", which are no dashes (Real Use Fixes 2).
    text = "\n".join(line for line in (" ".join(part.split()) for part in str(value or "").splitlines()) if line)
    problems: list[str] = []
    characters, words = answer_limits(field)
    own = int(field.get("maxLength") or 0)
    maximum = own if field.get("allowLong") and own else characters
    if len(text) > maximum:
        problems.append(f"longer than {maximum} characters")
    asks_for_length = bool(re.search(r"\b\d+\s*(?:words?|w[oö]rter|sentences?|s[aä]tze)\b|at least|mindestens", str(field.get("label") or ""), re.I))
    if words and len(text.split()) > words and not asks_for_length and not field.get("allowLong"):
        problems.append(f"longer than {words} words")
    checked = evidence_facts if evidence_facts is not None else evidence.facts(text=facts, vocabulary=vocabulary, ad=vocabulary)
    problems.extend(evidence.problems(evidence.check(text, checked, kind=kind)))
    gap = GAP_STATEMENT.search(text)
    if gap and not field.get("gapAllowed"):
        problems.append(f"states a gap or missing qualification: {gap.group(0)}")
    label = str(field.get("label") or "")
    if not SENSITIVE_FREE.search(label):
        sensitive = SENSITIVE_FREE.search(text)
        if sensitive:
            problems.append(f"mentions an unasked sensitive topic: {sensitive.group(0)}")
    problems.extend(_dash_problems(re.sub(r"(?m)^[-*•]\s+", "", text)))
    return text if not problems else "", problems


def _sensitive(field: Mapping[str, object]) -> bool:
    """Consent, data retention, marketing, gender, diversity, disability (Real Use Fixes 2): the extension marks such a
    field "sensitive" (it also reads the description and the options); a choice field is also caught by its label."""
    if field.get("sensitive") or field.get("key") == "sensitive":
        return True
    return field.get("kind") not in {"text", "textarea"} and bool(SENSITIVE_CHOICE.search(str(field.get("label") or "")))


LOCAL_KEY = "__answered_without_model__"


def _log_local(cache_path: Path, application_id: str, answers: Sequence[Mapping[str, object]]) -> None:
    """One zero-token line in usage.jsonl (purpose "form-local") for the questions of a page answered without a model
    call (profile, answer bank, learned answers, experience bank), each question counted once per application, so
    tools/bench/usage_summary.py can give the share of form questions answered without one."""
    local = [answer for answer in answers if answer.get("source") != "Claude" and answer.get("value")]
    if not local:
        return
    cache = _load_cache(cache_path)
    counted = set(cache.get(LOCAL_KEY) or [])
    new = [answer for answer in local if _cache_key(application_id, answer.get("label")) not in counted]
    if not new:
        return
    from .metrics import usage_record
    record = usage_record({}, purpose="form-local", jobs=1, model="", fields=len(new))
    record["experience_bank"] = sum(1 for answer in new if answer.get("source") == "experience bank")
    append_jsonl(cache_path.parent.parent / "usage.jsonl", record)
    cache[LOCAL_KEY] = sorted(counted | {_cache_key(application_id, answer.get("label")) for answer in new})
    _write_cache(cache_path, cache)


def _cache_key(application_id: str, label: object) -> str:
    return f"{application_id}\u0000{' '.join(str(label or '').casefold().split())}"


def _load_cache(path: Path) -> dict[str, object]:
    try:
        from .safeio import read_text
        value = json.loads(read_text(path))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_cache(path: Path, cache: Mapping[str, object]) -> None:
    from .safeio import atomic_write_json
    atomic_write_json(path, cache, indent=1)


def _extract_answers(text: str) -> dict[str, object]:
    cleaned = re.sub(r"```(?:json)?", "", text or "", flags=re.IGNORECASE)
    decoder = json.JSONDecoder()
    start = cleaned.find("{")
    while start >= 0:
        try:
            value, _ = decoder.raw_decode(cleaned[start:])
        except json.JSONDecodeError:
            start = cleaned.find("{", start + 1)
            continue
        if isinstance(value, dict) and isinstance(value.get("answers"), list):
            return value
        start = cleaned.find("{", start + 1)
    raise ValueError('Claude returned no readable {"answers": [...]} object.')


# Free-text labels that are declarations or identity questions, not questions to answer in prose.
PERSONAL_FREE = re.compile(
    r"i confirm|ich best[aä]tige|privacy|datenschutz|consent|einwillig|gender|geschlecht|pronoun|disab|behinder|"
    r"veteran|ethnic|race\b|religio|sponsorship|authori[sz]ed to work|arbeitserlaubnis|visa|visum|"
    r"most recent employer|most recent job|current (?:employer|company)|aktueller arbeitgeber|salary|gehalt|"
    r"deutschkenntnis|englischkenntnis|sprachkenntnis|language (?:skills|level)|f[uü]hrerschein|driving licen",
    re.I,
)


def _from_experience_bank(
    stories, field: Mapping[str, object], resolved: Mapping[str, object], profile: Mapping[str, object],
    package: Mapping[str, object], answer_language: str, told: set[str], setting: str = "auto",
) -> dict[str, object] | None:
    """A checked answer of the experience bank for one free-text field, or None (then the usual way)."""
    from .storypick import answer_from_bank, is_story_question
    label = str(field.get("label") or "")
    kind = str((resolved.get("classification") or {}).get("kind") or "")
    employer_specific = bool((resolved.get("classification") or {}).get("employer_specific"))
    if kind not in {"free", "tool-experience"} or employer_specific or PERSONAL_FREE.search(label):
        return None
    if kind == "free" and not is_story_question(label):
        return None
    if field_language(field, answer_language if answer_language in {"de", "en"} else "de", setting) != "de":
        return None  # the bank is German; an English question keeps its English answer from Claude
    # A text area without a limit takes the 150-word answer (as the panel chat does); other fields keep 600.
    limit = int(field.get("maxLength") or (1500 if field.get("kind") == "textarea" else 600))
    configured = evidence.configured()
    tools = [*(str(skill) for skill in (configured["cv"] or {}).get("skills") or []),
             *(str(name) for name in (configured["bank"] or {}).get("tier2_skills") or [])]
    found = answer_from_bank(stories, label, max_chars=limit, ad=job_description_text(package),
                             title=str(package.get("title") or ""), employer=str(package.get("employer") or ""),
                             used=told, tools=tools)
    if not found:
        return None
    text, story, length = found
    value, problems = check_answer(
        {**dict(field), "maxLength": limit, "allowLong": length == "answer_150"}, text, facts_text(profile, package),
        check_vocabulary(package, field), evidence_facts=answer_facts(profile, package, field),
    )
    if not value or problems:
        return None
    told.add(story.id)
    return {"uid": str(field.get("uid") or ""), "value": value, "label": label, "source": "experience bank",
            "note": f"{story.id} {story.title} ({length.replace('answer_', '')} words)"}


def answer_fields(
    data_path: str | Path, application_id: str, fields: Sequence[Mapping[str, object]], cache_path: str | Path,
    *, model: str = "haiku", runner: Callable[..., object] = subprocess.run,
    user_instruction: str = "", force: bool = False, mode: str = "answer", bank_path: str | Path | None = None,
    answer_language: str = "auto", allow_optional: bool = False, experience_bank_path: str | Path | None = None,
) -> dict[str, object]:
    """Answer one page's allowed fields with at most one Claude request.

    With ``experience_bank_path`` (setting experience_bank) a question about the person's experience, or about a
    tool the answer bank has no example for, is first answered from the experience bank (no model call, also
    before "Ich bewerbe mich"); only the questions left go into the one Claude request.
    """
    data = json.loads(Path(data_path).read_text(encoding="utf-8"))
    package = next((item for item in data.get("packages", []) if item.get("id") == application_id), None)
    if package is None:
        raise FileNotFoundError(f"Application ID not exported: {application_id}")
    if mode == "suggest":
        allowed = [dict(field) for field in fields if field.get("kind") in {"select", "radio"}
                   and not SUGGEST_FORBIDDEN.search(str(field.get("label") or "")) and not _sensitive(field)]
        yours = [str(field.get("label") or "") for field in fields if field not in allowed]
        facts = facts_text(data.get("profile", {}), package)
        description = job_description_text(package)
        if not allowed:
            return {"suggestions": [], "rejected": {}, "yours": yours, "cached": False, "model": model}
        check_plan(runner)
        reply, usage = ask_claude(
            build_suggest_prompt(allowed, facts, user_instruction, description, answer_language), model=model, runner=runner,
            purpose="suggest", jobs=1, fields=len(allowed), return_usage=True,
        )
        payload = _extract_answers(reply)
        returned = {str(item.get("id") or ""): item for item in payload.get("answers", []) if isinstance(item, dict)}
        suggestions, rejected = [], {}
        for field in allowed:
            uid, label = str(field.get("uid") or ""), str(field.get("label") or "")
            item = returned.get(uid, {})
            value = str(item.get("value") or "").strip()
            reason = " ".join(str(item.get("reason") or "").split())[:200]
            options = [str(option) for option in list(field.get("options") or [])]
            if value and value not in options:
                rejected[label] = ["suggestion is not an exact offered option"]
            elif value:
                suggestions.append({"uid": uid, "label": label, "value": value, "reason": reason})
        usage["chars_out"] = sum(len(item["value"]) for item in suggestions)
        append_jsonl(Path(cache_path).parent.parent / "usage.jsonl", usage)
        return {"suggestions": suggestions, "answers": [], "rejected": rejected, "yours": yours, "cached": False, "model": model}
    profile = data.get("profile", {})
    bank = load_bank(bank_path) if bank_path else empty_bank()
    if data.get("salary_confirmed") is False:
        bank["facts"].pop("salary", None)
    # The language of the page: the language of most of its questions (Real Use Fixes 2). Each answer is written in its
    # own question's language; a question without clear words ("Motivation") takes this one.
    page_language = form_language([field.get("label") for field in fields])
    answers, needs_bank, allowed, suggestions = [], [], [], []
    learned_choice: set[str] = set()
    employer = str(package.get("employer") or "")
    stories = None
    if experience_bank_path:
        from .storypick import load_checked
        stories = load_checked(experience_bank_path)
    told: set[str] = set()  # stories already used on this page: another question gets another one first
    for field in fields:
        if _sensitive(field):
            continue  # the person's own choice: stays in "yours", never learned, never sent to Claude
        if field.get("kind") in {"select", "radio"}:
            # Learned choices only; Claude never chooses an option on its own.
            # question_language is imported at module level: a local import here would make it a local name of the
            # whole function, and a notice-period text field before any choice field would fail with UnboundLocalError.
            from .answerbank import classify_question
            from .learning import match_learned, option_for

            uid, label = str(field.get("uid") or ""), str(field.get("label") or "")
            chosen_language = field_language(field, page_language, answer_language)
            found = match_learned(field, bank, employer=employer, language=chosen_language)
            facts_found = classify_question(label, bank)
            if found["mode"] != "fill" and facts_found.get("kind") == "fact" and len(facts_found.get("fact_keys") or []) == 1:
                wording = bank.get("facts", {}).get(facts_found["fact_keys"][0], {})
                for language in (chosen_language, "en", "de"):
                    option = option_for(str(wording.get(language) or ""), list(field.get("options") or []))
                    if option:
                        found = {"mode": "fill", "value": option, "note": "answer bank"}
                        break
            if found["mode"] == "fill":
                answers.append({"uid": uid, "value": found["value"], "label": label, "source": "learned",
                                "note": found.get("note", "")})
                learned_choice.add(uid)
            elif found["mode"] == "suggest":
                suggestions.append({"uid": uid, "label": label, "value": found["value"],
                                    "reason": found.get("note", ""), "source": "learned"})
                learned_choice.add(uid)
            continue
        if field.get("kind") not in {"text", "textarea"}:
            continue
        if re.search(r"notice period|k[uü]ndigungsfrist", str(field.get("label") or ""), re.I):
            needs_bank.append({"uid": str(field.get("uid") or ""), "label": str(field.get("label") or ""),
                               "kind": "manual", "language": field_language(field, page_language, answer_language)})
            continue
        if OPTIONAL_FREE.match(str(field.get("label") or "")) and not allow_optional:
            continue
        resolved = resolve_question(
            field, bank, profile, employer=employer, language=field_language(field, page_language, answer_language),
        )
        if stories is not None and not resolved["value"]:
            told_answer = _from_experience_bank(stories, field, resolved, profile, package, page_language, told, answer_language)
            if told_answer:
                answers.append(told_answer)
                continue
        if resolved["value"]:
            if GAP_STATEMENT.search(str(resolved["value"])):
                needs_bank.append({
                    "uid": str(field.get("uid") or ""), "label": str(field.get("label") or ""),
                    **resolved["classification"], "reason": "gap statements are never inserted",
                })
                continue
            answers.append({
                "uid": str(field.get("uid") or ""), "value": resolved["value"],
                "label": str(field.get("label") or ""), "source": resolved["source"],
                "note": resolved.get("note", ""),
            })
            continue
        if resolved.get("suggestion"):
            suggestions.append({
                "uid": str(field.get("uid") or ""), "label": str(field.get("label") or ""),
                "value": resolved["suggestion"]["value"], "reason": resolved["suggestion"].get("reason", ""),
                "source": "learned",
            })
        # Every free-text question goes to Claude (motivation, values, "what does X mean to you").
        # An experience question the bank cannot answer goes too (Farzad, 2026-12-08: "the question should have an
        # answer"): Claude answers from the facts, and honestly says so when the facts hold no such experience.
        # Facts, years and self-ratings never do: those come from the bank or the user.
        if resolved["classification"].get("kind") == "tool-experience" and str(field.get("label") or "").strip() \
                and not PERSONAL_FREE.search(str(field.get("label") or "")):
            allowed.append({**dict(field), "experienceQuestion": True, "gapAllowed": True})
        elif resolved["classification"].get("kind") == "free" and str(field.get("label") or "").strip() \
                and not PERSONAL_FREE.search(str(field.get("label") or "")):
            allowed.append({**dict(field), "allowLong": bool(re.search(
                r"\b\d+\s*(?:words?|w[oö]rter|sentences?|s[aä]tze)\b|at least|mindestens",
                str(user_instruction or ""), re.I,
            ))})
        else:
            needs_bank.append({
                "uid": str(field.get("uid") or ""), "label": str(field.get("label") or ""),
                **resolved["classification"],
            })
    yours = [str(field.get("label") or "") for field in fields
             if field.get("kind") not in {"text", "textarea"} and str(field.get("uid") or "") not in learned_choice]
    _log_local(Path(cache_path), application_id, answers)
    if mode == "resolve" or not allowed:
        return {
            "answers": answers, "rejected": {}, "yours": yours, "needs_bank": needs_bank,
            "suggestions": suggestions, "cached": False, "model": model,
        }
    cache_file = Path(cache_path)
    cache = _load_cache(cache_file)
    facts = facts_text(profile, package)
    description = job_description_text(package)
    rejected, missing = {}, []
    rejected_values: dict[str, str] = {}  # Claude's own text of a rejected answer, for the person to see (review list)
    cache_dirty = False
    for field in allowed:
        key = _cache_key(application_id, field.get("label"))
        if force or key not in cache:
            missing.append(field)
            continue
        saved = cache[key] if isinstance(cache[key], dict) else {}
        value, current_problems = check_answer(
            field, saved.get("value", ""), facts, check_vocabulary(package, field),
            evidence_facts=answer_facts(profile, package, field),
        )
        problems = current_problems or list(saved.get("problems") or [])
        if value:
            answers.append({"uid": str(field.get("uid") or ""), "value": value, "label": str(field.get("label") or ""), "source": "Claude"})
        if problems:
            rejected[str(field.get("label") or "")] = problems
            if saved.get("raw"):
                rejected_values[str(field.get("label") or "")] = str(saved["raw"])
        if saved.get("value") != value or saved.get("problems") != problems:
            cache[key] = {"value": value, "problems": problems, **({"raw": saved["raw"]} if saved.get("raw") else {})}
            cache_dirty = True
    if not missing:
        if cache_dirty:
            _write_cache(cache_file, cache)
        return {"answers": answers, "rejected": rejected, "rejected_values": rejected_values, "yours": yours,
                "needs_bank": needs_bank, "suggestions": suggestions, "cached": True, "model": model}

    check_plan(runner)
    single = len(missing) == 1
    reply, usage = ask_claude(
        build_plain_prompt(missing[0], facts, user_instruction, description, answer_language, page_language)
        if single else build_prompt(missing, facts, user_instruction, description, answer_language, page_language),
        model=model, runner=runner, purpose="form", jobs=1, fields=len(missing), return_usage=True,
        system_prompt=PLAIN_SYSTEM if single else None,
    )
    if single:
        returned = {str(missing[0].get("uid") or ""): {"value": reply}}
    else:
        payload = _extract_answers(reply)
        returned = {str(item.get("id") or ""): item for item in payload.get("answers", []) if isinstance(item, dict)}
    for field in missing:
        uid = str(field.get("uid") or "")
        value, problems = check_answer(
            field, returned.get(uid, {}).get("value", ""), facts, check_vocabulary(package, field),
            evidence_facts=answer_facts(profile, package, field),
        )
        label = str(field.get("label") or "")
        raw = " ".join(str(returned.get(uid, {}).get("value", "") or "").split()) if field.get("kind") != "textarea" \
            else str(returned.get(uid, {}).get("value", "") or "").strip()
        cache[_cache_key(application_id, label)] = {"value": value, "problems": problems, **({"raw": raw[:2000]} if problems and raw else {})}
        if value:
            answers.append({"uid": uid, "value": value, "label": label, "source": "Claude"})
        if problems:
            rejected[label] = problems
            if raw:
                rejected_values[label] = raw[:2000]
    usage["chars_out"] = sum(len(item["value"]) for item in answers if item.get("source") == "Claude")
    append_jsonl(cache_file.parent.parent / "usage.jsonl", usage)
    _write_cache(cache_file, cache)
    return {"answers": answers, "rejected": rejected, "rejected_values": rejected_values, "yours": yours,
            "needs_bank": needs_bank, "suggestions": suggestions, "cached": False, "model": model}


# ---------------------------------------------------------------- free chat from the extension panel

CHAT_SYSTEM = (
    "Du hilfst einem Bewerber beim Ausfüllen von Online-Bewerbungen. Du nutzt nur verifizierte Fakten aus dem "
    "Kontext und erfindest nichts. Gib nur die Antwort aus, ohne Vorrede."
)
CHAT_RULES = """Regeln:
1. Beantworte jede nummerierte Frage einzeln und in der Sprache, die unter SPRACHE steht. Schreibe jeden Text fertig zum Einfügen, in der Ich-Form des Bewerbers.
2. Nutze nur Fakten aus dem Kontext (Lebenslauf, Anschreiben, Stelle, Kontaktdaten). Erfinde keine Arbeitgeber, Zahlen, Tools, Kurse, Sprachniveaus oder Erfahrungen. Fragt die Frage nach einer Erfahrung, die in den Fakten fehlt, schreibe trotzdem eine einfügbare, ehrliche Antwort: sachlich, dass dazu noch keine praktische Erfahrung besteht, und die nächstliegende echte Erfahrung aus dem Kontext, falls es eine gibt. Schreibe keine Anweisung an den Bewerber.
3. Schreibe über das, was der Bewerber kann; erwähne fehlende Erfahrung nur, wenn ausdrücklich danach gefragt wird.
4. Sprachniveaus des Bewerbers: {LEVELS}. {DE_CAP}
5. Keine Gedankenstriche als Satzzeichen. Verboten: hoch motiviert, leidenschaftlich, perfekt passend, freue mich sehr, dynamischer Teamplayer, ich brenne für, highly motivated, passionate about, excited to apply.
6. Für Beispiele, Situationen, Vorgehen oder STAR-Antworten sind bis zu 150 Wörter erlaubt. Kurze Faktenfragen haben höchstens 50 Wörter. Eine vom Bewerber genannte Länge hat Vorrang.
7. Du darfst aus echten Stationen des Lebenslaufs eine nachvollziehbare Situation mit Aufgabe, Vorgehen und Ergebnis formulieren. Nutze dabei nur vorhandene Arbeitgeber, Rollen, Projekte, Methoden und Ergebnisse. Erfinde keine neue Zahl und kein neues Werkzeug.
8. Ausgabe: eine nummerierte Antwort je Frage, exakt als "1. <Antwort>", "2. <Antwort>" und so weiter. Keine Vorrede."""

CHAT_SCENARIO = re.compile(
    r"beispiel|situation|scenario|example|star\b|prozess|process|vorgehen|approach|ziel|goal|wichtigen punkte|key points",
    re.I,
)


def answer_bank_context(bank: Mapping[str, object]) -> str:
    facts = []
    for key, wording in (bank.get("facts") or {}).items():
        if isinstance(wording, dict):
            facts.append(f"{key}: DE={wording.get('de', '')}; EN={wording.get('en', '')}")
    tools = []
    for item in bank.get("tools", []):
        if not isinstance(item, dict) or not item.get("name"):
            continue
        tools.append(
            f"{item.get('name')}: Jahre={item.get('years', '')}; Niveau={item.get('level', '')}; "
            f"Beispiel DE={(item.get('example') or {}).get('de', '')}; Beispiel EN={(item.get('example') or {}).get('en', '')}"
        )
    return "\n".join(["FAKTEN", *facts, "WERKZEUGE", *tools])[:12000]


def chat_questions(message: str) -> list[str]:
    """Questions in a numbered user list, or the whole message as one question."""
    found = [" ".join(match.group(1).split()) for match in re.finditer(r"(?m)^\s*\d+[.)]\s*(.+?)\s*$", message)]
    return found[:30] or [" ".join(message.split())]


def split_chat_answers(reply: str, questions: Sequence[str]) -> list[tuple[str, str]]:
    """Pair Claude's numbered answers with the user's questions by number."""
    matches = list(re.finditer(r"(?ms)^\s*(\d+)[.)]\s*(.*?)(?=^\s*\d+[.)]\s|\Z)", str(reply or "").strip()))
    values = {int(match.group(1)): " ".join(match.group(2).split()) for match in matches}
    if not values and questions:
        values[1] = " ".join(str(reply or "").split())
    return [(question, values.get(index, "")) for index, question in enumerate(questions, 1)]


def chat_answer(
    data_path: str | Path, application_id: str, message: str, history: Sequence[Mapping[str, object]] = (),
    *, model: str = "haiku", runner: Callable[..., object] = subprocess.run, usage_path: str | Path | None = None,
    answer_language: str = "auto", bank_path: str | Path | None = None,
) -> dict[str, object]:
    """One chat turn: the user's message with the job and CV as context. Returns the answer and warnings."""
    text = " ".join(str(message or "").split())[:4000] if "\n" not in str(message or "") else str(message).strip()[:4000]
    if not text:
        raise ValueError("Write a message first.")
    try:
        data = json.loads(Path(data_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    packages = data.get("packages", []) if isinstance(data, dict) else []
    package = next((item for item in packages if item.get("id") == application_id), None) or {}
    profile = data.get("profile", {}) if isinstance(data, dict) else {}
    if not package.get("cv_text"):
        # No application recognised on this page: the CV of any prepared package still holds the facts.
        package = {**next((item for item in packages if item.get("cv_text")), {}), "title": "", "employer": "", "source": "",
                   "letter_text": ""} if not package else package
    context = facts_text(profile, package)
    description = str(package.get("job_description") or "")[:15000]
    bank = load_bank(bank_path) if bank_path else empty_bank()
    if data.get("salary_confirmed") is False:
        bank["facts"].pop("salary", None)
    bank_context = answer_bank_context(bank) if bank_path else ""
    turns = []
    for item in list(history)[-6:]:
        role = "Bewerber" if item.get("role") == "user" else "Claude"
        turns.append(f"{role}: {str(item.get('text') or '')[:1500]}")
    questions = chat_questions(text)
    # Every answer in the language of its question (Real Use Fixes 2: an English question got a German answer).
    default = text_language(text) or "de"
    languages = [text_language(question) or default for question in questions]
    if answer_language in {"de", "en"}:
        languages = [answer_language for _ in questions]   # the person's setting wins (2026-12-08: German only)
    if len(set(languages)) == 1:
        language_line = language_rule(languages[0])
    else:
        language_line = "SPRACHE JE FRAGE: " + "; ".join(
            f"{number}. {LANGUAGE_NAMES.get(language, language)}" for number, language in enumerate(languages, 1))
    prompt = "\n\n".join(filter(None, [
        CHAT_RULES, language_line, "BEWERBERFAKTEN\n" + context,
        ("STELLENBESCHREIBUNG\n" + compact_ad(description)) if description else "",
        ("ANTWORTBANK\n" + bank_context) if bank_context else "",
        ("BISHERIGER CHAT\n" + "\n".join(turns)) if turns else "",
        "NACHRICHT DES BEWERBERS\n" + text,
    ]))
    check_plan(runner)
    reply, usage = ask_claude(
        prompt, model=model, runner=runner, purpose="chat", jobs=1, fields=len(questions), return_usage=True,
        structured_output=False, system_prompt=CHAT_SYSTEM,
    )
    answers = []
    for index, (question, raw_answer) in enumerate(split_chat_answers(str(reply or ""), questions), 1):
        chat_vocabulary = check_vocabulary(package, {"label": question}) + "\n" + text + "\n" + description + "\n" + bank_context
        checked, warnings = check_answer(
            {"label": question, "kind": "textarea", "maxLength": 4000,
             "allowLong": bool(CHAT_SCENARIO.search(question) or re.search(r"\b(?:[6-9]\d|1\d\d)\s*(?:words?|w[oö]rter)\b", text, re.I))}, raw_answer,
            context + "\n" + description, chat_vocabulary,
            evidence_facts=evidence.facts(
                text=context + "\n" + description, vocabulary=chat_vocabulary, ad=description,
                title=str(package.get("title") or ""), employer=str(package.get("employer") or ""),
                extra=(str(package.get("cv_text") or ""), str(package.get("letter_text") or ""), bank_context),
            ),
            kind="chat",
        )
        # Chat is advisory and must never erase Claude's visible answer. Strict rejection remains
        # limited to automatic form insertion; here every issue becomes a yellow review note.
        answer = " ".join(str(raw_answer or "").split())
        answers.append({"number": index, "question": question, "answer": answer, "warnings": warnings})
    answer = "\n\n".join(f"{item['number']}. {item['answer']}" for item in answers)
    warnings = [warning for item in answers for warning in item["warnings"]]
    usage["fields"] = len(answers)
    usage["chars_out"] = sum(len(str(item["answer"])) for item in answers)
    if usage_path:
        append_jsonl(usage_path, usage)
    return {"answer": answer, "answers": answers, "warnings": warnings, "model": model,
            "package": package.get("id", ""), "questions": len(answers), "has_job_description": bool(description)}
