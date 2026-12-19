"""The quality record of one application (Track B, HQ 2026-12-13): keywords, CV and letter, checked without a model.

a. Keywords: the requirements Claude read from the ad (keywords.json), next to the app's own reader (the must-haves
   of jobfilter.keywords) and the cheap check's five (fit_check.json); what only one side found; counts.
b. Use: every requirement she has appears in a CV line or a letter sentence ("nowhere" is a fault); a missing one
   never appears as experience, in the letter only as something to learn.
c. CV: the lines changed against her family CV and why, no line new, page count, the ad's main requirements she
   has on page 1.
d. Letter: one page and 170 to 230 words; the first paragraph introduces her and names the job; one sentence ties
   her experience to this job in the ad's words; at most three sentences per paragraph, no sentence twice;
   employer, contact person, start date and salary right.
e. "9 of 10 checks passed" with the failed ones named; under 8 of 10 the job goes to FOR HER, not to READY.
f. ``review``: once per run Claude Sonnet reads the three weakest and the three best applications (setting
   quality_review) and writes two lines each on what a recruiter would notice.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

PASS = 0.8
STOP = {"und", "oder", "mit", "der", "die", "das", "den", "dem", "des", "ein", "eine", "einen", "einer", "eines",
        "fuer", "von", "bei", "im", "in", "zu", "zur", "zum", "auf", "aus", "an", "als", "sowie", "auch", "sehr",
        "gute", "guten", "gut", "erste", "ersten", "and", "with", "for", "the", "of", "your", "ihre", "ihr", "ihren",
        "sie", "ich", "wir", "uns", "unser", "unsere", "mein", "meine", "meinen", "meiner", "habe", "haben", "kenntnisse",
        "erfahrung", "erfahrungen", "bereich", "bereichen", "wuenschenswert", "idealerweise", "vorteil"}
LEARN = re.compile(r"\b(lernen|lerne|einarbeiten|einzuarbeiten|vertiefen|aneignen|anzueignen|kennenlernen|aufbauen|"
                   r"weiterentwickeln|erweitern|ausbauen|m(?:ö|oe)chte|w(?:ü|ue)rde gern|bereit|motiviert|freue mich darauf|"
                   r"Interesse)\b", re.IGNORECASE)
LANGUAGE = re.compile(r"\b(deutsch|englisch|german|english|franzoesisch|french|spanisch|spanish|italienisch|italian)")
SALARY_ASKED = re.compile(r"gehaltsvorstellung|gehaltswunsch|gehaltserwartung|salary expectation|verg(?:ü|ue)tungsvorstellung", re.I)
START_ASKED = re.compile(r"eintrittstermin|fr(?:ü|ue)hestm(?:ö|oe)glich|starttermin|verf(?:ü|ue)gbarkeit|earliest start", re.I)
SALARY_GIVEN = re.compile(r"\d[\d.]*\s*(?:€|eur\b|euro\b)|(?:€|eur)\s*\d|brutto", re.I)
START_GIVEN = re.compile(r"\bab sofort\b|\bzum (?:\d|n(?:ä|ae)chstm|fr(?:ü|ue)hestm)|\b\d{1,2}\.\s?\d{1,2}\.\s?\d{2,4}|"
                         r"\b(?:januar|februar|m(?:ä|ae)rz|april|mai|juni|juli|august|september|oktober|november|dezember)\b", re.I)
NAMES = {"keywords_cv": "at least 95 % of her must-have terms appear anywhere in the CV as her experience",
         "keywords_letter": "the ad's main requirements she has appear in the letter",
         "missing_not_claimed": "no missing requirement appears as experience",
         "cv_traced": "every CV statement traces to a line of her files",
         "cv_pages": "the CV has at most two pages",
         "cv_page1": "the ad's main requirements she has are on page 1 of the CV",
         "letter_length": "the letter is one page, 170 to 230 words",
         "letter_intro": "the first paragraph introduces her and names the job",
         "letter_tie": "one sentence ties her experience to this job in the ad's words",
         "letter_form": "at most three sentences per paragraph, no sentence twice",
         "letter_facts": "employer, contact person, start date and salary are right",
         "letter_greeting": "the named contact person is greeted, and the letter goes on in lower case after the comma",
         "letter_employer": "one sentence says why this employer, from the ad's own text",
         "attachments_uploaded": "every required attachment was uploaded or the form had no place for it",
         # HQ 14 Dec afternoon (priority B): where a recruiter looks, and every must-have in the letter.
         "cv_headline": "the CV headline carries the ad's job title (or its closest true form)",
         "cv_profile_tasks": "the first profile sentence names the ad's main tasks she has, in the ad's words",
         "cv_skills": "every tool and skill of the ad she has is in the skills block, in the ad's words",
         "cv_profile_new": "the profile is rewritten for this job",
         "letter_musts": "at least 80 % of the must-haves she has are in the letter, tied to a station or a result",
         "letter_gaps": "gaps in the letter: only required ones, at most two sentences, never a list",
         "cv_exact": "at least 85 % of her must-have terms stand anywhere in the CV in the ad's exact wording (stations' bullets included)",
         "cv_preferred": "at least 75 % of the preferred terms she has appear anywhere in the CV as her experience",
         "letter_agency": "a job at a staffing agency's client is written as at their client",
         "letter_critical_facts": "recipient, degree, language level and every number are hers or the ad's, unchanged"}
# HQ review 14 Dec 21:00, P0.4: severity instead of one pass mark. A critical failure blocks the job whatever the
# score and is shown first; an important one goes to the repair pass, then to her; an optimisation is only reported.
CRITICAL = ("letter_critical_facts", "missing_not_claimed", "cv_traced")
OPTIMISATION = ("cv_preferred", "letter_form", "letter_tie", "letter_employer")
SEVERITY = {name: "critical" if name in CRITICAL else "optimisation" if name in OPTIMISATION else "important"
            for name in NAMES}
GENERIC_TITLE = {"mitarbeiter", "mitarbeiterin", "sachbearbeiter", "sachbearbeiterin", "referent", "referentin", "manager",
                 "managerin", "spezialist", "spezialistin", "specialist", "assistent", "assistentin", "kaufmann",
                 "kauffrau", "junior", "senior", "bereich", "abteilung", "vollzeit", "teilzeit"}
HEADINGS = ("Profil", "Fachkompetenzen", "Berufserfahrung", "Ausbildung", "Projekte", "Publikationen", "Sprachen",
            "Studien- und Berufsunterbrechung", "Interessen")
AGENCY_WORK = re.compile(r"\bbei Ihnen\b[^.!?]{0,80}\b(einbringen|einsetzen|arbeiten|t(?:ä|ae)tig|mitwirken|"
                         r"(?:ü|ue)bernehmen|verantworten|unterst(?:ü|ue)tzen|beitragen|weiterentwickeln|wirken)|"
                         r"\b(einbringen|einsetzen|arbeiten|mitwirken|beitragen)\b[^.!?]{0,40}\bbei Ihnen\b", re.I)


def cv_parts(lines: Sequence[str]) -> dict[str, list[str]]:
    """The CV's lines by section: "header" (name, headline) and each heading of cvbuild."""
    parts: dict[str, list[str]] = {"header": []}
    current = "header"
    for line in lines:
        if line.strip() in HEADINGS:
            current = line.strip()
            parts.setdefault(current, [])
            continue
        parts.setdefault(current, []).append(line)
    return parts


def first_sentence(text: str) -> str:
    found = re.split(r"(?<=[.!?])\s+", str(text or "").strip(), maxsplit=1)
    return found[0] if found else ""


GAP = re.compile(r"\b(nicht vorweisen|bisher nicht|noch nicht|keine (?:Erfahrung|Kenntnisse)|fehlt mir|fehlen mir)\b", re.I)


def gap_sentences(sentences: Sequence[tuple[int, str]], missing: Sequence[Mapping[str, Any]]) -> list[tuple[str, list[str]]]:
    """The letter's sentences about something she lacks (explicit gap, or a missing term as a future intention), with
    the missing terms each names (the one classifier, jobfilter.occurrence)."""
    from . import occurrence
    found = []
    for _, sentence in sentences:
        kinds = {str(item.get("term") or ""): occurrence.classify(item, sentence) for item in missing}
        terms = [term for term, kind in kinds.items() if kind in {"explicit_gap", "future_intention"}]
        if terms or occurrence.GAP.search(sentence):
            found.append((sentence, terms))
    return found


def exact_in(term: str, lines: Sequence[str]) -> bool:
    """The ad's own wording stands in one of these lines, on word boundaries (jobfilter.occurrence)."""
    from . import occurrence
    return any(occurrence.exact(term, line) for line in lines)


def station_marks(config) -> list[str]:
    """Her employers' names and station titles, and her results' numbers: what ties a letter sentence to her."""
    marks: list[str] = []
    try:
        from .cvdata import load_cv_data
        cv = load_cv_data(config.cv_data_path)
    except Exception:  # noqa: BLE001
        cv = {}
    for item in cv.get("work") or []:
        if isinstance(item, Mapping):
            for key in ("employer", "company", "title"):
                value = " ".join(word for word in LEGAL.sub(" ", str(item.get(key) or "")).split() if len(word) >= 3)
                if value:
                    marks.append(value)
    return marks
EMPLOYER_REF = re.compile(r"\b(Ihr(?:em|en|er|es|e)? (?:Unternehmen\w*|Firma|Team|Haus|Produkt\w*|Kunden\w*|Angebot\w*|"
                          r"L(?:ö|oe)sung\w*|Sortiment\w*|Marke\w*|Werk\w*|Gruppe|Branche|Arbeit|Anspruch|Fokus)|Sie als)\b")
COMPANY_LINE = re.compile(r"\b(wir|uns|unser\w*|Unternehmen|Firma|Gruppe|Konzern|Familienunternehmen|Hersteller|Anbieter)\b", re.I)
LEGAL = re.compile(r"\b(gmbh|ag|se|kg|kgaa|ohg|ug|co|mbh|e\.?\s?v|gruppe|group|holding|deutschland)\b\.?", re.I)


# ------------------------------------------------------------------------------------------------- words

def fold(text: object) -> str:
    value = str(text or "").casefold()
    for old, new in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        value = value.replace(old, new)
    return value


def stem(word: str) -> str:
    return re.sub(r"(ungen|ung|en|er|e|n|s)$", "", word) if len(word) > 5 else word


def words(text: object) -> set[str]:
    found = set()
    for word in re.findall(r"[a-z0-9][a-z0-9+#.-]*", fold(text)):
        parts = [word] + ([part for part in word.split("-") if part] if "-" in word.strip("-") else [])
        found |= {stem(part.strip(".-")) for part in parts if len(part.strip(".-")) >= 3 and part.strip(".-") not in STOP}
    return found


def _hit(word: str, found: set[str]) -> bool:
    """A word is found as itself or inside a German compound ("Englisch" in "Englischkenntnisse")."""
    return word in found or (len(word) >= 5 and any(len(other) >= 5 and (other.startswith(word) or word.startswith(other))
                                                     for other in found))


def overlap(term: object, text: object) -> float:
    wanted = words(term)
    if not wanted:
        return 0.0
    found = words(text)
    return sum(1 for word in wanted if _hit(word, found)) / len(wanted)


def same(a: object, b: object) -> bool:
    return max(overlap(a, b), overlap(b, a)) >= 0.5


# ------------------------------------------------------------------------------------------------- inputs

def _json(path: Path) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


def _pdf(folder: Path, prefix: str) -> tuple[int, str]:
    """(pages, text of page 1) of the newest PDF of the package with this prefix; (0, "") without one."""
    files = sorted(Path(folder).glob(f"{prefix}*.pdf"), key=lambda path: path.stat().st_mtime)
    if not files:
        return 0, ""
    try:
        from pypdf import PdfReader
        reader = PdfReader(str(files[-1]))
        return len(reader.pages), reader.pages[0].extract_text() or ""
    except Exception:  # noqa: BLE001 - an unreadable PDF is "not checked"
        return 0, ""


def _docx_lines(path: Path) -> list[str]:
    try:
        import docx
        document = docx.Document(str(path))
    except Exception:  # noqa: BLE001
        return []
    lines = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            lines += [cell.text for cell in row.cells]
    return [line.strip() for part in lines for line in str(part).splitlines() if line.strip()]


def _family_text(out: Path | None) -> str:
    try:
        text = (Path(out) / "job.md").read_text(encoding="utf-8")
    except (OSError, TypeError):
        return ""
    match = re.search(r"## 5\..*?\n(.*?)(?:\n## 6\.|\Z)", text, re.S)
    return match.group(1) if match else ""


def reader_requirements(ad: str, manifest: Mapping[str, Any], context: Mapping[str, Any] | None) -> list[str]:
    """The must-haves the app's own reader finds in the ad (no model)."""
    try:
        from . import atsmatch, chance, keywords
        cv_data = (context or {}).get("cv_data") or {}
        extraction = keywords.extract(ad, str(manifest.get("title") or ""), str(manifest.get("employer") or ""),
                                      tools=[str(skill) for skill in cv_data.get("skills") or []])
        found = atsmatch.match(extraction, (context or {}).get("facts") or [], cv_data=cv_data)
        return [rows[0].keyword.term for rows in chance._must_groups(found).values() if rows]
    except Exception:  # noqa: BLE001 - the comparison then shows Claude's and the check's lists only
        return []


def _sentences(letter: Mapping[str, Any]) -> list[tuple[int, str]]:
    from .agentwriter import sentences
    return [(number, sentence) for number, paragraph in enumerate(letter.get("paragraphs") or [])
            for sentence in sentences(str(paragraph))]


# ------------------------------------------------------------------------------------------------- the record

def compare(claude: Sequence[str], reader: Sequence[str], check: Sequence[str]) -> dict[str, Any]:
    """a. The three lists side by side, and what only one side found."""
    def only(mine: Sequence[str], *others: Sequence[str]) -> list[str]:
        return [term for term in mine if not any(same(term, other) for group in others for other in group)]
    return {"claude": list(claude), "reader": list(reader), "check": list(check),
            "only_claude": only(claude, reader, check), "only_reader": only(reader, claude, check),
            "only_check": only(check, claude, reader)}


def cv_terms(has: Sequence[Mapping[str, Any]], cv_lines: Sequence[str]) -> dict[str, bool]:
    """Each requirement she has: True when the CV writes it as her supported experience (exact or synonym; the one
    classifier, jobfilter.occurrence)."""
    from . import occurrence
    return {str(item.get("term") or ""): occurrence.covered(item, cv_lines)
            for item in has if str(item.get("term") or "").strip()}


def build(folder: Path, config, context: Mapping[str, Any] | None = None) -> dict[str, Any]:
    from .agentwriter import _applied_for, ad_text, clean_title, current_letter, current_out, letter_words
    checked_at = time.time()
    folder = Path(folder)
    manifest = _json(folder / "application.json")
    out = current_out(folder)
    letter = current_letter(folder)
    if not letter or out is None:
        return {}
    requirements = [item for item in (_json(out / "keywords.json") or {}).get("requirements") or [] if isinstance(item, dict)]
    cv_changes = _json(out / "cv_changes.json") or {}
    applied = _json(out / "cv_applied.json") or {}
    fit = _json(folder / "fit_check.json") or {}
    ad, _ = ad_text(folder)
    # A question about the application (salary, start date) is a fact of the letter (letter_facts), not a skill.
    requirements = [item for item in requirements if not (SALARY_ASKED.search(str(item.get("term") or ""))
                                                          or START_ASKED.search(str(item.get("term") or "")))]
    # HQ 15 Dec, item 11: the job title goes with every row, so a line that only names the job is never coverage.
    requirements = [{**item, "job_title": str(manifest.get("title") or "")} for item in requirements]
    has = [item for item in requirements if str(item.get("status") or "") in {"she has it", "partly"}]
    missing = [item for item in requirements if str(item.get("status") or "") == "missing"]
    cv_file = folder / str(applied.get("cv_file") or manifest.get("selected_cv") or "")
    cv_lines = _docx_lines(cv_file) if cv_file.is_file() else []
    cv_text = "\n".join(cv_lines)
    sentences = _sentences(letter)
    letter_text = " ".join([str(letter.get("subject") or ""), *map(str, letter.get("paragraphs") or []),
                            str(letter.get("closing") or "")])
    cv_pages, page_one = _pdf(folder, "Lebenslauf")
    letter_pages, _ = _pdf(folder, "Anschreiben")
    checks: dict[str, dict[str, Any]] = {}

    def put(name: str, ok: bool | None, detail: Iterable[str] = ()) -> None:
        checks[name] = {"ok": ok, "what": NAMES[name], "detail": [str(item) for item in detail][:8]}

    # b. Use of every requirement: in the CV in the ad's own words (her line in other words does not count), and the
    # main ones in the letter (HQ's CV review, 2026-12-13: two checks instead of one).
    from . import occurrence
    letter_lines = [sentence for _, sentence in sentences]
    in_cv = cv_terms(has, cv_lines)
    use = []
    for item in has:
        term = str(item.get("term") or "")
        where = next((f"CV: {line}" for line, kind in occurrence.occurrences(item, cv_lines) if kind in occurrence.COVERED), "")
        where = where or next((f"letter: {line}" for line, kind in occurrence.occurrences(item, letter_lines)
                               if kind in occurrence.COVERED), "")
        use.append({"term": term, "status": item.get("status"), "where": where or "nowhere",
                    "cv": occurrence.best(item, cv_lines), "letter": occurrence.best(item, letter_lines)})
    not_in_cv = [term for term, found in in_cv.items() if not found]
    # HQ 14 Dec 14:30 (item 3): targets by rule, on her must-have terms (documented or confirmed).
    counted = numbers(requirements, cv_lines, letter)
    musts_cv = [str(item.get("term") or "") for item in has if item.get("must") and occurrence.allowed(item)]

    def put_number(check: str, name: str, label: str) -> None:
        item = counted[name]
        put(check, item["ok"] if cv_lines or check.startswith("letter") else None,
            [f"{item['covered']} of {item['of']} {label} ({round((item['share'] or 0) * 100)} %, target "
             f"{round(item['target'] * 100)} %)"] + [f"not there: {term}" for term in item["missing"]])

    put_number("keywords_cv", "cv_musts", "must-haves she has, anywhere in the CV")
    put_number("cv_preferred", "cv_preferred", "preferred terms she has, anywhere in the CV")
    main_terms = [str(term) for term in fit.get("requirements") or []]
    letter_terms = [str(item.get("term") or "") for item in has
                    if not main_terms or any(same(item.get("term"), term) for term in main_terms)][:5]
    def language_named(term: str) -> bool:
        return False   # HQ 15 Dec, item 11 (review 2 P0-C): no shortcut; a language counts like every term
    by_term = {str(item.get("term") or ""): item for item in has}
    not_in_letter = [term for term in letter_terms if not occurrence.covered(by_term.get(term, {"term": term}), letter_lines)
                     and not language_named(term)]
    put("keywords_letter", not not_in_letter if letter_terms else None,
        [f"{len(letter_terms) - len(not_in_letter)} of {len(letter_terms)} in the letter"]
        + [f"not in the letter: {term}" for term in not_in_letter])
    # A term the frozen table does not allow, written as her experience (one classifier, HQ review P0.3).
    from .reqtable import approved_facts
    approved = approved_facts(config)
    # Verbatim source lines can contain incidental ad fragments. The writing trace still checks station and scope.
    documented = [fact.text for fact in approved if fact.level == "applied" and fact.source in {"cv", "ledger"}]
    # 2026-12-17: what her confirmed records carry is not invented, whatever the table's keyword match said.
    hers_applied = "\n".join(fact.text for fact in approved if fact.level == "applied")
    # Her approved family CV is hers too (real run 2026-12-19: "Angebots- und Konditionsgestaltung" stands in her
    # approved CV version and blocked three letters as invented).
    # HQ, release 12: without the lines that list basic knowledge, so "Grundkenntnisse: SEO" in her CV never counts
    # as applied SEO.
    hers_applied += "\n" + "\n".join(item for item in _family_text(out).splitlines()
                                      if not occurrence.BASIC.search(item))
    hers_basic = "\n".join(fact.text for fact in approved if fact.level != "applied")
    claimed = [f"CV: {line}" for line in occurrence.unsupported(requirements, cv_lines, documented_lines=documented,
                                                               her_text=hers_applied, basic_text=hers_basic)]
    claimed += [f"letter: {line}" for line in occurrence.unsupported(requirements, letter_lines, her_text=hers_applied,
                                                                    basic_text=hers_basic)]
    from .reqtable import her_records_text
    claimed += widened(cv_lines, letter_lines, her_records_text(config))   # HQ 15 Dec, item 8
    put("missing_not_claimed", not claimed, claimed)
    # c. CV
    family = _family_text(out)
    changed = [f"order {item.get('where')}: {item.get('text')}" for item in applied.get("applied") or []
               if isinstance(item, dict) and item.get("kind") == "order"]
    changed += [f"wording ({item.get('where')}): „{item.get('from')}“ → „{item.get('to')}“, "
                f"{item.get('reason') or 'no reason given'}" for item in cv_changes.get("replacements") or [] if isinstance(item, dict)]
    if str(cv_changes.get("profile") or "").strip():
        changed.append("profile reworded")
    new = [str(item.get("from") or "") for item in cv_changes.get("replacements") or []
           if isinstance(item, dict) and family and fold(item.get("from")) not in fold(family)]
    # Every new statement was checked against her lines when the CV was made (cv_applied.json "trace"); one that did
    # not trace kept her own line, so the CV holds only traced statements and her own lines.
    traced = [item for item in applied.get("trace") or [] if isinstance(item, dict)]
    kept_untraced = [f"{item.get('where')}: {item.get('text')}" for item in traced if not item.get("ok")
                     and fold(item.get("text")) in fold(cv_text)]
    replaced = [f"{item['where']}: {'; '.join(item.get('why') or [])}" for item in traced if not item.get("ok")]
    put("cv_traced", (not new and not kept_untraced) if (family or traced) else None,
        [f"{sum(1 for item in traced if item.get('ok'))} of {len(traced)} new statements traced"] * bool(traced)
        + [f"not a line of her CV: {line}" for line in new] + [f"untraced in the CV: {line}" for line in kept_untraced]
        + [f"her own line kept ({line})" for line in replaced][:4])
    put("cv_pages", (cv_pages <= 2) if cv_pages else None,
        [f"{cv_pages} page{'s' if cv_pages != 1 else ''}"] if cv_pages else ["no CV PDF yet"])
    main = [str(term) for term in fit.get("requirements") or []]
    main_had = [term for term in main if any(same(term, item.get("term")) for item in has)] or \
        [str(item.get("term")) for item in has if item.get("must")][:5]
    def on_page_one(term: str) -> bool:
        row = next((item for item in has if same(term, item.get("term"))), {"term": term})
        return occurrence.covered(row, page_one.splitlines() or [page_one])
    off_page = [term for term in main_had[:5] if page_one and not on_page_one(term)]
    put("cv_page1", (not off_page) if page_one and main_had else None, [f"not on page 1: {term}" for term in off_page])
    # d. Letter
    count = letter_words(letter)
    length_ok = 170 <= count <= 230 and (letter_pages in {0, 1})
    put("letter_length", length_ok, [f"{count} words"] + ([f"{letter_pages} page{'s' if letter_pages != 1 else ''}"]
                                                          if letter_pages else []))
    first = str((letter.get("paragraphs") or [""])[0])
    title = clean_title(str(manifest.get("title") or ""))
    put("letter_intro", bool(re.search(r"\bich\b", first, re.I)) and (overlap(title, first) >= 0.5 or not words(title)),
        [first[:160]])
    terms = [str(item.get("term") or "") for item in requirements] + main
    ad_words = words(ad)
    tie = next((sentence for number, sentence in sentences if number > 0 and re.search(r"\b(ich|mein\w*)\b", sentence, re.I)
                and len(words(sentence) & ad_words & set().union(*(words(term) for term in terms or [""]))) >= 2), "")
    put("letter_tie", bool(tie), [tie[:200]] if tie else ["no sentence uses two of the ad's own requirement words"])
    long_paragraphs = [f"paragraph {number + 1}: {total} sentences" for number, total in
                       enumerate(sum(1 for index, _ in sentences if index == number) for number in range(len(letter.get("paragraphs") or [])))
                       if total > 3]
    seen, twice = set(), []
    for _, sentence in sentences:
        key = " ".join(sorted(words(sentence)))
        if key and key in seen:
            twice.append(sentence)
        seen.add(key)
    put("letter_form", not long_paragraphs and not twice, long_paragraphs + [f"twice: {sentence}" for sentence in twice])
    facts = []
    recipient = letter.get("recipient") or {}   # a wrong recipient is critical (letter_critical_facts)
    from .agentwriter import _job_brief
    try:
        contact = str((json.loads(_job_brief(out)).get("job") or {}).get("contact_in_ad") or "")
    except ValueError:
        contact = ""
    surname = contact.split()[-1] if contact.split() else ""
    if surname and surname.casefold() not in fold(f"{recipient.get('contact')} {letter.get('greeting')}"):
        facts.append(f"contact person {contact} not named")
    if SALARY_ASKED.search(ad) and (not SALARY_GIVEN.search(letter_text) or "[Gehaltsvorstellung]" in letter_text):
        facts.append("the ad asks for a salary expectation; the letter gives none")
    if START_ASKED.search(ad) and not START_GIVEN.search(letter_text):
        facts.append("the ad asks for the start date; the letter gives none")
    put("letter_facts", not facts, facts)
    # The greeting (HQ 2026-12-13): a contact person named in the address or the ad is greeted by name; after the
    # comma the first word is lower case unless it is a noun.
    from .agentwriter import NOT_NOUNS, greeting_for
    greeting = str(letter.get("greeting") or "")
    named = greeting_for(str(recipient.get("contact") or ""))[0] or greeting_for(contact)[0]
    wrong = []
    person = str(recipient.get("contact") or contact or "").split()
    if named and person and person[-1] not in greeting:
        wrong.append(f"\u201e{greeting}\u201c although the letter names {' '.join(person)}")
    opening = re.match(r"\s*([A-ZÄÖÜ][a-zäöüß]*)\b", first)
    if greeting.rstrip().endswith(",") and opening and opening.group(1).casefold() in NOT_NOUNS:
        wrong.append(f"after the comma: \u201e{opening.group(1)}\u201c (lower case unless a noun)")
    put("letter_greeting", not wrong, wrong)
    # Why this employer: a sentence about the employer with at least two words of the ad's own lines about the company.
    core = " ".join(word for word in LEGAL.sub(" ", str(manifest.get("employer") or "")).split() if len(word) >= 3)
    company_words = set().union(*(words(line) for line in re.split(r"(?<=[.!?])\s+|\n", ad) if COMPANY_LINE.search(line)
                                  or (core and overlap(core, line) >= 0.5)), set()) - words(core)
    why = ""
    for _, sentence in sentences:
        about = EMPLOYER_REF.search(sentence) or (core and overlap(core, sentence) >= 0.5)
        if about and not _applied_for(sentence) and len(words(sentence) & company_words) >= 2:
            why = sentence
            break
    put("letter_employer", bool(why), [why[:200]] if why else ["no sentence about the employer uses the ad's words about it"])
    put("letter_critical_facts", *critical_facts(letter, manifest, ad, config, cv_lines))
    put(*attachment_check(folder))
    # --- HQ 14 Dec afternoon (priority B): where a recruiter looks, and every must-have she has in the letter.
    parts = cv_parts(cv_lines)
    title_words = words(title) - GENERIC_TITLE
    header = parts.get("header") or []
    put("cv_headline", (any(len(words(line) & title_words) >= 1 for line in header[1:4]) if title_words else None)
        if cv_lines else None, [f"headline: {' | '.join(header[1:3])}"[:200], f"title words: {', '.join(sorted(title_words))}"])
    profile_text = " ".join(parts.get("Profil") or [])
    tasks_had = [str(item.get("term") or "") for item in has if str(item.get("status")) == "she has it"
                 and str(item.get("kind") or "") in {"task", "skill", "field"} and (item.get("must") or
                                                                                    str(item.get("priority")) in {"must", "title", "task"})]
    opening = first_sentence(profile_text)
    named = [term for term in tasks_had if occurrence.covered(by_term.get(term, {"term": term}), [opening])]
    wanted = min(3, len(tasks_had))
    put("cv_profile_tasks", (len(named) >= wanted) if tasks_had and cv_lines else None,
        [f"{len(named)} of {wanted} main tasks in the first sentence"] + [f"not in it: {term}" for term in tasks_had[:6]
                                                                          if term not in named][:4])
    skills_text = parts.get("Fachkompetenzen") or []
    tools_had = [str(item.get("term") or "") for item in has if str(item.get("kind") or "") in {"tool", "skill"}]
    off_skills = [term for term in tools_had if not occurrence.covered(by_term.get(term, {"term": term}), skills_text)]
    put("cv_skills", (not off_skills) if tools_had and skills_text else None,
        [f"{len(tools_had) - len(off_skills)} of {len(tools_had)} in the skills block"]
        + [f"not in the skills block: {term}" for term in off_skills])
    profile_change = cv_changes.get("profile")
    profile_written = str(profile_change.get("text") if isinstance(profile_change, Mapping) else profile_change or "").strip()
    profile_kept = bool(profile_written) and any(overlap(sentence, profile_text) >= 0.8
                                                 for sentence in re.split(r"(?<=[.!?])\s+", profile_written) if words(sentence))
    put("cv_profile_new", profile_kept if cv_lines else None,
        ["the writer gave no profile" if not profile_written else "no sentence of the new profile is in the CV"]
        if not profile_kept else [])
    marks = station_marks(config)
    musts_had = [str(item.get("term") or "") for item in has if item.get("must")]
    untied, absent = [], []
    for term in musts_had:
        found = [line for line, kind in occurrence.occurrences(by_term.get(term, {"term": term}), letter_lines)
                 if kind in occurrence.COVERED]
        if not found and not language_named(term):
            absent.append(term)
        elif found and not any(re.search(r"\d", sentence) or any(overlap(mark, sentence) >= 0.5 for mark in marks)
                               or re.search(r"\b(bei|als|in meiner|in der|im Rahmen)\b", sentence) and
                               re.search(r"\b(ich|mein\w*)\b", sentence, re.I) for sentence in found):
            untied.append(term)
    letter_share = (len(musts_had) - len(absent)) / len(musts_had) if musts_had else 1.0
    put("letter_musts", (letter_share >= 0.8) if musts_had else None,
        [f"{len(musts_had) - len(absent)} of {len(musts_had)} in the letter ({letter_share:.0%}, target 80 %)"]
        + [f"not in the letter: {term}" for term in absent] + [f"not tied to a station or result: {term}" for term in untied])
    # A term her applied records carry is no gap of hers (2026-12-17).
    lacking_terms = [item for item in missing if not occurrence.exact(str(item.get("term") or ""), hers_applied)]
    gaps = gap_sentences(sentences, lacking_terms)
    optional = [sentence for sentence, terms in gaps if terms and not any(item.get("must") for item in lacking_terms
                                                                         if str(item.get("term")) in terms)]
    put("letter_gaps", len(gaps) <= 2 and not optional,
        [f"{len(gaps)} gap sentence(s), at most 2"] + [f"not a required gap: {sentence}"[:160] for sentence in optional])
    put_number("cv_exact", "cv_exact", "must-haves she has in the ad's exact wording, anywhere in the CV")
    agency = bool(manifest.get("staffing_agency"))
    at_agency = [sentence for _, sentence in sentences if AGENCY_WORK.search(sentence)] if agency else []
    put("letter_agency", (not at_agency) if agency else None, [f"\u201ebei Ihnen\u201c for the work: {sentence}"[:200]
                                                              for sentence in at_agency])
    in_letter_terms = [str(item.get("term") or "") for item in has if occurrence.covered(item, letter_lines)]
    needs_her = [term for term in not_in_cv if term not in in_letter_terms]
    record = {
        "time": time.strftime("%Y-%m-%dT%H:%M:%S"), "checked_at": checked_at, **verdict(checks),
        "checks": checks, "use": use,
        "keywords": {**compare([str(item.get("term") or "") for item in requirements],
                               reader_requirements(ad, manifest, context), main),
                     "counts": {"in_ad": 0, "found": len(requirements), "has": len(has), "missing": len(missing)}},
        "cv_changes": changed, "cv_pages": cv_pages, "letter_words": count, "letter_pages": letter_pages,
        # HQ 14 Dec afternoon (B.7): per job, the terms she has, in the CV, in the letter, and missing although she
        # has them; a term left after the repair passes is hers to look at.
        "terms": {"has": len(has), "in_cv": len(has) - len(not_in_cv), "musts_has": len(musts_had),
                  "musts_in_letter": len(musts_had) - len(absent), "missing_although_has": not_in_cv + absent,
                  "table": bool((_json(out / "keywords.json") or {}).get("table"))},
        "needs_her": needs_her,
        "coverage": coverage(requirements, cv_lines, letter),
        "numbers": counted,
    }
    lists = record["keywords"]
    lists["counts"]["in_ad"] = len(lists["claude"]) + len(lists["only_reader"]) + len(lists["only_check"])
    fixed_pass = _json(out / "repair.json")
    if fixed_pass:
        record["repair"] = fixed_pass   # the second pass: checks, before, after, tokens (HQ 13 Dec late, item 2)
    from .agentwriter import write_json
    write_json(folder / "quality.json", record)
    return record


LEVELS = {"a1": 1, "a2": 2, "b1": 3, "b2": 4, "c1": 5, "c2": 6}
LEVEL_WORDS = {"verhandlungssicher": 5, "fliessend": 5, "fließend": 5, "muttersprach": 6, "muttersprache": 6}
LANGUAGE_LEVEL = re.compile(r"\b(deutsch|englisch|franz(?:ö|oe)sisch|spanisch|italienisch|russisch|t(?:ü|ue)rkisch|"
                            r"arabisch|persisch|farsi|polnisch|german|english)\w*[^.;,\n]{0,30}?"
                            r"\b([abc][12]|verhandlungssicher|flie(?:ß|ss)end|muttersprach\w*)\b", re.I)
DEGREE = re.compile(r"\b(Bachelor|Master|Diplom|MBA|Promotion|Doktor|Staatsexamen|Magister)\w*", re.I)
NUMBER = re.compile(r"(?<![\w.])\d[\d.,]*\d|(?<![\w.])\d(?![\w])")


def _her_files_text(config) -> str:
    texts = []
    for name in ("cv_data_path", "evidence_path", "applicant_profile_path", "answer_bank_path"):
        path = getattr(config, name, None)
        if path:
            try:
                texts.append(Path(path).read_text(encoding="utf-8"))
            except OSError:
                pass
    return "\n".join(texts)


WIDENING = ("erster Ansprechpartner", "erste Ansprechpartnerin", "Ausbau des Kundenstamms",
             "Ausbau und Pflege des Kundenstamms", "Kampagnenmanagement", "Vertriebsstrategie")


def widened(cv_lines: Sequence[str], letter_lines: Sequence[str], her_text: str) -> list[str]:
    """HQ 15 Dec, item 8 (Codex review 3, P0-5): a wording that says more than her line (first contact, growing the
    customer base, managing campaigns, the sales strategy) counts as a claim without a basis unless her own records
    say it."""
    from . import occurrence
    found = []
    for phrase in WIDENING:
        if her_text and occurrence.exact(phrase, her_text):
            continue
        found += [f"CV: {phrase}: {line}" for line in cv_lines if occurrence.exact(phrase, line)]
        found += [f"letter: {phrase}: {line}" for line in letter_lines if occurrence.exact(phrase, line)]
    return found


def critical_facts(letter: Mapping[str, Any], manifest: Mapping[str, Any], ad: str, config,
                   cv_lines: Sequence[str] = ()) -> tuple[bool | None, list[str]]:
    """P0.4: the facts whose change makes a job critical: the recipient is the employer of the ad; every degree,
    language level and number in the letter (and every degree and language level in the CV) is one of hers or the
    ad's. The letter's date and the CV's dates are set by the program."""
    from .cvdata import load_cv_data
    problems: list[str] = []
    recipient = letter.get("recipient") or {}
    if manifest.get("employer") and not (same(recipient.get("company"), manifest.get("employer"))
                                         or fold(recipient.get("company")).strip() == fold(manifest.get("employer")).strip()):
        problems.append(f"recipient \u201e{recipient.get('company')}\u201c, employer \u201e{manifest.get('employer')}\u201c")
    try:
        cv = load_cv_data(config.cv_data_path) if config is not None else {}
    except Exception:  # noqa: BLE001 - without her CV data the levels are not checked
        cv = {}
    levels: dict[str, int] = {}
    for item in cv.get("languages") or []:
        if isinstance(item, Mapping):
            name = fold(item.get("language") or item.get("name"))[:5]
            level = fold(item.get("level"))
            found = re.search(r"\b([abc][12])\b", level)
            value = LEVELS.get(found.group(1)) if found else next((v for k, v in LEVEL_WORDS.items() if k in level), 0)
            if name:
                levels[name] = max(levels.get(name, 0), value or 0)
    letter_text = " ".join([str(letter.get("subject") or ""), *map(str, letter.get("paragraphs") or []),
                            str(letter.get("closing") or "")])
    for where, text in (("letter", letter_text), ("CV", "\n".join(cv_lines))):
        for found in LANGUAGE_LEVEL.finditer(text):
            name, said = fold(found.group(1))[:5], fold(found.group(2))
            name = {"germa": "deuts", "engli": "engli"}.get(name, name)
            claimed = LEVELS.get(said) or next((v for k, v in LEVEL_WORDS.items() if said.startswith(fold(k)[:8])), 0)
            if name in levels and claimed > levels[name]:
                problems.append(f"{where}: language level above hers: \u201e{found.group(0).strip()}\u201c")
    education = fold(" ".join(" ".join(str(item.get(key) or "") for key in ("degree", "field", "school"))
                              for item in cv.get("education") or [] if isinstance(item, Mapping)))
    if education:
        # "M.Sc." is a Master, "B.A." a Bachelor: the CV data writes the short forms, the letter the words
        # ("Masterarbeit" of her M.Sc. was refused as a degree not hers in the 15 Dec run).
        if re.search(r"\bm\.?\s?(?:sc|a|eng|ed|res)\b\.?|\bmsc\b|master", education):
            education += " master"
        if re.search(r"\bb\.?\s?(?:sc|a|eng|ed)\b\.?|\bbsc\b|bachelor", education):
            education += " bachelor"
        for where, text in (("letter", letter_text), ("CV", "\n".join(cv_lines))):
            for found in DEGREE.finditer(text):
                if fold(found.group(1)) not in education and fold(found.group(1)) not in fold(ad):
                    problems.append(f"{where}: a degree that is not hers: \u201e{found.group(0)}\u201c")
    known = re.sub(r"[.,\s]", "", fold(_her_files_text(config) + "\n" + ad + "\n" + "\n".join(cv_lines)))
    # Years: checked against her dates, independently of the writer's numbers (HQ 15 Dec, item 9; Codex review 4,
    # finding 2): a number of years is allowed only up to the distinct calendar months of her stations.
    from datetime import date
    from .chance import _months
    most = _months([item for item in cv.get("work") or [] if isinstance(item, Mapping)], None, date.today(),
                   half_weight=1.0) / 12 if cv else None
    paragraphs = " ".join(map(str, letter.get("paragraphs") or []))
    for found in NUMBER.finditer(paragraphs):
        value = found.group(0).rstrip(".,")
        after = paragraphs[found.end():found.end() + 20]
        if re.match(r"\s*(?:\+\s*)?jahr", after, re.I):
            try:
                number = float(value.replace(",", "."))
            except ValueError:
                number = 0.0
            if most is not None and number > most:
                problems.append(f"letter: {value} years, but her stations hold {most:.1f} years at most")
            continue
        if re.sub(r"[.,]", "", value) in known:
            continue
        problems.append(f"letter: a number not in her files or the ad: \u201e{value}\u201c")
    if config is None:
        return (not problems[:1]) if problems else None, problems
    return not problems, problems


def attachment_check(folder: Path) -> tuple[str, bool | None, list[str]]:
    """(name, ok, detail) of "every required attachment was uploaded or the form had no place for it", from the
    form's result (form_result.json "files"); not checked while no form was filled."""
    from .formfill import attachments_ok
    result = _json(folder / "form_result.json") or {}
    if "files" not in result:
        return "attachments_uploaded", None, []
    ok, line = attachments_ok(result.get("files") or [])
    return "attachments_uploaded", ok, [line]


def refresh_attachments(folder: Path) -> dict[str, Any] | None:
    """After the form step: the attachment check of the stored quality record again, with its score and line."""
    record = _json(folder / "quality.json")
    if not record or "checks" not in record:
        return None
    name, ok, detail = attachment_check(folder)
    record["checks"][name] = {"ok": ok, "what": NAMES[name], "detail": detail[:8]}
    record.update(verdict(record["checks"]))
    from .agentwriter import write_json
    write_json(folder / "quality.json", record)
    return record


def verdict(checks: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """The record's verdict by severity (P0.4): ok only without a critical or an important failure; the score is
    still reported, never decisive."""
    done = [item for item in checks.values() if item.get("ok") is not None]
    passed = sum(1 for item in done if item["ok"])
    failed = [key for key, item in checks.items() if item.get("ok") is False]
    by = {level: [key for key in failed if SEVERITY.get(key, "important") == level]
          for level in ("critical", "important", "optimisation")}
    order = by["critical"] + by["important"] + by["optimisation"]
    score = passed / len(done) if done else 1.0
    head = (f"BLOCKED, critical: {'; '.join(measured(key, checks[key]) for key in by['critical'])}. "
            if by["critical"] else "")
    rest = [key for key in order if key not in by["critical"]]
    named = "; ".join("[" + SEVERITY.get(key, "important") + "] " + measured(key, checks[key]) for key in rest)
    return {"passed": passed, "checked": len(done), "score": round(score, 3),
            "ok": not by["critical"] and not by["important"], "blocked": bool(by["critical"]),
            "severity": by, "failed": order,
            "not_checked": [key for key, item in checks.items() if item.get("ok") is None],
            "line": head + f"{passed} of {len(done)} checks passed" + (f"; failed: {named}" if rest else "")}


def rank_key(record: Mapping[str, Any]) -> tuple:
    """HQ review P1.5: how a version of the letter and CV ranks, higher is better: no critical failure, fewest
    unsupported statements, must-have coverage, fewest important failures (there is no separate language checker; its
    faults show as important failures), exact and by-meaning coverage, then the total score."""
    checks = record.get("checks") or {}
    numbers_ = record.get("numbers") or {}

    def share(name: str) -> float:
        value = (numbers_.get(name) or {}).get("share")
        return float(value) if isinstance(value, (int, float)) else 0.0
    unsupported = sum(len(checks.get(name, {}).get("detail") or []) for name in ("missing_not_claimed", "cv_traced")
                      if checks.get(name, {}).get("ok") is False)
    severity = record.get("severity") or {}
    return (0 if record.get("blocked") else 1, -unsupported, share("cv_musts") + share("letter_musts"),
            -len(severity.get("important") or []), share("cv_exact"), share("cv_terms"),
            float(record.get("score") or 0.0))


def measured(name: str, check: Mapping[str, Any]) -> str:
    """A failed check with what was measured, so she and HQ see whether the letter or the check is wrong."""
    detail = [str(item) for item in check.get("detail") or [] if str(item).strip()]
    shown = ", ".join(item if len(item) <= 90 else item[:87] + "..." for item in detail[:3])
    return NAMES[name] + (f" ({shown}{', ...' if len(detail) > 3 else ''})" if shown else "")


def load(folder: Path) -> dict[str, Any]:
    return _json(Path(folder) / "quality.json") or {}


# ------------------------------------------------------------------------------------------------- f. one reading

REVIEW_PROMPT = ("Du bist Personalerin. Lies Stellenanzeige, Lebenslauf-Änderungen und Anschreiben einer Bewerberin. "
                 "Schreibe genau zwei kurze Zeilen auf Deutsch: was dir sofort auffällt (stark oder schwach). Keine "
                 "Einleitung.\n\n# Stelle\n{title} bei {employer}\n\n# Anzeige (Auszug)\n{ad}\n\n# Lebenslauf: Änderungen\n"
                 "{cv}\n\n# Anschreiben\n{letter}")


def two_lines(answer: Any) -> list[str]:
    """Two plain lines from Sonnet's answer, whatever its shape (HQ's run: raw JSON such as {"zeilen": [...]} and a
    ```json block reached Today.md)."""
    text = str(answer or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.M).strip()
    value: Any = None
    try:
        value = json.loads(text)
    except ValueError:
        match = re.search(r"[\[{].*[\]}]", text, re.S)
        if match:
            try:
                value = json.loads(match.group(0))
            except ValueError:
                value = None

    def strings(item: Any) -> list[str]:
        if isinstance(item, str):
            return [item]
        if isinstance(item, Mapping):
            return [part for inner in item.values() for part in strings(inner)]
        if isinstance(item, (list, tuple)):
            return [part for inner in item for part in strings(inner)]
        return []

    found = strings(value) if value is not None else text.splitlines()
    lines = [re.sub(r"^\s*(?:[-*\u2022]|\d+[.)])\s*", "", str(line)).strip().strip('"') for line in found]
    return [line for line in lines if line and not re.fullmatch(r"[\[\]{}(),]+", line)][:2]


def pick(records: Mapping[str, Mapping[str, Any]], count: int = 3) -> list[str]:
    """The three weakest and the three best applications of a run (each once)."""
    ranked = sorted((item for item in records.items() if item[1]), key=lambda item: (item[1].get("score", 1), item[0]))
    chosen = [key for key, _ in ranked[:count]] + [key for key, _ in ranked[::-1][:count]]
    return list(dict.fromkeys(chosen))


def review(folders: Mapping[str, Path], records: Mapping[str, Mapping[str, Any]], config, *, ask=None) -> list[dict[str, Any]]:
    """Six short Claude Sonnet requests (quality_review: true); for her and for HQ. Never stops a run."""
    if not getattr(config, "quality_review", True):
        return []
    from .agentwriter import _her_folder, ad_text, current_letter
    from .claude_writer import ask_claude
    ask = ask or ask_claude
    found = []
    for application_id in pick(records):
        folder = Path(folders[application_id])
        manifest = _json(folder / "application.json")
        letter = current_letter(folder)
        prompt = REVIEW_PROMPT.format(
            title=manifest.get("title") or "", employer=manifest.get("employer") or "", ad=ad_text(folder)[0][:3000],
            cv="\n".join(records[application_id].get("cv_changes") or ["unverändert"]),
            letter="\n\n".join(map(str, letter.get("paragraphs") or [])))
        try:
            answer = ask(prompt, model=str(getattr(config, "letter_model", "") or "sonnet"), purpose="quality review",
                         usage_path=_her_folder(config) / "out" / "quality_usage.jsonl")
        except Exception as error:  # noqa: BLE001
            answer = f"(not read: {str(error)[:120]})"
        lines = two_lines(answer)
        found.append({"id": application_id, "employer": manifest.get("employer"), "title": manifest.get("title"),
                      "score": records[application_id].get("line"), "lines": lines})
    return found


def term_counts(table: Sequence[Mapping[str, Any]], cv_lines: Sequence[str], letter: Mapping[str, Any] | None) -> dict[str, Any]:
    """HQ 14 Dec (B.7 and the 14:30 addition): her terms by class; of the documented and confirmed ones, CV coverage
    by meaning and in the ad's exact wording (headline, profile or skills), letter coverage of the must-haves; gap
    sentences in the letter; statements without a basis (a missing, inferred or unknown term written as experience)."""
    from collections import Counter
    from . import occurrence
    sentences = _sentences(letter or {})
    texts = [sentence for _, sentence in sentences]
    classes = Counter(str(item.get("class") or ("documented" if item.get("status") in {"she has it", "partly"} else "unknown"))
                      for item in table)
    hers = [item for item in table if str(item.get("class") or "documented") in {"documented", "confirmed"}
            and str(item.get("status")) in {"she has it", "partly"}]
    in_cv = cv_terms(hers, cv_lines)
    parts = cv_parts(cv_lines)
    head = [*(parts.get("header") or [])[1:4], *(parts.get("Profil") or []), *(parts.get("Fachkompetenzen") or [])]
    exact = [str(item.get("term")) for item in hers
             if any(kind == "exact_experience" for _, kind in occurrence.occurrences(item, head))]
    musts = [str(item.get("term") or "") for item in hers if item.get("must")]
    in_letter = [str(item.get("term") or "") for item in hers if item.get("must") and occurrence.covered(item, texts)]
    lacking = [item for item in table if str(item.get("status")) == "missing"]
    unfounded = [f"CV: {line}" for line in occurrence.unsupported(table, cv_lines)]
    unfounded += [f"letter: {line}" for line in occurrence.unsupported(table, texts)]
    missing = [term for term, found in in_cv.items() if not found]
    missing += [term for term in musts if term not in in_letter and term not in missing]
    return {"classes": dict(classes), "has": len(hers), "in_cv": sum(in_cv.values()), "in_cv_exact": len(exact),
            "musts_has": len(musts), "musts_in_letter": len(in_letter),
            "gap_sentences": len(gap_sentences(sentences, lacking)), "without_basis": sorted(set(unfounded))[:10],
            "missing_although_has": missing}


def _applied_for_sentence(sentence: str) -> bool:
    from .agentwriter import _applied_for
    return _applied_for(sentence)


TRANSFER = re.compile(r"\b(übertrag\w*|uebertrag\w*|vergleichbar\w*|ähnlich\w*|aehnlich\w*)\b", re.I)
AD_TERMS = {"must", "title", "task", "nice"}


TARGETS = {"cv_musts": 0.95, "cv_exact": 0.85, "cv_preferred": 0.75, "letter_musts": 0.80}


def numbers(table: Sequence[Mapping[str, Any]], cv_lines: Sequence[str], letter: Mapping[str, Any] | None) -> dict[str, Any]:
    """HQ review 14 Dec 21:00, P0.2: each number with its numerator and denominator, the frozen table the only
    denominator, the one classifier the only judge. "Anywhere" is the whole CV, the stations' bullets included; the
    introduction (headline, profile, skills) is a number of its own."""
    from . import occurrence
    texts = [sentence for _, sentence in _sentences(letter or {})]
    parts = cv_parts(cv_lines)
    intro = [*(parts.get("header") or [])[1:4], *(parts.get("Profil") or []), *(parts.get("Fachkompetenzen") or [])]
    rows = [item for item in table if str(item.get("term") or "").strip()]
    hers = [item for item in rows if occurrence.allowed(item)]
    musts = [item for item in hers if item.get("must")]
    preferred = [item for item in hers if not item.get("must")]

    def count(items: Sequence[Mapping[str, Any]], test, target: float | None = None) -> dict[str, Any]:
        found = [str(item.get("term")) for item in items if test(item)]
        share = round(len(found) / len(items), 3) if items else None
        result = {"covered": len(found), "of": len(items), "share": share,
                  "missing": [str(item.get("term")) for item in items if str(item.get("term")) not in found][:12]}
        if target is not None:
            result["target"] = target
            result["ok"] = None if share is None else share >= target
        return result

    def exact_anywhere(item: Mapping[str, Any], lines: Sequence[str]) -> bool:
        return any(kind == "exact_experience" for _, kind in occurrence.occurrences(item, lines))

    return {"cv_terms": count(hers, lambda item: occurrence.covered(item, cv_lines)),
            "cv_musts": count(musts, lambda item: occurrence.covered(item, cv_lines), TARGETS["cv_musts"]),
            "cv_exact": count(musts, lambda item: exact_anywhere(item, cv_lines), TARGETS["cv_exact"]),
            "cv_preferred": count(preferred, lambda item: occurrence.covered(item, cv_lines), TARGETS["cv_preferred"]),
            "cv_all_ad_terms": count(rows, lambda item: occurrence.covered(item, cv_lines)),
            "cv_intro_musts": count(musts, lambda item: occurrence.covered(item, intro)),
            "cv_intro_exact": count(musts, lambda item: exact_anywhere(item, intro)),
            "letter_musts": count(musts, lambda item: occurrence.covered(item, texts), TARGETS["letter_musts"]),
            # HQ 15 Dec, item 11 (review 2 P0-D): exact supported overall, and exact in the employment history alone
            "cv_exact_all": count(hers, lambda item: exact_anywhere(item, cv_lines)),
            "cv_exact_history": count(musts, lambda item: exact_anywhere(item, parts.get("Berufserfahrung") or []))}


def numbers_line(data: Mapping[str, Any]) -> str:
    def part(name: str, label: str) -> str:
        item = data.get(name) or {}
        return f"{label} {item.get('covered', 0)}/{item.get('of', 0)}"
    return "; ".join([part("cv_musts", "CV must-haves"), part("cv_exact", "exact"), part("cv_preferred", "preferred"),
                      part("cv_all_ad_terms", "all ad terms"), part("cv_intro_musts", "intro"),
                      part("letter_musts", "letter must-haves")])


def coverage(table: Sequence[Mapping[str, Any]], cv_lines: Sequence[str], letter: Mapping[str, Any] | None) -> dict[str, Any]:
    """HQ 14 Dec 15:20 (item 1): coverage against two denominators, CV and letter apart, so a high share of her terms
    cannot hide a low share of the ad's. (a) the terms she has (documented, confirmed); (b) all requirement and task
    terms of the ad, and its must-haves alone. A term named only in a gap sentence never counts as covered. Also: the
    transferable terms presented as transferable, and the enrichment potential (inferred and unknown terms a yes
    from her would turn into coverage)."""
    from . import occurrence
    sentences = _sentences(letter or {})
    texts = [sentence for _, sentence in sentences]
    rows = [item for item in table if str(item.get("priority") or "must") in AD_TERMS or item.get("must")]

    def hers(item: Mapping[str, Any]) -> bool:
        return str(item.get("class") or "documented") in {"documented", "confirmed"} and \
            str(item.get("status")) in {"she has it", "partly"}

    def in_cv(item: Mapping[str, Any]) -> bool:
        return occurrence.covered(item, cv_lines)

    def in_letter(item: Mapping[str, Any]) -> bool:
        return occurrence.covered(item, texts)

    def share(items: Sequence[Mapping[str, Any]], test) -> dict[str, Any]:
        found = sum(1 for item in items if test(item))
        return {"covered": found, "of": len(items), "share": round(found / len(items), 3) if items else None}

    mine = [item for item in rows if hers(item)]
    musts = [item for item in rows if item.get("must")]
    transferable = [item for item in rows if str(item.get("class")) == "transferable"]
    shown = [item for item in transferable if occurrence.best(item, [*cv_lines, *texts]) == "transferable"]
    potential = [str(item.get("term")) for item in rows if str(item.get("class")) in {"inferred", "unknown"}]
    return {"cv": {"hers": share(mine, in_cv), "all": share(rows, in_cv), "musts": share(musts, in_cv)},
            "letter": {"hers": share([item for item in mine if item.get("must")], in_letter),
                       "all": share(rows, in_letter), "musts": share(musts, in_letter)},
            "transferable": {"shown_as_transferable": len(shown), "of": len(transferable)},
            "enrichment_potential": {"terms": len(potential), "musts": sum(1 for item in rows if item.get("must")
                                                                             and str(item.get("class")) in {"inferred", "unknown"}),
                                     "examples": potential[:8]}}


def coverage_line(data: Mapping[str, Any]) -> str:
    """One line for Today.md: CV and letter against her terms and against all of the ad's."""
    def pct(part: Mapping[str, Any] | None) -> str:
        value = (part or {}).get("share")
        return "-" if value is None else f"{round(value * 100)} %"
    cv, letter = data.get("cv") or {}, data.get("letter") or {}
    potential = data.get("enrichment_potential") or {}
    return (f"CV: her terms {pct(cv.get('hers'))}, all ad terms {pct(cv.get('all'))}, must-haves {pct(cv.get('musts'))}; "
            f"letter: her must-haves {pct(letter.get('hers'))}, all {pct(letter.get('all'))}, must-haves "
            f"{pct(letter.get('musts'))}; a yes from her could add {potential.get('terms', 0)} term(s)")
