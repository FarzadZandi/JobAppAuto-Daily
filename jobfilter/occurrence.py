"""One classifier for every occurrence of an ad term in the CV or the letter (HQ review 14 Dec 21:00, P0.3).

Every check of the quality record, every repair decision and every report asks this module, so they cannot differ.
Each place a term stands is exactly one of:

- exact_experience: the ad's own wording, written as her experience, and the frozen table allows it;
- synonym_experience: another wording of the same term (the canonical name, or most of a multi-word term's words),
  written as her experience, and the table allows it;
- transferable: written as transferable or comparable experience ("übertragbar", "vergleichbar");
- future_intention: what she wants to learn or take on;
- explicit_gap: a sentence that says she does not have it;
- requirement_or_title: the employer's requirement or the job title (the sentence about the job she applies for);
- unsupported_claim: written as her experience although the frozen table does not allow it;
- absent: not there.

Only the first two count as coverage. Terms are found on word boundaries: a short term (SAP, CRM, PR, BI, Excel) is
found only as its own word, never inside another word; a longer single word is also found at the start of a German
compound ("Englisch" in "Englischkenntnisse"). No model.
"""
from __future__ import annotations

import re
from typing import Any, Iterable, Mapping, Sequence

CLASSES = ("exact_experience", "synonym_experience", "transferable", "future_intention", "explicit_gap",
           "requirement_or_title", "unsupported_claim", "absent")
COVERED = {"exact_experience", "synonym_experience"}
ALLOWED_CLASSES = {"documented", "confirmed"}
GAP = re.compile(r"\b(nicht vorweisen|bisher nicht|noch nicht|noch keine|keine (?:Erfahrung|Kenntnisse|Praxis)|"
                 r"fehlt mir|fehlen mir|nicht über)\b", re.I)
LEARN = re.compile(r"\b(lernen|lerne|einarbeiten|einzuarbeiten|vertiefen|aneignen|anzueignen|kennenlernen|aufbauen|"
                   r"weiterentwickeln|erweitern|ausbauen|m(?:ö|oe)chte|w(?:ü|ue)rde gern|bereit|motiviert|"
                   r"freue mich darauf|Interesse)\b", re.I)
# Release 7 blocker (Codex, 16 Dec): "einbringen" alone is no intention ("konnte ich meine SAP-Erfahrung einbringen" is a
# claim). A wish is a sentence whose own intention verb governs "einbringen", with no past form in it; only then do its
# later clauses ("..., die Aufbereitung von Daten ... einbringen") count as intention.
WISH = re.compile(r"\b(?:m(?:ö|oe)chte|w(?:ü|ue)rde\s+(?:ich\s+)?gern\w*|werde|will)\b.*\b(?:einbringen|einzubringen)\b"
                  # What she would do in the new job (real run 2026-12-19, five letters blocked): "Diese Erfahrung bringe
                  # ich bei Ihrem Kunden gern in die Auftragserfassung ... ein", "übertrage ich gern auf Ihre Aufgaben:
                  # Angebotskalkulation, Auftragsabwicklung ...", "gern einsetzen". The terms after the verb are the tasks
                  # she wants to take on; a term before it ("Meine SAP-Erfahrung bringe ich ...") stays a claim.
                  r"|\bbringe\s+ich\b.*\bgerne?\b.*\bein\b|\b(?:ü|ue)bertrage\s+ich\s+gerne?\s+auf\b.*"
                  r"|\bgerne?\b.*\b(?:einbringen|einsetzen|einzusetzen|einzubringen|übertragen|uebertragen)\b", re.I | re.S)
PAST = re.compile(r"\b(?:konnte\w*|habe|hat|hatte\w*|durfte\w*|eingebracht|war|wurde\w*)\b", re.I)
TRANSFER = re.compile(r"\b(übertrag\w*|uebertrag\w*|vergleichbar\w*|ähnlich\w*|aehnlich\w*)\b", re.I)
REQUIREMENT = re.compile(r"\b(bewerbe|Bewerbung|Stelle|Position|Sie suchen|suchen Sie|Ihre Anforderung\w*|"
                         r"Ihrer Anzeige|Ihre Anzeige|ausgeschrieben\w*|gefordert\w*|verlangt\w*|wünschen Sie)\b")
BASIC = re.compile(r"\b(Grundkenntnisse\w*|Basiskenntnisse\w*|grundlegende\w*|Grundlagen)\b", re.I)
SHORT = 6   # a term of fewer letters (SAP, CRM, PR, BI, Excel) is only found as its own word


def fold(text: object) -> str:
    value = str(text or "").casefold()
    for old, new in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        value = value.replace(old, new)
    return " ".join(re.sub(r"[‐-―\-/_]+", " ", value).split())


def _pattern(term: str) -> re.Pattern | None:
    wanted = fold(term)
    if not wanted:
        return None
    body = r"\s*".join(re.escape(part) for part in wanted.split())
    if wanted == "anfragen":
        body = r"(?:kunden)?anfragen"
    # Compounds only for a single word of at least SHORT letters ("Englisch" in "Englischkenntnisse").
    # Qualität by itself is not a claim about quality when it only prefixes
    # a distinct activity such as Qualitätsprüfungen or Qualitätsmanagement.
    tail = r"\w*" if " " not in wanted and len(wanted) >= SHORT and wanted != "qualitaet" else ""
    return re.compile(rf"(?<![\w+#.]){body}{tail}(?![\w+#])")


def exact(term: object, text: object) -> bool:
    """The ad's own wording stands in the text, on word boundaries."""
    pattern = _pattern(str(term or ""))
    return bool(pattern and pattern.search(fold(text)))


def _content_words(text: object) -> list[str]:
    from .quality import STOP
    return [word for word in re.findall(r"[a-z0-9][a-z0-9+#]*", fold(text)) if len(word) >= 4 and word not in STOP]


def synonym(row: Mapping[str, Any], text: object) -> bool:
    """Another wording of the term: its canonical name or listed synonyms on word boundaries, or, for a term of
    two content words or more, most of them (each on word boundaries or at the start of a compound)."""
    for other in [row.get("canonical"), *(row.get("synonyms") or [])]:
        if other and fold(other) != fold(row.get("term")) and exact(other, text):
            return True
    wanted = _content_words(row.get("term"))
    if len(wanted) < 2:
        return False
    folded = fold(text)

    def there(word: str) -> bool:
        return bool(re.search(rf"(?<!\w){re.escape(word[:max(SHORT, len(word) - 3)])}", folded))
    # HQ 15 Dec, item 11 (review 3 P1-8): a combined requirement is split into atomic rows (reqtable.split), so one
    # component never earns the whole; a multi-word term needs all of its content words.
    return all(there(word) for word in wanted)


def allowed(row: Mapping[str, Any]) -> str:
    """What the frozen table allows: "experience", "basic" (only as basic knowledge) or "" (never as experience)."""
    if str(row.get("class") or "") not in ALLOWED_CLASSES:   # no class: never documented by default (item 5)
        return ""
    if row.get("may_claim_qualification") is False:
        return "actual_qualification"
    status = str(row.get("status") or "")
    return "experience" if status == "she has it" else "basic" if status == "partly" else ""


CLAUSE = re.compile(r"\s*;\s*|\s*:(?!\s*" + "(?i:" + BASIC.pattern + r"))\s*|(?<=[.!?])\s+|,\s+(?=(?:und|aber|sowie|wobei|während|da|weil|die|der|das|was)\b)")
BASIC_LABEL = re.compile(r"(\b(?:Grundkenntnisse|Basiskenntnisse|Grundlagen))\s*:", re.I)


def _title_form(text: str) -> str:
    text = re.sub(r"\([^)]*\)|\b[mwdfx](?:/[mwdfx])+\b|\*in\b|:in\b", " ", fold(text))
    return " ".join(re.sub(r"(?<=er)in\b", "", word) for word in re.findall(r"[\w-]+", text))


def _headline_title(term: str, line: str, title: str) -> bool:
    """15 Dec run: "Mitarbeiterin Vertriebsinnendienst · Kundenbetreuung" as the CV headline for the ad title
    "Mitarbeiter Vetriebsinnendienst (m/w/d)" (the ad's typo). A short headline part that is the title, nearly
    letter for letter, names the job; it is no claim of experience."""
    from difflib import SequenceMatcher
    if len(str(line).split()) > 8:
        return False
    wanted = _title_form(title)
    for part in re.split(r"\s*[·|/•]\s*|\s+-\s+", str(line)):
        if not fold(term) or fold(term) not in fold(part) and not synonym({"term": term}, part):
            continue
        if wanted and SequenceMatcher(None, _title_form(part), wanted).ratio() >= 0.9:
            return True
    return False


_YOUR = re.compile(r"\b(?:ihr|ihre|ihres|ihrem|ihren|ihrer|eure[rmns]?|euer|dein\w*)\s+(?:[a-zäöüß-]+\s+){0,2}?([a-zäöüß-]+)", re.I)


def _employers_own(term: str, line: str) -> bool:
    """The term names the employer's own thing, not her experience: "Ihres Einkaufs", "Ihrem Vertriebsteam", "Ihre
    globale Beschaffung" (2026-12-18, an employer: a sentence about the employer's purchasing blocked a true letter)."""
    words = [word for word in re.findall(r"[a-zäöüß]+", fold(term)) if len(word) >= 5]
    if not words:
        return False
    for match in _YOUR.finditer(fold(line)):
        span = fold(line)[match.start():match.end()]
        if any(re.search(rf"(?<![a-z]){re.escape(word[:5])}", span) for word in words):
            return True
    return False


_MOTIVE = re.compile(r"\b(?:reizt mich|mich reizt|spricht mich|mich spricht|begeistert mich|mich begeistert|interessiert mich|"
                     r"mich interessiert|ueberzeugt mich|mich ueberzeugt|gefaellt mir|mir gefaellt|interessiere ich mich|"
                     r"ich interessiere mich|ich begeistere mich|begeistere ich mich)\b")
_DEEDS = (r"(?:habe|hatte|war|bin|arbeitete|verantwortete|leitete|betreute|fuehrte|entwickelte|baute|steuerte|"
          r"koordinierte|setzte|analysierte|begleitete|erstellte|pflegte|gewann|verhandelte|bearbeitete|organisierte)")
_OWN_DEED = re.compile(rf"\b(?:ich|mein\w*)\b[^.!?]{{0,80}}\b{_DEEDS}\b|\b{_DEEDS}\s+ich\b")


def _motive(line: str) -> bool:
    """A sentence on why this job or employer appeals to her ("Mich spricht an, dass Beispiel Media ...") names the
    employer's things, not her experience (2026-12-18, an employer: "Medien" blocked a true letter). A sentence that also
    says what she did is classed as before."""
    folded = fold(line)
    # The employer as the subject ("Dass Sie Kunden vom Vertragsabschluss bis zum Betriebsstart begleiten, ...",
    # 2026-12-18, an employer): the polite "Sie" or "Ihnen" inside the sentence, never at its start.
    employer_subject = bool(re.search(r"(?:\bdass|\bwie|\bweil|\bwo|,)\s+Sie\b|\S\s+(?:Sie|Ihnen)\b", str(line)))
    return bool(_MOTIVE.search(folded) or employer_subject) and not _OWN_DEED.search(folded)


_SELF = re.compile(r"\b(?:ich|mein\w*|mir|mich)\b")
# Words that make a sentence a statement about the applicant, whoever its subject is (Codex review of release 10:
# "Leitung Ihres Einkaufs seit 2022", "Als SAP-Experte reizt mich Ihr Team", "Mit einem Master in Informatik ...",
# "Mit zehn Jahren SAP-Erfahrung unterstützt Sie ein Profi", "Ihre Einkaufsprozesse wurden ... optimiert").
_CLAIM_SIGNS = re.compile(
    r"\bseit\b|\b(?:19|20)\d\d\b|\bjahr(?:e|en|elang)?\b|\b\w*jaehrig\w*|\berfahr\w*|\bpraxis\b|\bkenntnis\w*|\bwissen\b|"
    r"\bexpert\w*|\bprofi\w*|\bspezialist\w*|\bfachkraft\b|\bfachfrau\b|\bfachmann\b|\bals\s+\w|"
    r"\bmaster\b|\bbachelor\b|\bdiplom\w*|\bstudi\w*|\babschluss\w*|\bausbildung\b|\bausgebildet\w*|\bzertifi\w*|"
    r"\bpromotion\b|\bleitung\b|\bleiter(?:in)?\b|\bverantwort\w*|\beigenverantwort\w*|\bselbststaendig\b|"
    r"\b(?:wurde|wurden|worden|habe|hat|hatte|haben|war|waren)\b|\b\w+(?:iert|ierte|ierten)\b|\bge\w{3,}t\b|"
    r"\bbringe\b|\bmitbring\w*|\beingebracht\b|\bbeherrsch\w*|\bsicher im\b|\bfundiert\w*|\bversiert\w*|\broutin\w*")


def _speaks_of_herself(line: str) -> bool:
    """HQ, releases 10 and 11: the employer and motive exceptions hold only for a sentence that says nothing of the
    applicant beyond the motive words: no "ich/mein/mir", and none of the words of experience, qualification, role,
    time or past action. Everything else is checked as a claim."""
    folded = _MOTIVE.sub(" ", fold(line))
    if _SELF.search(folded):
        return True
    # The employer as the subject and nothing of her in it ("Als familiengeführtes Logistikunternehmen verbinden Sie
    # Consulting mit operativer Logistik", real run 2026-12-19): "als", participles and auxiliaries describe the
    # employer there; only the words of experience, qualification, role and time still make it a claim.
    if re.search(r"(?:\bdass|\bwie|\bweil|\bwo|,)\s+Sie\b|\S\s+(?:Sie|Ihnen)\b", str(line)):
        return bool(_STRONG_SIGNS.search(folded))
    return bool(_CLAIM_SIGNS.search(folded))


_STRONG_SIGNS = re.compile(
    r"\bseit\b|\b(?:19|20)\d\d\b|\bjahr(?:e|en|elang)?\b|\b\w*jaehrig\w*|\berfahr\w*|\bpraxis\b|\bkenntnis\w*|\bwissen\b|"
    r"\bexpert\w*|\bprofi\w*|\bspezialist\w*|\bfachkraft\b|\bfachfrau\b|\bfachmann\b|"
    r"\bmaster\b|\bbachelor\b|\bdiplom\w*|\babschluss\w*|\bausbildung\b|\bausgebildet\w*|\bzertifi\w*|"
    r"\bpromotion\b|\bleitung\b|\bleiter(?:in)?\b|\beigenverantwort\w*|"
    r"\bmitbring\w*|\beingebracht\b|\bbeherrsch\w*|\bsicher im\b|\bfundiert\w*|\bversiert\w*|\broutin\w*|"
    # HQ, release 12: "als" before a role ("Als SAP-Beraterin unterstütze Sie ...") is her title; "als" before an
    # adjective and a company word ("Als familiengeführtes Logistikunternehmen ...") is not.
    r"\bals\s+(?:[\w-]+\s+)?[\w-]*(?:er|erin|ent|entin|ist|istin|eur|eurin|or|orin|kraft|frau|mann|experte|expertin)\b")


_EMPLOYER_LEAD = re.compile(r"(?is)^(?:dass|wie|weil)\s+((?:Sie|Ihr\w*)\b.*?),\s+(?:passt|spricht|reizt|überzeugt|ueberzeugt|"
                            r"freut|gefällt|gefaellt|motiviert|begeistert|interessiert|ist|deckt)\b")


def _term_in(row: Mapping[str, Any], text: str) -> bool:
    """The term (or one of its forms in the row) stands in this piece of text."""
    try:
        if exact(str(row.get("term") or ""), text):
            return True
    except Exception:  # noqa: BLE001
        pass
    for form in [row.get("term"), *(row.get("synonyms") or []), *(row.get("forms") or [])]:
        word = fold(form).strip()
        if len(word) >= 4 and word[:max(4, len(word) - 2)] in fold(text):
            return True
    return False


def classify(row: Mapping[str, Any], line: str, *, title: str = "") -> str:
    """The class of the term's occurrence in one CV line or letter sentence: decided in the clause that holds the
    term, so "übertragbar" or "möchte" in another clause of the line does not change it."""
    title = title or str(row.get("job_title") or "")
    text = str(line or "").strip()
    if re.fullmatch(r"(?:LinkedIn:\s*)?(?:https?://)?(?:www\.)?linkedin\.com/in/[^\s]+", text, re.I):
        return "absent"
    # Isolated modifiers from the ad are not skills in their own right.
    if re.fullmatch(r"sicher(?:e[rnms]?)?", fold(row.get("term"))) or BASIC.fullmatch(str(row.get("term") or "")):
        return "absent"
    # Keep a list label with every item, while still splitting later sentences and semicolons.
    clauses = [part for part in CLAUSE.split(BASIC_LABEL.sub(r"\1 ", text)) if part and part.strip()] or [text]
    sentences = [part for part in re.split(r"(?<=[.!?])\s+", text) if part.strip()] or [text]

    def wished(kind: str, clause: str) -> str:
        if kind != "unsupported_claim":
            return kind
        # Only a clause the intention verb governs: it stands between "möchte" and "einbringen" and has no past form.
        # "Ich nutzte SAP im Vertrieb, und diese Erfahrung möchte ich einbringen" claims SAP before the wish begins.
        part = clause.strip().rstrip(".!? ")
        sentence = next((item for item in sentences if part in item), text)
        wish = WISH.search(sentence)
        start = sentence.find(part)
        inside = bool(wish) and start >= wish.start() and start + len(part) <= wish.end()
        if wish and not inside and 0 <= start < wish.start() and start + len(part) <= wish.end():
            # The clause begins before the wish verb ("Diese Erfahrung bringe ich gern in die Auftragserfassung ... ein",
            # 2026-12-19): only the term's own place counts; a term before the verb stays a claim.
            inside = not _term_in(row, sentence[start:wish.start()])
        return "future_intention" if inside and not PAST.search(sentence) else kind

    kinds = [wished(_classify(row, clause, title=title), clause) for clause in clauses]
    kinds = [kind for kind in kinds if kind != "absent"]
    if not kinds:
        kinds = [wished(_classify(row, str(line or ""), title=title), text)]   # a wording split across two clauses
    return "unsupported_claim" if "unsupported_claim" in kinds else min(kinds, key=CLASSES.index)


def _classify(row: Mapping[str, Any], line: str, *, title: str = "") -> str:
    term = str(row.get("term") or "")
    found_exact = exact(term, line)
    if row.get("may_claim_qualification") is False:
        actual = any(exact(degree, line) for degree in row.get("synonyms") or [])
        subject = str(row.get("advertised_subject") or "")
        claims_subject = bool(subject and (exact(subject, line) or any(
            exact(part.strip(), line) for part in re.split(r",|\s+und\s+", subject) if part.strip()
        )) and re.search(r"\b(?:studium|abschluss|bachelor|master|ausbildung|studiert)\w*\b", fold(line)))
        if not (actual or found_exact or claims_subject or synonym(row, line)):
            return "absent"
    elif not found_exact and not synonym(row, line):
        return "absent"
    if GAP.search(line):
        return "explicit_gap"
    if LEARN.search(line):
        return "future_intention"
    if REQUIREMENT.search(line) or (title and exact(term, title) and (exact(title, line) or
                                                                       fold(line).strip(" .:") in fold(title))):
        return "requirement_or_title"   # the ad's own requirement, or the job title standing alone
    if title and _headline_title(term, line, title):
        return "requirement_or_title"   # a CV headline part that is the job title (ad typos and -in forms aside)
    if (_employers_own(term, line) or _motive(line)) and not _speaks_of_herself(line):
        return "requirement_or_title"   # the employer's own thing ("die globale Ausrichtung Ihres Einkaufs")
    # A leading "Dass Ihr Kunde ... anbietet, passt zu meiner Erfahrung ..." (real run 2026-12-19): the term inside the
    # employer's "dass"-clause is the employer's thing; the rest of the sentence is judged as before.
    lead = _EMPLOYER_LEAD.match(str(line).strip())
    # HQ, release 12: and the term does not come back after the employer's clause ("..., passt zu meiner SAP-Erfahrung").
    if lead and _term_in({"term": term}, lead.group(1)) and not _SELF.search(fold(lead.group(1))) \
            and not _STRONG_SIGNS.search(fold(lead.group(1))) \
            and not _term_in({"term": term}, str(line).strip()[lead.end(1):]):
        return "requirement_or_title"
    if row.get("may_claim_qualification") is False:
        if found_exact or (claims_subject and not actual) or (actual and TRANSFER.search(line)):
            return "unsupported_claim"
        return "synonym_experience" if actual else "absent"
    if TRANSFER.search(line):
        return "transferable"
    permission = allowed(row)
    if permission == "experience" or (permission == "basic" and BASIC.search(line)):
        return "exact_experience" if found_exact else "synonym_experience"
    return "unsupported_claim"


def occurrences(row: Mapping[str, Any], lines: Iterable[str], *, title: str = "") -> list[tuple[str, str]]:
    """(line, class) for every line the term stands in."""
    found = []
    for line in lines:
        kind = classify(row, str(line), title=title)
        if kind != "absent":
            found.append((str(line), kind))
    return found


RANK = {name: number for number, name in enumerate(CLASSES)}


def best(row: Mapping[str, Any], lines: Iterable[str], *, title: str = "") -> str:
    """The strongest class of the term in these lines (exact experience first, absent last)."""
    kinds = [kind for _, kind in occurrences(row, lines, title=title)]
    return min(kinds, key=RANK.get) if kinds else "absent"


def covered(row: Mapping[str, Any], lines: Iterable[str], *, title: str = "") -> bool:
    return best(row, lines, title=title) in COVERED


def in_her_records(row: Mapping[str, Any], line: str, her_text: str = "", basic_text: str = "") -> bool:
    """2026-12-17 (real run, Floeter): the table called "KI", "Content" and "Wachstum" missing although her confirmed
    facts name the KI thesis, the content strategy and the growth strategy, and blocked a true CV. A term is no
    invented experience when her own confirmed records carry it:
    - the wording found in the line (the term, its canonical name or a synonym) stands in her applied records; or
    - the line only holds the term's words apart ("Digital Marketing ... Content-Strategie" for "Content-Marketing"),
      and each of these words stands in her applied records; or
    - it stands only in her basic knowledge and the line says basic knowledge.
    A term her records do not carry stays an unsupported claim (the exact "Content-Marketing", "E-Commerce")."""
    if row.get("may_claim_qualification") is False:
        return False
    names = [str(name) for name in [row.get("term"), row.get("canonical"), *(row.get("synonyms") or [])] if name]
    in_line = [name for name in names if exact(name, line)]
    if her_text and any(exact(name, her_text) for name in in_line):
        return True
    # The basic-knowledge words must stand in the clause that holds the term (Codex review of release 10: "Ich nutzte
    # SAP täglich; Grundkenntnisse in Excel" passed for SAP).
    if basic_text and any(exact(name, basic_text) for name in in_line):
        clauses = [part for part in re.split(r"[;.!?]|,\s|\s(?:und|sowie|aber|sondern)\s", str(line)) if part.strip()]
        holding = [part for part in clauses if any(exact(name, part) for name in in_line)]
        if holding and all(BASIC.search(part) for part in holding):
            return True
    if her_text and in_line:
        # A compound whose two parts stand in her records ("Kundenanfragen" for her "Kundenbetreuung und
        # Anfragenbearbeitung", real run 2026-12-19): not invented.
        # HQ, release 12: both parts start a word, in the same line of her records ("Projektleitung" is not
        # "Projektarbeit" plus "Begleitung").
        her_lines = [fold(item) for item in str(her_text).splitlines() if item.strip()]
        for name in in_line:
            word = fold(name).strip()
            if " " in word or len(word) < 10:
                continue
            for cut in range(4, len(word) - 3):
                head, tail = word[:cut], word[cut:]
                start = rf"(?<![^\W\d_]){re.escape(tail[:max(4, len(tail) - 2)])}"
                if any(re.search(rf"(?<![^\W\d_]){re.escape(head)}", item) and re.search(start, item) for item in her_lines):
                    return True
    if her_text and not in_line:
        words = _content_words(row.get("term"))
        folded = fold(her_text)
        return len(words) >= 2 and all(re.search(rf"(?<!\w){re.escape(word[:max(SHORT, len(word) - 3)])}", folded)
                                       for word in words)
    return False


def unsupported(rows: Sequence[Mapping[str, Any]], lines: Iterable[str], *, title: str = "",
                documented_lines: Iterable[str] = (), her_text: str = "", basic_text: str = "") -> list[str]:
    """The lines that write a term as her experience although neither the frozen table nor her own confirmed records
    allow it."""
    lines = [str(line) for line in lines]
    documented = {fold(line).strip(" .") for line in documented_lines}
    return [f"{row.get('term')}: {line}" for row in rows for line, kind in occurrences(row, lines, title=title)
            if kind == "unsupported_claim" and not in_her_records(row, line, her_text, basic_text)
            and (row.get("may_claim_qualification") is False or fold(line).strip(" .") not in documented)]
