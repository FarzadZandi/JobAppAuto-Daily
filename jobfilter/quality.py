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
NAMES = {"keywords_cv": "every requirement she has appears in the CV, in the ad's words",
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
         "attachments_uploaded": "every required attachment was uploaded or the form had no place for it"}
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
    """Each requirement she has: True when the CV names it in the ad's words (term overlap, not her line's words)."""
    return {str(item.get("term") or ""): any(overlap(str(item.get("term") or ""), line) >= 0.5 for line in cv_lines)
            for item in has if str(item.get("term") or "").strip()}


def build(folder: Path, config, context: Mapping[str, Any] | None = None) -> dict[str, Any]:
    from .agentwriter import _applied_for, ad_text, clean_title, current_letter, current_out, letter_words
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
    in_cv = cv_terms(has, cv_lines)
    use = []
    for item in has:
        term = str(item.get("term") or "")
        where = next((f"CV: {cv_line}" for cv_line in cv_lines if overlap(term, cv_line) >= 0.5), "")
        where = where or next((f"letter: {sentence}" for _, sentence in sentences if overlap(term, sentence) >= 0.5), "")
        use.append({"term": term, "status": item.get("status"), "where": where or "nowhere"})
    not_in_cv = [term for term, found in in_cv.items() if not found]
    put("keywords_cv", not not_in_cv if has else None,
        [f"{len(has) - len(not_in_cv)} of {len(has)} in the CV"] + [f"not in the CV: {term}" for term in not_in_cv])
    main_terms = [str(term) for term in fit.get("requirements") or []]
    letter_terms = [str(item.get("term") or "") for item in has
                    if not main_terms or any(same(item.get("term"), term) for term in main_terms)][:5]
    def language_named(term: str) -> bool:
        # A language level above hers is never asked for: naming the language with her real level counts
        # ("sehr gute Deutschkenntnisse" with B2; HQ 13 Dec night, 4c).
        found = LANGUAGE.search(fold(term))
        return bool(found) and any(found.group(1)[:5] in fold(sentence) for _, sentence in sentences)
    not_in_letter = [term for term in letter_terms if not any(overlap(term, sentence) >= 0.5 for _, sentence in sentences)
                     and not language_named(term)]
    put("keywords_letter", not not_in_letter if letter_terms else None,
        [f"{len(letter_terms) - len(not_in_letter)} of {len(letter_terms)} in the letter"]
        + [f"not in the letter: {term}" for term in not_in_letter])
    claimed = []
    for item in missing:
        term = str(item.get("term") or "")
        claimed += [f"CV: {cv_line}" for cv_line in cv_lines if overlap(term, cv_line) >= 0.6]
        claimed += [f"letter: {sentence}" for _, sentence in sentences
                    if overlap(term, sentence) >= 0.6 and not LEARN.search(sentence) and not _applied_for(sentence)]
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
        line = next((str(item.get("her_line") or "") for item in has if same(term, item.get("term"))), "")
        return overlap(term, page_one) >= 0.5 or bool(line and overlap(line, page_one) >= 0.6)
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
    recipient = letter.get("recipient") or {}
    if not (same(recipient.get("company"), manifest.get("employer"))
            or fold(recipient.get("company")).strip() == fold(manifest.get("employer")).strip()):   # "AB SE" = "AB SE"
        facts.append(f"recipient „{recipient.get('company')}“, employer „{manifest.get('employer')}“")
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
    put(*attachment_check(folder))
    done = [item for item in checks.values() if item["ok"] is not None]
    passed = sum(1 for item in done if item["ok"])
    failed = [name for name, item in checks.items() if item["ok"] is False]
    score = passed / len(done) if done else 1.0
    record = {
        "time": time.strftime("%Y-%m-%dT%H:%M:%S"), "passed": passed, "checked": len(done), "score": round(score, 3),
        "ok": score >= PASS, "failed": failed, "not_checked": [name for name, item in checks.items() if item["ok"] is None],
        "line": f"{passed} of {len(done)} checks passed" + (f"; failed: {'; '.join(measured(name, checks[name]) for name in failed)}"
                                                          if failed else ""),
        "checks": checks, "use": use,
        "keywords": {**compare([str(item.get("term") or "") for item in requirements],
                               reader_requirements(ad, manifest, context), main),
                     "counts": {"in_ad": 0, "found": len(requirements), "has": len(has), "missing": len(missing)}},
        "cv_changes": changed, "cv_pages": cv_pages, "letter_words": count, "letter_pages": letter_pages,
    }
    lists = record["keywords"]
    lists["counts"]["in_ad"] = len(lists["claude"]) + len(lists["only_reader"]) + len(lists["only_check"])
    fixed_pass = _json(out / "repair.json")
    if fixed_pass:
        record["repair"] = fixed_pass   # the second pass: checks, before, after, tokens (HQ 13 Dec late, item 2)
    from .agentwriter import write_json
    write_json(folder / "quality.json", record)
    return record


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
    checks = record["checks"]
    done = [item for item in checks.values() if item.get("ok") is not None]
    passed = sum(1 for item in done if item["ok"])
    failed = [key for key, item in checks.items() if item.get("ok") is False]
    score = passed / len(done) if done else 1.0
    record.update({"passed": passed, "checked": len(done), "score": round(score, 3), "ok": score >= PASS, "failed": failed,
                   "not_checked": [key for key, item in checks.items() if item.get("ok") is None],
                   "line": f"{passed} of {len(done)} checks passed" + (f"; failed: {'; '.join(measured(key, checks[key]) for key in failed)}"
                                                                      if failed else "")})
    from .agentwriter import write_json
    write_json(folder / "quality.json", record)
    return record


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
