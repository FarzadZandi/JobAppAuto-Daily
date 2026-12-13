"""CV and letter written by Claude Haiku from the ad's backed keywords (ATS Match chat, step 4; setting ``ats_match``).

One plain-text request per application, one turn, no JSON schema (docs/EVAL.md "Requests"), only after the person
pressed "Ich bewerbe mich", through the person's own Claude Code sign-in (``claude_writer.ask_claude``). The request
holds:
- the ad's keywords that confirmed facts back (``jobfilter/atsmatch.py``), strongest first, each with the ad's own
  term in the document's language and the facts that back it; a keyword without a backing fact is never sent as
  something to write about (it goes to the report of the app);
- the CV's skills section and the task bullets of each station of the tailored family CV, each bullet with the
  keywords that fit its station's facts;
- for the letter: the job, a short part of the ad, the keywords for the introduction and the fit paragraph, and the
  two proof paragraphs.

Decision on the proof paragraphs: they stay chosen locally (the experience bank's picks or the family's pair, as
today) and Claude only rewords them to carry the backed keywords their own facts name. Written whole by Claude they
would lose the tie of each sentence to its ledger entries and its numbers; reworded, every sentence keeps its facts,
the checks below compare it with the person's own paragraph, and a refused paragraph falls back to it unchanged.

Every returned line is checked locally before it is used, and a line that fails keeps the person's own wording (the
keyword it should have carried is reported as refused):
- the evidence checker (``evidence.check``, kind cv, paragraph or letter; ``hooks.check_hook`` for the letter parts);
- no number, estimate word, tool, employer, title or date changed or added, no stronger role verb, no dash, at most
  a third longer, and every new word is a word of the line, of the keywords given for it or of their facts;
- skills: every item of the old line stays, every new item is a backed keyword (applied, never basic knowledge);
- each concept at most once more in the CV, nothing beyond the family CV's length (the CV is rebuilt and checked
  whole; if it fails or grows, the rule-based CV stays).
Without Claude Code (or with another letter writer) the rule-based tailoring and the standard letter stay.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from . import atsmatch, keywords
from .germantext import clean, fold, numbers, stem, tokens

SYSTEM = ("Du formulierst einzelne Zeilen eines Lebenslaufs um und schreibst zwei kurze Absätze eines Anschreibens, "
          "nur mit den gegebenen, belegten Fakten. Alles, was du brauchst, steht in der Nachricht: Es gibt keine "
          "weiteren Dokumente oder Dateien. Stelle keine Rückfragen, erkläre nichts, antworte sofort und nur im "
          "verlangten Format.")
RECORD = "ats_match.json"
NOT_MINE = "ats_not_mine.yaml"
LETTER_FILE = "ats_letter.json"
MAX_BULLET_TERMS = 3
LETTER_TERMS = 6
MAX_GROWTH = 1.4
ROLE_WORDS = re.compile(
    r"\b(?:leit\w*|verantwort\w*|führ(?:t|te|ten|ung)\w*|fuehr(?:t|te|ten|ung)\w*|manag\w*|koordinier\w*|"
    r"entwickel\w*|konzipier\w*|initiier\w*|etablier\w*|gründ\w*|gruend\w*|verhandel\w*)", re.IGNORECASE)
ESTIMATE = re.compile(r"\b(?:rund|etwa|circa|ca\.|zirka|ungefähr|ungefaehr|knapp|schätzungsweise|annähernd)\b",
                      re.IGNORECASE)
NEUTRAL = frozenset("""und sowie mit durch für fuer von vom der die das den dem des ein eine einen einem einer im in
zur zum bei als auf aus dabei mittels mithilfe anhand jeweils insbesondere einschliesslich inklusive sowohl auch
unter über ueber nach zu an am beim zwischen gemeinsam regelmässig regelmaessig laufend
and with for of in on to at by from as the a an including using via across into per""".split())   # English lines too


@dataclass
class Target:
    """One backed keyword and where it is to go."""
    concept: str
    term: str                 # the ad's own term in the document's language
    priority: str
    kind: str
    facts: list[str]          # texts of the facts that back it (at most two)
    words: set[str] = field(default_factory=set)   # folded words of the term and of its facts
    place: str = ""           # "S<n>" skills line, "B<n>" bullet, "" not placed in the CV
    letter: bool = False
    unwritten: str = ""       # why the keyword is not written: no fact holds it in a form the CV may use
    sources: list[str] = field(default_factory=list)   # every confirmed fact that backs it (the term check reads them)


@dataclass
class Line:
    id: str                   # S1.., B1.., INTRO, FIT, P1, P2
    kind: str                 # skills, bullet, intro, fit, proof
    text: str                 # the person's own wording (kept when the new line is refused)
    label: str = ""           # "Analyst, Beispiel GmbH" for a bullet, the group name for skills
    station: str = ""
    targets: list[str] = field(default_factory=list)   # concepts to carry
    place_name: str = ""      # the station's employer or school, to check the reworded line like a letter sentence


@dataclass
class LetterFact:
    """One fact the letter may retell: its station as the person's CV names it, its text, the ad's terms it backs."""
    id: str                   # F1, F2, ...
    station: str              # "Analyst, Beispiel GmbH" ("" for a certificate or a fact without a station)
    text: str
    terms: list[str] = field(default_factory=list)


@dataclass
class Plan:
    targets: list[Target]
    lines: list[Line]
    title: str
    employer: str
    ad: str
    basic: list[str]
    facts: list[LetterFact] = field(default_factory=list)

    def target(self, concept: str) -> Target | None:
        return next((item for item in self.targets if item.concept == concept), None)


# ------------------------------------------------------------------------------------------------- plan


def doc_term(keyword: keywords.Keyword, language: str = "de") -> str:
    """The keyword in the document's language: the ad's own term when the ad has that language; otherwise the
    glossary's or ESCO's name in it (tools keep their names), else the ad's term."""
    if keyword.kind == "tool":
        return keyword.term
    table = keywords.glossary()
    entry = table.entries.get(keyword.concept)
    if entry is not None and entry.canonical.get(language):
        ad_language = "de" if keywords.language_of(keyword.where or keyword.term) == "de" else "en"
        return keyword.term if ad_language == language else entry.canonical[language]
    if keyword.esco:
        from . import esco
        found = esco.table()
        if found is not None and keyword.esco in found.concepts:
            return found.concepts[keyword.esco].label(language)
    return keyword.term


def _words(text: str) -> set[str]:
    return {token.folded for token in tokens(clean(text)) if len(token.folded) >= 3}


_ALIAS_LANGUAGES: dict[str, set[str]] = {}


def _alias_languages() -> dict[str, set[str]]:
    """Glossary aliases of skills (folded key) and the languages the glossary lists them under."""
    if not _ALIAS_LANGUAGES:
        import yaml
        raw = yaml.safe_load(keywords.GLOSSARY_PATH.read_text(encoding="utf-8")) or {}
        for section in ("skills", "soft"):
            for item in raw.get(section) or []:
                for language in ("de", "en"):
                    for alias in item.get(language) or []:
                        name = str(alias).strip().strip('"').lstrip("!").strip()
                        if name:
                            _ALIAS_LANGUAGES.setdefault(keywords._alias_key(name), set()).add(language)
    return _ALIAS_LANGUAGES


def term_languages(term: str) -> set[str]:
    """The languages a skill's name belongs to: by the glossary, else by ESCO's preferred labels; empty when
    neither knows it (then only the word as written counts)."""
    found = _alias_languages().get(keywords._alias_key(term))
    if found:
        return set(found)
    from . import esco
    table = esco.table()
    if table is None:
        return set()
    return {language for language in ("de", "en") if keywords.key(term, language) in table.preferred.get(language, {})}


def _concept_words(text: str, concept: str, esco_id: str) -> list[str]:
    """How a fact writes a glossary or ESCO concept ("Projektleitung" for project management)."""
    words = keywords.toks(text)
    found = []
    for language in ("de", "en"):
        for hit in atsmatch._extractor(language).dictionary(text, words)[0]:
            if hit.concept == concept or (esco_id and (hit.esco == esco_id or hit.concept == f"esco:{esco_id}")):
                found.append(hit.term)
    return found


def stands_in(term: str, keyword: keywords.Keyword, fact_texts: Sequence[str], language: str = "de") -> bool:
    """Does ``term`` stand in one of the confirmed facts, as the CV may write it (Output quality, 2026-12-10)?

    As written or in its base form, a whole term (atsmatch's rules), or as another name of the same glossary or
    ESCO concept in the same language ("Projektmanagement" where a German fact says "Projektleitung"). A translation
    is never enough: "Wirtschaftsprüfung" does not stand in a fact that says "audit"."""
    if not term.strip():
        return False
    forms = sorted({keywords.key(term, language), keywords.key(term, "en" if language == "de" else "de")} - {""})
    probe = keywords.Keyword(term, term, keyword.kind, keyword.priority, keyword.weight, keyword.concept,
                             esco=keyword.esco, forms=forms, parts=list(keyword.parts))
    languages = term_languages(term)
    for text in fact_texts:
        item = atsmatch.index(atsmatch.Fact("term", str(text), "doc", "applied"))
        found = atsmatch.method(probe, item)
        if found in {"exact", "lemma", "compound"}:
            return True
        if found in {"alias", "esco"} and languages and any(
                languages & term_languages(written) for written in _concept_words(str(text), keyword.concept,
                                                                                  keyword.esco)):
            return True
    return False


def writable_term(row: atsmatch.Row, language: str = "de") -> tuple[str, str]:
    """(the term the CV may carry, "") or ("", why not). The document's term first (the ad's own word or its name
    in the CV's language), then the ad's own word, then the glossary's name in the CV's language; each only where
    it stands in a confirmed fact that backs the keyword. A broader field or a translation is never written."""
    keyword = row.keyword
    facts = [backing.text for backing in row.backings if backing.level == "applied"]
    candidates = [doc_term(keyword, language), keyword.term]
    entry = keywords.glossary().entries.get(keyword.concept)
    if entry is not None:
        candidates.append(entry.canonical.get(language) or "")
    for candidate in dict.fromkeys(candidate for candidate in candidates if candidate):
        if stands_in(candidate, keyword, facts, language):
            return candidate, ""
    return "", f"'{doc_term(keyword, language)}' does not stand in your facts as written"


def _present(target_keyword: keywords.Keyword, text: str) -> bool:
    if not text.strip():
        return False
    item = atsmatch.index(atsmatch.Fact("doc", text, "doc", "applied"))
    return atsmatch.method(target_keyword, item) not in {"", "spelling"}


SKIP_FILE = "ats_skip.json"


def skipped(folder: Path) -> set[str]:
    """Concepts the person unticked for this job: backed, but not given to Claude."""
    try:
        data = json.loads((Path(folder) / SKIP_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {str(item) for item in data} if isinstance(data, list) else set()


def write_skipped(folder: Path, concepts: Iterable[str]) -> set[str]:
    """The whole set at once: what the person unticked when confirming the keywords."""
    from .safeio import atomic_write_text
    current = {str(item) for item in concepts if str(item)}
    atomic_write_text(Path(folder) / SKIP_FILE, json.dumps(sorted(current), ensure_ascii=False) + "\n")
    return current


def set_skipped(folder: Path, concept: str, send: bool) -> set[str]:
    current = skipped(folder)
    (current.discard if send else current.add)(str(concept))
    from .safeio import atomic_write_text
    atomic_write_text(Path(folder) / SKIP_FILE, json.dumps(sorted(current), ensure_ascii=False) + "\n")
    return current

def plan(match: atsmatch.Match, selection: Mapping[str, Any], cv_data: Mapping[str, Any], *, title: str,
         employer: str, ad: str, proofs: Sequence[str] = (), language: str = "de") -> Plan:
    """What the request asks for: each backed keyword with its place in the CV and in the letter."""
    from .cvdata import stations
    known = stations(cv_data)
    # A field of study is a requirement the CV's education answers, not a word to write into a line or a letter.
    rows = [row for row in match.rows if row.status == "backed" and row.keyword.kind != "field"]
    rows.sort(key=lambda row: (not row.keyword.is_must, -row.keyword.weight))
    targets: list[Target] = []
    by_concept: dict[str, atsmatch.Row] = {}
    for row in rows:
        facts = [backing.text for backing in row.backings if backing.level == "applied"][:2]
        term, unwritten = doc_term(row.keyword, language), ""
        if row.keyword.kind == "tool":
            # A tool is written as the person's own facts write it ("Excel" for the ad's "MS Excel", one tool by
            # the glossary): the evidence checker then finds it in the facts, and an ATS reads both as one tool.
            own = next((backing.text for backing in row.backings if backing.level == "applied"
                        and (":tool:" in backing.fact or backing.source in {"skills", "family"})
                        and len(backing.text) <= 40), "")
            term = own or term
        else:
            # Only a term a confirmed fact holds goes into the CV (Output quality, 2026-12-10: the ad's "audit",
            # matched to "Audit Trails", became the skill "Wirtschaftsprüfung").
            found, unwritten = writable_term(row, language)
            term = found or term
        targets.append(Target(row.keyword.concept, term, row.keyword.priority, row.keyword.kind, facts,
                              _words(term) | {word for text in facts for word in _words(text)}, unwritten=unwritten,
                              sources=[backing.text for backing in row.backings if backing.level == "applied"]))
        by_concept[row.keyword.concept] = row
    lines: list[Line] = []
    competencies = list(selection.get("competencies") or [])
    for number, line in enumerate(competencies, 1):
        lines.append(Line(f"S{number}", "skills", f"{line.get('name', '')}: {line.get('details', '')}",
                          str(line.get("name", ""))))
    bullet = 0
    for item in selection.get("stations") or []:
        entry = known.get(item["id"], {})
        label = station_label(entry)
        texts = item.get("bullets") if item.get("bullets") is not None else entry.get("description") or []
        for text in texts:
            bullet += 1
            lines.append(Line(f"B{bullet}", "bullet", str(text), label, item["id"],
                              place_name=str(entry.get("employer") or entry.get("school") or "")))
    cv_text = "\n".join(line.text for line in lines)
    # Each keyword the CV does not show yet goes to one place: a bullet of the station whose facts back it, else
    # (a tool or a skill) the skills line that fits it best, else the first skills line.
    for target in targets:
        row = by_concept[target.concept]
        if _present(row.keyword, cv_text) or (target.term and _present(
                keywords.Keyword(target.term, target.term, target.kind, target.priority, 1.0, target.concept,
                                 forms=[keywords.key(target.term, language)]), cv_text)):
            target.place = "present"     # the CV shows the keyword, or the very term the CV would get
            continue
        if target.unwritten:
            continue   # no fact holds the term in a form the CV may carry: it is not written (reported apart)
        stations_backing = [backing.station for backing in row.backings if backing.level == "applied" and backing.station]
        bullets = [line for line in lines if line.kind == "bullet" and line.station in stations_backing
                   and len(line.targets) < MAX_BULLET_TERMS and row.keyword.kind != "tool"
                   and not _says_already(line.text, target.term) and not _is_activity(target.term)
                   and replaceable(line.text, target.term)]
        if bullets:
            best = max(bullets, key=lambda line: len(_words(line.text) & target.words))
            best.targets.append(target.concept)
            target.place = best.id
            continue
        if row.keyword.kind in {"tool", "skill"} and competencies:
            skills = [line for line in lines if line.kind == "skills"]
            best = max(skills, key=lambda line: len(_words(line.text) & target.words))
            best.targets.append(target.concept)
            target.place = best.id
    # The letter names the strongest backed keywords (the must-haves first).
    letter = [target for target in targets if target.kind != "soft" and not target.unwritten][:LETTER_TERMS]
    for target in letter:
        target.letter = True
    letter_concepts = [target.concept for target in letter]
    lines.append(Line("INTRO", "intro", "", "", "", letter_concepts[:2]))
    lines.append(Line("FIT", "fit", "", "", "", letter_concepts))
    for number, text in enumerate(proofs[:2], 1):
        own = [target.concept for target in targets if target.letter is False and target.place != ""
               and _words(text) & target.words][:2]
        fits = [concept for concept in letter_concepts if _words(text) & plan_words(targets, concept)][:2]
        lines.append(Line(f"P{number}", "proof", str(text), "", "", list(dict.fromkeys(fits + own))[:3]))
    basic = [str(item) for item in selection.get("basic_knowledge") or []]
    # A fact the two proof paragraphs already tell is not told again in the fit paragraph (trivago, 2026-12-08: the
    # KPI set and the five competitors came twice, in a proof paragraph and in the fit paragraph).
    told = [_words(str(text)) - NEUTRAL for text in proofs[:2]]

    def in_proofs(text: str) -> bool:
        words = _words(text) - NEUTRAL
        return bool(words) and any(len(words & other) >= 0.5 * len(words) for other in told if other)

    facts = [fact for fact in letter_facts(match, letter, known) if not in_proofs(fact.text)]
    # Fewer than three facts back the letter's keywords: the person's own CV lines fill up (true, and with station).
    # Four facts at most from the CV lines (Letters, 2026-12-11): the opening tells one and the fit paragraph the
    # others, so no sentence has to come twice.
    for line in lines:
        if len(facts) >= 4:
            break
        if line.kind == "bullet" and len(line.text.split()) >= 4 and not _same_fact(line.text, line.label, facts) \
                and not in_proofs(line.text):
            facts.append(LetterFact(f"F{len(facts) + 1}", line.label, line.text, []))
    for number, fact in enumerate(facts, 1):
        fact.id = f"F{number}"
    return Plan(targets, lines, title, employer, ad, basic, facts)


def station_label(entry: Mapping[str, Any]) -> str:
    """"Analyst, Beispiel GmbH" for a job, "M.Sc. Data Science, Beispieluniversität" for a study."""
    if entry.get("section") == "education":
        first = " ".join(str(entry.get(key) or "") for key in ("degree", "field")).strip()
        return ", ".join(part for part in (first, str(entry.get("school") or "")) if part)
    title = str(entry.get("title") or "")
    if title and not is_role(title):
        # A department or field as the station's title ("Vertrieb & Kundenbetreuung"; Letters, 2026-12-11): the letter
        # writes "Bei der <employer> habe ich im Bereich ..." and never "Als Vertrieb & Kundenbetreuung bei ...".
        title = f"Bereich {title}"
    return ", ".join(part for part in (title, str(entry.get("employer") or "")) if part)


def is_role(title: str) -> bool:
    """Does a station's title name a role ("Inside Sales Manager", "Werkstudentin Vertrieb") rather than a field?"""
    from .evidence import _person_noun
    return any(_person_noun(token.folded) for token in tokens(clean(title)))


def _same_fact(text: str, station: str, facts: Sequence["LetterFact"]) -> bool:
    """A fact already given in other words (the ledger's sentence and the CV's line of the same station; compared by
    word stems, so "Aufbau des Vertriebs" and "Baute ... den Vertrieb ... auf" are the same, Letters 2026-12-11)."""
    def stems_of(value: str) -> set[str]:
        return {token.stem for token in tokens(clean(value)) if len(token.folded) >= 3} - {stem(word) for word in NEUTRAL} \
            - {"vor", "pro", "mit"}
    words = stems_of(text)
    for fact in facts:
        other = stems_of(fact.text)
        if fact.station == station and words and other and len(words & other) >= 0.6 * min(len(words), len(other)):
            return True
    return False


LETTER_FACTS = 5


def letter_facts(match: atsmatch.Match, letter: Sequence[Target], known: Mapping[str, Mapping[str, Any]]
                 ) -> list[LetterFact]:
    """The facts the letter may retell, each with its station: sentences (not a lone tool, skill or title) that back
    the letter's keywords, the strongest keywords first. A fact names its station so that the letter can tie every
    sentence to the right one (real Claude Haiku put a number of one station under another's title, 2026-12-07)."""
    wanted = [target.concept for target in letter]
    found: dict[str, LetterFact] = {}
    for row in sorted(match.rows, key=lambda row: wanted.index(row.keyword.concept)
                      if row.keyword.concept in wanted else len(wanted)):
        if row.status != "backed" or row.keyword.concept not in wanted:
            continue
        term = next(target.term for target in letter if target.concept == row.keyword.concept)
        for backing in row.backings:
            text = " ".join(str(backing.text).split())
            if backing.level != "applied" or len(text.split()) < 4 or backing.source in {"skills", "basic"}:
                continue
            station = station_label(known.get(backing.station, {}))
            key = fold(text).rstrip(".")
            twin = next((fact for fact in found.values() if _same_fact(text, station, [fact])), None)
            if twin is not None:
                if term not in twin.terms:
                    twin.terms.append(term)
                continue
            if len(found) >= LETTER_FACTS:
                continue
            found[key] = LetterFact(f"F{len(found) + 1}", station, text, [term])
    return list(found.values())


def _is_activity(term: str) -> bool:
    """A keyword that is itself an activity ("Betreuung", "Dokumentation") is not attached to a line that does not
    state it: that would add an activity to the line (refused by the guard); it goes to the letter with its fact."""
    from . import claims
    return any(claims.activity_of(token.folded) for token in tokens(clean(term)))


def _says_already(text: str, term: str) -> bool:
    """The line already says the term in another form ("betreute" for "Betreuung"): adding it would be stuffing."""
    said = {token.folded[:6] for token in tokens(clean(text)) if len(token.folded) >= 6}
    return any(token.folded[:6] in said for token in tokens(clean(term)) if len(token.folded) >= 6)


def replaceable(text: str, term: str) -> str:
    """The word of a CV line that the ad's term may take the place of (it means the same: a synonym of the glossary),
    or "" (Letters, 2026-12-11: a keyword is never appended to a line)."""
    from . import claims
    wanted = {fold(term), stem(fold(term))}
    for token in tokens(clean(text)):
        forms = claims.synonyms(token.folded)
        if forms & wanted and token.folded not in wanted:
            return token.text
    return ""


def plan_words(targets: Sequence[Target], concept: str) -> set[str]:
    found = next((target for target in targets if target.concept == concept), None)
    return found.words if found else set()


# ------------------------------------------------------------------------------------------------- request


CV_RULES = """REGELN FÜR DIE LEBENSLAUFZEILEN
- Eine Zeile bleibt eine Stichpunktzeile im Stil der Person: gleiches Verb in gleicher Form, kein "ich", kein Arbeitgeber, kein Titel, kein Nebensatz mit "wo", "wobei" oder "um".
- Den Begriff der Anzeige nur an die Stelle eines Wortes der Zeile setzen, das dasselbe bedeutet (z. B. "Kennzahlen" wird "KPIs"). Nie anhängen, nie in Klammern, nie mit "mit", "für" oder einem Doppelpunkt ergänzen, nie als Bindestrich-Wort. Hat die Zeile kein solches Wort, gib sie nicht zurück.
- Ein Verb mit Endung am Schluss behält sie am Schluss.
- Jede Zahl, jedes Werkzeug und jedes Schätzwort (rund, etwa, circa) bleibt genau so; nichts Neues: keine Tätigkeit, kein Werkzeug, kein Ergebnis.
- Fähigkeiten: die Einträge der Zeile bleiben, ergänzt werden genau die genannten Begriffe, sonst nichts.
- Keine Gedankenstriche."""

LETTER_RULES = """REGELN FÜR DAS ANSCHREIBEN
- Jeder Satz über die Person erzählt genau eine Angabe (F1, F2, ...) in normalem Deutsch nach. Steht hinter der Kennung in eckigen Klammern eine Tätigkeit mit Arbeitgeber, beginnt der Satz mit "Als <Tätigkeit> bei der <Arbeitgeber> ..."; steht dort "Bereich <Name>, <Arbeitgeber>", mit "Bei der <Arbeitgeber> habe ich im Bereich <Name> ..." (nie "Als <Bereich> bei ..."); steht dort ein Studium, mit "In meinem Studium <Abschluss> <Fach> an der <Hochschule> ...". Hat die Angabe keine Klammer, nennt der Satz keinen Ort. Zwei Angaben nie in einem Satz verbinden.
- Jeder Satz sagt, was die Person getan hat. Kein Satz wiederholt nur die Rolle ("Als Gründerin ... war ich Gründerin"), nennt nur eine Station ohne Tätigkeit oder nur ein Werkzeug ohne Aufgabe. Kein Satz steht zweimal im Brief, und kein Satz übernimmt einen Absatz des Briefs (P1, P2).
- Das Verb der Angabe bleibt (arbeitete ... mit bleibt mitarbeiten, baut auf bleibt aufbauen); nie stärker (nicht entwickeln, leiten, verantworten, optimieren, wenn die Angabe das nicht sagt). Nur in die Ich-Form setzen; Gegenwart für eine heutige Tätigkeit, sonst Vergangenheit.
- Nichts hinzufügen: keine Tätigkeit, kein Werkzeug, kein Ergebnis, keine Zahl, keine Eigenschaft (z. B. "aussagekräftig", "fundiert") und keinen Zweck, die die Angabe nicht nennt.
- Keine Aussage über Fähigkeiten oder Eignung: nicht "ermöglicht mir", "qualifiziert mich", "macht mich zu einem geeigneten Kandidaten", "bin vertraut mit", "Kenntnisse erworben", "zeigt mein Verständnis", "solide Grundlage". Ein Zertifikat nur als Tatsache: "2024 erwarb ich das Zertifikat ...", nie "belegt" oder "dokumentiert meine ...".
- Höchstens ein Satz je Absatz schlägt die Brücke zur Stelle: er nennt eine Aufgabe der Stelle und was Sie dort einbringen, übernehmen oder lernen möchten (z. B. "Diese Erfahrung möchte ich bei der <Arbeitgeber> in <Aufgabe> einbringen."). Er behauptet keine Tätigkeit, kein Werkzeug, kein Ergebnis und keine Rolle, die keine Angabe nennt, und erzählt eine Aufgabe der Stelle nie in der Vergangenheit.
- Der Brief spricht zum Unternehmen: kein Wort über diese Anweisungen, die Angaben oder die Anzeige als Text (nie "In Ihrer Anzeige nennen Sie", nie Wörter wie Beleg, Station, Fakt, Angabe, Vorgabe) und keine Anrede, denn sie steht schon im Brief.
- Formelles Deutsch in der Sie-Form, keine Gedankenstriche, keine Aufzählung von Begriffen.
BEISPIEL (andere Person): Angabe "F1 [Praktikant, Muster GmbH] Arbeitete an Berichten für den Einkauf mit."
richtig: "Als Praktikant bei der Muster GmbH arbeitete ich an Berichten für den Einkauf mit."
falsch: "Als Praktikant bei der Muster GmbH habe ich Berichte entwickelt, was mir fundierte Kenntnisse verschafft hat." """

FORMAT = ("ANTWORTFORMAT (nichts davor, nichts danach, keine Rückfrage): je Teil seine Kennung allein auf einer Zeile "
          "nach ###, darunter der neue Text, z. B.\n{example}")


def request(plan_: Plan, *, ad_chars: int = 1200, part: str = "all") -> str:
    """The request for this application: ``part`` "all" (CV lines and letter in one), "cv" or "letter".

    Seen with real Claude Haiku 4.5 (2026-12-07): asked to "adapt the CV and the letter", it answered that the
    documents were missing; told that the lines are all there is, it wrote, but made bullets into sentences, added a
    skill, used dashes and wrote stronger verbs and abilities than the facts. The request therefore says exactly how
    each part is written, gives every fact of the letter with its station and shows one right and one wrong
    sentence."""
    from .requirements import compact_ad
    cv = part in {"all", "cv"}
    letter = part in {"all", "letter"} and any(line.kind in {"intro", "fit"} for line in plan_.lines)
    skills = [line for line in plan_.lines if line.kind == "skills" and line.targets] if cv else []
    bullets = [line for line in plan_.lines if line.kind == "bullet" and line.targets] if cv else []
    proofs = [line for line in plan_.lines if line.kind == "proof" and line.targets] if letter else []
    tasks = []
    if skills or bullets:
        tasks.append("Ergänze in den Zeilen des Lebenslaufs die genannten Begriffe der Anzeige.")
    if letter:
        tasks.append("Schreibe EINLEITUNG und PASSUNG eines Anschreibens nur aus den Belegen F1, F2, ...")
    out = ["AUFGABE: Unten steht alles, was du brauchst: einzelne Zeilen eines Lebenslaufs und belegte Fakten einer "
           "Person. Es gibt keine weiteren Dokumente. Antworte sofort im ANTWORTFORMAT am Ende.\n"
           + "\n".join(f"{number}. {task}" for number, task in enumerate(tasks, 1))]
    examples = []
    if skills or bullets:
        out.append(CV_RULES)
    if skills:
        out.append("FÄHIGKEITEN")
        for line in skills:
            add = ", ".join(plan_.target(concept).term for concept in line.targets if plan_.target(concept))
            out.append(f"{line.id} {line.text} (nur ergänzen: {add})")
        examples.append(f"### {skills[0].id}\n{skills[0].label}: ...")
    if plan_.basic and skills:
        out.append("GRUNDKENNTNISSE (bleiben, wie sie sind; nicht in die Fähigkeiten): " + ", ".join(plan_.basic))
    if bullets:
        out.append("ZEILEN DES LEBENSLAUFS")
        for line in bullets:
            add = ", ".join(plan_.target(concept).term for concept in line.targets if plan_.target(concept))
            out.append(f"{line.id} [{line.label}] {line.text} (Begriff: {add})")
        examples.append(f"### {bullets[0].id}\n...")
    if letter:
        out.append(LETTER_RULES)
        out.append(f"Stelle: {keywords.strip_gender(plan_.title)}; Arbeitgeber: {plan_.employer}")
        out.append("Anzeige (Auszug): " + " ".join(compact_ad(plan_.ad, ad_chars).split())[:ad_chars])
        out.append("ANGABEN")
        for fact in plan_.facts:
            out.append(f"{fact.id} [{fact.station}] {fact.text}" if fact.station else f"{fact.id} {fact.text}")
        terms = list(dict.fromkeys(term for fact in plan_.facts for term in fact.terms))
        # Output quality (2026-12-10): the opening names the position and one true reason; it never talks about the
        # ad as a text ("in Ihrer Anzeige nennen Sie als Aufgabe ..., weshalb ich mich ... bewerbe" went to employers).
        out.append("EINLEITUNG: ein oder zwei Sätze (20 bis 40 Wörter), ohne Anrede, beginnt klein; nennt die Position "
                   "und als Grund genau eine Angabe nach den Regeln, z. B. \"ich bewerbe mich um die Stelle als "
                   "<Position>. Als <Tätigkeit> bei der <Arbeitgeber> <Angabe in der Ich-Form>.\"")
        count = "genau drei Angaben" if len(plan_.facts) >= 3 else "die Angaben"
        out.append(f"PASSUNG: 70 bis 110 Wörter (mindestens 60): {count}, je ein Satz nach den Regeln, dazu höchstens "
                   f"ein Satz, der die Brücke zur Stelle schlägt und die {plan_.employer or 'Arbeitgeberin'} oder die "
                   "Stelle nennt. Der letzte Satz erzählt eine Angabe."
                   + (f" Wo eine Angabe ihn trägt, nenne: {', '.join(terms)}." if terms else ""))
        for line in proofs:
            add = ", ".join(plan_.target(concept).term for concept in line.targets if plan_.target(concept))
            out.append(f"{line.id} (Absatz des Briefs, nur umformulieren, damit diese Begriffe vorkommen: {add}): {line.text}")
        examples.append("### EINLEITUNG\n...\n### PASSUNG\n...")
    out.append(FORMAT.format(example="\n".join(examples)))
    return "\n".join(out)


_MARK = re.compile(
    r"(?im)^[ \t]*(?:#{1,6}[ \t]*|\*\*[ \t]*|__[ \t]*|[-*][ \t]+)?[\"\']?(EINLEITUNG|PASSUNG|INTRO|FIT|[SBP]\d+)\b"
    r"[\"\']?[ \t]*(?:\*\*|__)?[ \t]*(?:\([^)\n]{0,60}\))?[ \t]*[:.\-]?[ \t]*(?:\*\*|__)?[ \t]*")


def parse(answer: str, ids: set[str] | None = None) -> dict[str, str]:
    """Answer text -> {line id: new text}. The model does not always keep the asked format ("### S1" alone on a
    line): a mark may be bold, a list item or plain, may carry a colon or a note in brackets, and its text may
    follow on the same line (seen with real Claude Haiku 4.5, 2026-12-07: nothing was read). Text before the
    first mark is ignored; a line id is accepted only in its own form (S1, B2, P1, EINLEITUNG, PASSUNG)."""
    found: dict[str, str] = {}
    text = re.sub(r"```[a-z]*", "", str(answer or "").replace("\r\n", "\n"))
    names = {"EINLEITUNG": "INTRO", "PASSUNG": "FIT", "INTRO": "INTRO", "FIT": "FIT"}
    stripped = text.strip()
    if stripped.startswith("{"):  # the model answered as a JSON object: {"S1": "...", "EINLEITUNG": "..."}
        try:
            data = json.loads(stripped)
        except ValueError:
            data = None
        if isinstance(data, dict):
            for key, value in data.items():
                name = str(key).strip().upper()
                if isinstance(value, str) and value.strip() and (ids is None or name in names or name in ids):
                    found.setdefault(names.get(name, name), " ".join(value.split()))
            return found
    marks = [match for match in _MARK.finditer(text)
             if (match.group(1).isupper() or match.group(1).upper() in names)
             and (ids is None or match.group(1).upper() in names or match.group(1).upper() in ids)]
    for index, match in enumerate(marks):
        end = marks[index + 1].start() if index + 1 < len(marks) else len(text)
        name = match.group(1).upper()
        body = " ".join(text[match.end():end].replace("**", "").split()).strip(" #")
        if body and names.get(name, name) not in found:
            found[names.get(name, name)] = body
    return found


# ------------------------------------------------------------------------------------------------- checks


def _numbers(text: str) -> list[float]:
    return sorted(round(item.value, 6) for item in numbers(text))


def _tools(text: str) -> set[str]:
    extractor = atsmatch._extractor("de")
    hits, _ = extractor.dictionary(text, keywords.toks(text))
    return {hit.concept for hit in hits if hit.kind == "tool"}


def guard(line: Line, new: str, plan_: Plan, facts) -> list[str]:
    """Why a returned line may not replace the person's wording; empty when it may."""
    from . import evidence
    new = " ".join(str(new or "").split())
    problems: list[str] = []
    if not new:
        return ["empty"]
    if "—" in new or re.search(r"\s–\s", new):
        problems.append("a dash")
    allowed = _words(line.text) | NEUTRAL
    for concept in line.targets:
        target = plan_.target(concept)
        if target is not None:
            allowed |= target.words
    if line.kind in {"bullet", "proof", "skills"}:
        if len(new) > MAX_GROWTH * len(line.text) + 40:
            problems.append("more than a third longer")
        if _numbers(line.text) != _numbers(new):
            problems.append("the numbers changed")
        if ESTIMATE.search(line.text) and not ESTIMATE.search(new):
            problems.append("the estimate word is gone")
        before_roles = {fold(word) for word in ROLE_WORDS.findall(line.text)}
        # The keyword's own words are no role ("product management" asked for is no "managed").
        term_words = {fold(word) for concept in line.targets if plan_.target(concept)
                      for word in re.findall(r"\w+", plan_.target(concept).term)}
        raised = [word for word in ROLE_WORDS.findall(new) if fold(word) not in before_roles | term_words]
        from .evidence import _english
        if line.kind in {"bullet", "proof"} and _english(line.text) != _english(new):
            problems.append("the line's language changed")
        if raised and line.kind != "skills":
            problems.append(f"a stronger role: {raised[0]}")
        elif line.kind != "skills":
            # The verb of the reworded line is never stronger than the person's own (jobfilter/claims.py):
            # "Arbeitete an Dashboards mit" does not become "Entwickelte Dashboards".
            from . import claims
            level, families, old_words = claims.strongest(line.text)
            new_level, new_families, words = claims.strongest(new)
            if new_level > level or (new_level >= claims.CREATE and not claims.backs(level, families, new_level,
                                                                                     new_families)):
                problems.append(f"a stronger verb than the line: {words[-1] if words else ''}".rstrip(": "))
            # A separable verb keeps its particle at the end ("Arbeitete an Dashboards ... mit"): seen with real
            # Claude Haiku, the keyword was stuck on after it ("... mit, business intelligence") or replaced it.
            last_old = [token.folded for token in tokens(clean(line.text))][-1:]
            last_new = [token.folded for token in tokens(clean(new))][-1:]
            if line.kind == "bullet" and last_old and last_old[0] in claims.PARTICLES and last_new != last_old:
                problems.append(f"the verb lost its ending '{last_old[0]}'")
        if line.kind == "bullet":
            problems += _wedged(line, new, plan_)
            # No activity the line does not have, even a true one of the same station ("Verkürzte ... um rund
            # 20 %. Dokumentierte die Qualitätsprüfungen.", "... durch Dokumentation", real Claude Haiku 2026-12-08).
            from . import claims
            before = {activity_root(word) for word in claims.strongest(line.text)[2]}
            added = [word for word in claims.strongest(new)[2] if activity_root(word) not in before]
            if added:
                problems.append(f"an activity the line does not have: {added[0]}")
            if len(re.findall(r"[.!?](?:\s|$)", new.strip())) > max(1, len(re.findall(r"[.!?](?:\s|$)", line.text.strip()))):
                problems.append("more sentences than the line")
            # The term repeats what the line already says ("dokumentierte die Qualitätsprüfungen mit Dokumentation").
            old_stems = {token.folded[:6] for token in tokens(clean(line.text)) if len(token.folded) >= 6}
            for concept in line.targets:
                target = plan_.target(concept)
                if target is None:
                    continue
                for token in tokens(clean(target.term)):
                    if len(token.folded) >= 6 and token.folded[:6] in old_stems and \
                            fold(target.term) not in fold(line.text):
                        problems.append(f"'{target.term}' repeats a word the line already has")
                        break
        added = sorted({word for word in _words(new) - allowed if not any(word.startswith(other[:5]) or other.startswith(word[:5])
                                                                         for other in allowed if len(other) >= 5)})
        if added and line.kind != "skills":
            problems.append("words that are not in the line or in its keywords' facts: " + ", ".join(added[:5]))
    if line.kind == "bullet" or line.kind == "proof":
        if _tools(line.text) != _tools(new):
            problems.append("the tools changed")
    if line.kind == "skills":
        problems += _skills_problems(line, new, plan_)
    if line.kind == "bullet":
        problems += _letter_check(line, new, facts)
    kind = {"bullet": "cv", "skills": "cv", "proof": "paragraph"}.get(line.kind, "letter")
    problems += [getattr(item, "message", str(item)) for item in evidence.check(new, facts, kind=kind)]
    return problems


def _wedged(line: Line, new: str, plan_: Plan) -> list[str]:
    """A keyword is never appended to or wedged into a CV line (Letters, 2026-12-11: "offizieller Launch 2015 mit
    Marketing.", "(Marketing)", "Marktrecherche für das Marketing", "Referenz-Strategie:"). Allowed: the ad's word in
    place of the person's word when both mean the same (a synonym of the glossary)."""
    from . import claims
    old_text, new_text = " ".join(line.text.split()), " ".join(new.split())
    problems: list[str] = []
    if "(" in new_text and "(" not in old_text:
        problems.append("the keyword was put in brackets")
    if re.match(r"^[^\s:]+(?:\s+[^\s:]+)?:", new_text) and not re.match(r"^[^\s:]+(?:\s+[^\s:]+)?:", old_text):
        problems.append("a label was put before the line")
    old_hyphenated = {fold(word) for word in re.findall(r"[\wÄÖÜäöüß]+(?:-[\wÄÖÜäöüß]+)+", old_text)}
    for word in re.findall(r"[\wÄÖÜäöüß]+(?:-[\wÄÖÜäöüß]+)+", new_text):
        parts = [fold(part) for part in word.split("-")]
        if fold(word) not in old_hyphenated and any(part in _words(old_text) for part in parts):
            problems.append(f"the keyword was joined to a word of the line ('{word}')")
            break
    old_words = _words(old_text) - NEUTRAL
    new_words = _words(new_text) - NEUTRAL
    added, removed = new_words - old_words, old_words - new_words
    if added and not removed:
        problems.append("the keyword was added to the line, not used in place of the person's word")
    elif added:
        same = all(any(word in claims.synonyms(other) or stem(word) in claims.synonyms(other)
                       for other in removed) for word in added)
        if not same:
            problems.append("a word of the line was replaced by one that does not mean the same")
    return problems


_ROOTS = {"konzep": "konzi", "koordi": "koord", "dokume": "dokum"}


def activity_root(word: str) -> str:
    """The same activity in any form (Letters, 2026-12-11): "Konzeption" and "konzipiert", "Durchführung" and
    "führte ... durch", "Aufbau" and "aufgebaut" share a root; "Aufbau" and "aufbereitet" do not. Before, the line
    "Konzeption von ... und Durchführung von ..." reworded as "... konzipiert und ... durchgeführt" was refused as a
    new activity."""
    from . import claims
    folded = fold(word)
    if " ... " in folded:
        verb, _, particle = folded.partition(" ... ")
        folded = particle.strip() + verb.strip()
    for particle in sorted(claims.PARTICLES, key=len, reverse=True):
        if folded.startswith(particle + "ge") and len(folded) > len(particle) + 4:
            folded = particle + folded[len(particle) + 2:]
            break
    else:
        if folded.startswith("ge") and len(folded) > 6:
            folded = folded[2:]
    root = folded[:6] if len(folded) >= 6 else folded
    root = _ROOTS.get(root, root)
    return root[:5]


_LETTER_RULES = {"activity", "overstated", "ability"}


def _letter_check(line: Line, new: str, facts) -> list[str]:
    """A reworded CV line is checked like a letter sentence about its station (Output quality, 2026-12-10): what it
    states must stand in the facts of that station, never stronger. Only what the rewording added counts: the
    person's own line is a fact of its station."""
    from . import evidence
    if not line.place_name or facts is None or not getattr(facts, "uses_ledger", False):
        return []

    def findings(text: str) -> set[str]:
        sentence = f"Bei der {line.place_name} {text[:1].lower() + text[1:]}"
        return {finding.message for finding in evidence.check(sentence, facts, kind="letter")
                if finding.severity == "block" and finding.rule in _LETTER_RULES}

    return sorted(findings(new) - findings(line.text))


def split_items(details: str) -> list[str]:
    from .tailoring import split_items as split
    return split(details)


def _skills_problems(line: Line, new: str, plan_: Plan) -> list[str]:
    old_name, _, old_details = line.text.partition(":")
    new_name, _, new_details = new.partition(":")
    if fold(old_name).strip() != fold(new_name).strip():
        return ["the group name changed"]
    old_items = [fold(item) for item in split_items(old_details)]
    new_items = split_items(new_details)
    problems = []
    if any(item not in {fold(value) for value in new_items} for item in old_items):
        problems.append("an item of the line is gone")
    allowed = {fold(plan_.target(concept).term) for concept in line.targets if plan_.target(concept)}
    extra = [item for item in new_items if fold(item) not in old_items and fold(item) not in allowed]
    if extra:
        problems.append("items no backed keyword asks for: " + ", ".join(extra[:4]))
    # Every new item stands in a confirmed fact as written (a translation or a broader field never does).
    for item in new_items:
        if fold(item) in old_items or fold(item) not in allowed:
            continue
        target = next((plan_.target(concept) for concept in line.targets if plan_.target(concept)
                       and fold(plan_.target(concept).term) == fold(item)), None)
        if target is not None and target.kind != "tool" and (target.sources or target.facts) and not stands_in(
                item, keywords.Keyword(item, item, target.kind, target.priority, 1.0, target.concept),
                target.sources or target.facts):
            problems.append(f"'{item}' does not stand in your facts as written")
    if len({fold(item) for item in new_items}) != len(new_items):
        problems.append("an item twice")
    return problems


# ------------------------------------------------------------------------------------------------- result


@dataclass
class Written:
    cv: dict[str, str]                 # line id -> accepted new text (skills and bullets)
    intro: str
    fit: str
    proofs: list[str]                  # the two proof paragraphs as they go into the letter
    accepted: list[str]
    refused: list[dict[str, Any]]      # {id, text, problems, keywords}
    tokens: dict[str, int]
    request: bool
    request_chars: int = 0
    requests: int = 1
    answers: list[str] = field(default_factory=list)   # the model's answers as they came (kept for measuring)
    # letter_check review (fix round, 2026-12-12): sentences and lines kept although the fact check doubts them,
    # {part, sentence, reasons, original}; part "intro", "company_paragraph", "proof:<id>" or "cv:<id>".
    marks: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


_CONNECTOR_DASH = re.compile(r"\s+[\u2013\u2014]\s+|\u2014")


def correct(text: str) -> tuple[str, list[str]]:
    """Corrections that cannot change a fact, made before the checks: a dash that joins clauses ("Dashboards –
    genau wie gefordert", seen with real Claude Haiku) becomes a comma. A dash between numbers or dates ("2–4")
    stays. Returns the text and what was corrected."""
    fixed, count = _CONNECTOR_DASH.subn(", ", str(text or ""))
    fixed = re.sub(r",\s*,", ",", fixed)
    return fixed, (["a connector dash became a comma"] if count else [])


_SMALL_STARTS = {"in", "im", "mit", "als", "für", "fuer", "ich", "die", "der", "das", "den", "dem", "mein", "meine",
                 "seit", "nach", "bei", "durch", "auf", "aus", "von", "vor", "zu", "zur", "zum", "über", "hiermit",
                 "gerne", "gern", "mich", "ein", "eine", "einen", "da", "wie", "um"}


def _small_start(intro: str) -> str:
    """The opening follows "Sehr geehrte Damen und Herren," and so starts small ("In Ihrer Anzeige" becomes "in
    Ihrer Anzeige"); "Ihre" and the other forms of address keep their capital."""
    first = intro.split(" ", 1)[0] if intro else ""
    if first and first[:1].isupper() and first.casefold() in _SMALL_STARTS:
        return first[:1].lower() + intro[1:]
    return intro


FIT_MIN_WORDS = 40


def _fixed_closing(paragraph: str) -> str:
    """Finish with the proof when the writer adds a generic closing."""
    return re.sub(r"(?:^|(?<=[.!?])\s+)Diese(?:s|r)?\s+Erfahrung[^.!?]*[.!?]?$", "", paragraph.strip())


def letter_reason(problems: Sequence[str]) -> str:
    """Why the letter's opening and fit paragraph were not used, in plain words for the Keywords section."""
    text = " ".join(problems)
    if not problems or problems == ["missing"] or "empty" in text:
        return "Claude did not write the opening and fit paragraph"
    if "says more than" in text or "claims an ability" in text:
        return "Claude wrote more than your facts say (a stronger verb, a new activity or an ability)"
    if "in no fact" in text or "belongs to" in text:
        return "Claude named something your facts do not hold, or put a fact under the wrong station"
    if "words, expected" in text:
        return "the paragraph had the wrong length"
    if "English words" in text:
        return "the German letter contained English words"
    return "a check refused it: " + problems[0][:120]


def write(plan_: Plan, ask: Callable[[str], tuple[str, Mapping[str, Any]]], facts, *, letter_facts=None,
          hook_check: Callable[[dict[str, str]], list[str]] | None = None, split: bool = False,
          hook_judge: Callable[[dict[str, str]], tuple[list[str], list[dict[str, Any]]]] | None = None) -> Written:
    """One request (or with ``split`` two: the CV lines, then the letter), every returned part checked; a refused
    line keeps the person's wording, a refused letter the standard text."""
    has_cv = any(line.kind in {"skills", "bullet"} and line.targets for line in plan_.lines)
    has_letter = any(line.kind in {"intro", "fit"} for line in plan_.lines)
    parts = (["cv"] if has_cv else []) + (["letter"] if has_letter else []) if split else ["all"]
    returned: dict[str, str] = {}
    usage: dict[str, int] = {"input_tokens": 0, "output_tokens": 0}
    prompt = ""
    answers: list[str] = []
    for part in parts:
        text = request(plan_, part=part)
        prompt += text
        answer, used = ask(text)
        answers.append(str(answer or ""))
        for key in usage:
            usage[key] += int((used or {}).get(key) or 0)
        for key, value in parse(answer, {line.id.upper() for line in plan_.lines}).items():
            returned.setdefault(key, value)
    from . import lettercheck
    check_mode = lettercheck.mode()
    marks: list[dict[str, Any]] = []
    accepted: dict[str, str] = {}
    refused: list[dict[str, Any]] = []
    for line in plan_.lines:
        if line.kind in {"intro", "fit"} or line.id not in returned:
            continue
        new = correct(returned[line.id])[0] if line.kind != "skills" else returned[line.id]
        if " ".join(new.split()) == " ".join(line.text.split()):
            continue
        if line.kind in {"skills", "bullet", "proof"} and not line.targets:
            refused.append({"id": line.id, "text": new[:400], "problems": ["the request did not ask for this line"],
                            "keywords": []})
            continue
        problems = guard(line, new, plan_, facts if line.kind != "proof" else (letter_facts or facts))
        if problems and check_mode != "strict" and all(lettercheck.cv_fact_problem(item) for item in problems):
            # letter_check review or off: only fact doubts, so the line stays; in review it is marked for the person.
            if check_mode == "review" and not lettercheck.is_confirmed(new):
                marks.append({"part": f"{'proof' if line.kind == 'proof' else 'cv'}:{line.id}",
                              "sentence": " ".join(new.split()), "original": line.text,
                              "reasons": [f"Your facts do not show this as written ({item})" for item in problems[:3]]})
            problems = []
        if problems:
            refused.append({"id": line.id, "text": new[:400], "problems": problems[:6],
                            "keywords": [plan_.target(concept).term for concept in line.targets if plan_.target(concept)]})
            continue
        accepted[line.id] = " ".join(new.split())
    from .hooks import strip_greeting
    hook = {"intro": _small_start(strip_greeting(correct(returned.get("INTRO", ""))[0])),
            "company_paragraph": _fixed_closing(correct(returned.get("FIT", ""))[0])}
    letter_marks: list[dict[str, Any]] = []
    if hook_judge is not None:
        hook_problems, letter_marks = hook_judge(hook)
    else:
        hook_problems = hook_check(hook) if hook_check else []
    # The fit paragraph retells three facts and ends with the last proof. The general
    # minimum of 55 (jobfilter/hooks.py) is for a free paragraph; from 40 words this one is complete.
    hook_problems = [problem for problem in hook_problems
                     if not (m := re.match(r"company_paragraph: (\d+) words, expected", problem)) or int(m.group(1)) < FIT_MIN_WORDS]
    from . import claims
    for key in ("intro", "company_paragraph"):
        english = claims.english_words(hook[key])
        if english and hook_judge is not None and check_mode != "strict":
            if check_mode == "review":
                sentence = lettercheck.sentence_of(hook[key], english[0])
                letter_marks.append({"part": key, "sentence": sentence,
                                     "reasons": [f"English words in the German letter: {', '.join(english[:4])}"]})
        elif english:
            hook_problems.append(f"{key}: English words in the German letter: {', '.join(english[:4])}")
    intro, fit = (hook["intro"], hook["company_paragraph"]) if hook["intro"] and hook["company_paragraph"] and \
        not hook_problems else ("", "")
    if hook_problems or not (hook["intro"] and hook["company_paragraph"]):
        letter_terms = [plan_.target(concept).term for line in plan_.lines if line.kind == "fit"
                        for concept in line.targets if plan_.target(concept)]
        refused.append({"id": "INTRO+FIT", "text": (hook["intro"] + " ### " + hook["company_paragraph"])[:600],
                        "problems": (hook_problems or ["missing"])[:6], "keywords": letter_terms,
                        "reason": letter_reason(hook_problems or ["missing"])})
    # A refused letter uses the person's own two proof paragraphs and the standard opening: nothing of a refused
    # answer goes into it, not even a reworded proof that passed on its own.
    proofs = [accepted.get(line.id, line.text) if intro else line.text for line in plan_.lines if line.kind == "proof"]
    tokens = {"input": int(usage.get("input_tokens") or 0), "output": int(usage.get("output_tokens") or 0)}
    if intro:
        marks += letter_marks
    else:   # a refused letter keeps nothing of the answer, so none of its marks
        marks = [item for item in marks if str(item["part"]).startswith("cv:")]
    return Written({key: value for key, value in accepted.items() if key[:1] in {"S", "B"}}, intro, fit, proofs,
                   sorted(accepted), refused, tokens, True, len(prompt), len(parts), answers, marks)


def refuse_stuffed(written: "Written", extraction: keywords.Extraction, plan_: "Plan | None" = None) -> list[str]:
    """Keyword stuffing (Letters, 2026-12-11): when the app's own measure finds a keyword in more than two paragraphs
    of the letter, the letter is not accepted as written; the opening and fit paragraph are refused like any other
    failing draft. Returns the stuffed keywords."""
    if not (written.intro and written.fit):
        return []
    letter = "\n".join([written.intro, written.fit, *written.proofs])
    stuffed = coverage(extraction, "", letter)["stuffing"]
    if stuffed:
        problems = [f"keyword stuffing: '{term}' stands in more than two paragraphs of the letter" for term in stuffed[:3]]
        written.refused.append({"id": "INTRO+FIT", "text": (written.intro + " ### " + written.fit)[:600],
                                "problems": problems, "keywords": stuffed[:6],
                                "reason": "the letter repeats a keyword in too many paragraphs (keyword stuffing)"})
        written.intro, written.fit = "", ""
        written.marks = [item for item in written.marks if str(item.get("part") or "").startswith("cv:")]
        if plan_ is not None:   # a refused letter keeps the person's own proof paragraphs, as in write()
            written.proofs = [line.text for line in plan_.lines if line.kind == "proof"]
    return stuffed


# ------------------------------------------------------------------------------------------------- measuring


def coverage(extraction: keywords.Extraction, cv_text: str, letter_text: str, *,
             rows: Sequence[atsmatch.Row] = (), before_cv: str | None = None) -> dict[str, Any]:
    """The share of the ad's keywords in the finished CV, in the letter and in both together, must-haves apart; and
    stuffing: keywords the writing put into more than two lines of the CV (more than the family CV had) or into more
    than two paragraphs of the letter."""
    cv_index = [atsmatch.index(atsmatch.Fact(f"cv{number}", text, "doc", "applied"))
                for number, text in enumerate(_paragraphs(cv_text))]
    letter_index = [atsmatch.index(atsmatch.Fact(f"l{number}", text, "doc", "applied"))
                    for number, text in enumerate(_paragraphs(letter_text))]
    before_index = [atsmatch.index(atsmatch.Fact(f"b{number}", text, "doc", "applied"))
                    for number, text in enumerate(_paragraphs(before_cv))] if before_cv is not None else None
    status = {row.keyword.concept: row.status for row in rows}
    result: dict[str, Any] = {"keywords": [], "stuffing": []}
    for keyword in extraction.keywords:
        in_cv = [item for item in cv_index if atsmatch.method(keyword, item) not in {"", "spelling"}]
        in_letter = [item for item in letter_index if atsmatch.method(keyword, item) not in {"", "spelling"}]
        had = len([item for item in before_index if atsmatch.method(keyword, item) not in {"", "spelling"}]) \
            if before_index is not None else 0
        result["keywords"].append({"term": keyword.term, "canonical": keyword.canonical, "concept": keyword.concept,
                                   "priority": keyword.priority, "kind": keyword.kind, "cv": bool(in_cv),
                                   "letter": bool(in_letter), "status": status.get(keyword.concept, "")})
        if len(in_cv) > max(2, had) or len(in_letter) > 2:
            result["stuffing"].append(keyword.term)
    rows_out = result["keywords"]

    def share(items: list[dict[str, Any]], *where: str) -> float:
        return round(100 * sum(1 for item in items if any(item[name] for name in where)) / len(items), 1) if items else 0.0

    must = [item for item in rows_out if item["priority"] in {"must", "title"}]
    backed_must = [item for item in must if item["status"] == "backed"]
    result.update({
        "cv_percent": share(rows_out, "cv"), "letter_percent": share(rows_out, "letter"),
        "both_percent": share(rows_out, "cv", "letter"),
        "must": {"keywords": len(must), "cv_percent": share(must, "cv"), "letter_percent": share(must, "letter"),
                 "both_percent": share(must, "cv", "letter")},
        "backed_must_in_cv": f"{sum(1 for item in backed_must if item['cv'])} of {len(backed_must)}",
        "backed_must_in_cv_percent": share(backed_must, "cv"),
    })
    return result


def _paragraphs(text: str) -> list[str]:
    return [line.strip() for line in re.split(r"\n+", str(text or "")) if line.strip()]


# ------------------------------------------------------------------------------------------------- the package


def analyse_package(folder: Path, config, *, ad: str, title: str, employer: str, cv_data: Mapping[str, Any],
                    selection: Mapping[str, Any] | None, hidden: Iterable[str] = ()) -> dict[str, Any]:
    """Before "Ich bewerbe mich" (no tokens): the ad's keywords and the estimate, kept in ats_match.json."""
    record = analyse(ad=ad, title=title, employer=employer, cv_data=cv_data, selection=selection, hidden=hidden)
    from .safeio import atomic_write_json
    atomic_write_json(Path(folder) / RECORD, record)
    return record


def analyse(*, ad: str, title: str, employer: str, cv_data: Mapping[str, Any], selection: Mapping[str, Any] | None,
            hidden: Iterable[str] = ()) -> dict[str, Any]:
    """The record of ats_match.json for one ad and the person's current facts (no tokens, nothing written)."""
    from . import evidence
    configured = evidence.configured()
    bank = configured.get("bank") or {}
    tier2 = [str(item) for item in (bank.get("tier2_skills") or [])] if isinstance(bank, Mapping) else []
    extraction = keywords.extract(ad, title, employer, tools=[str(skill) for skill in cv_data.get("skills") or []])
    facts = atsmatch.facts_of(cv_data, configured.get("ledger"), tier2=tier2, selection=selection)
    found = atsmatch.match(extraction, facts, hidden=hidden, cv_data=cv_data)
    return {"version": 1, "extraction": extraction.as_dict(), "match": found.as_dict(),
            "estimate": found.estimate(), "written": None, "after": None}


def load_record(folder: Path) -> dict[str, Any] | None:
    try:
        return json.loads((Path(folder) / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def extraction_of(record: Mapping[str, Any]) -> keywords.Extraction:
    data = dict(record["extraction"])
    data["keywords"] = [keywords.Keyword(**item) for item in data["keywords"]]
    return keywords.Extraction(**data)


def ats_proof(folder: str | Path) -> tuple[str, str] | None:
    """The proof paragraphs as reworded and checked for this package (ats_letter.json), or None."""
    try:
        data = json.loads((Path(folder) / LETTER_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    proofs = [str(text) for text in data.get("proofs") or [] if str(text).strip()]
    return (proofs[0], proofs[1]) if len(proofs) == 2 else None


def _documents(config) -> Path:
    """The person's documents folder (Job App Docs), found next to the profile when the setting is relative."""
    for folder in (Path(config.job_documents_dir), Path(config.applicant_profile_path).parent):
        if folder.is_dir() and (folder.is_absolute() or (folder / "anschreiben_bausteine.yaml").exists()):
            return folder
    return Path(config.applicant_profile_path).parent


def _bank_path(config) -> Path:
    return _documents(config) / "anschreiben_bausteine.yaml"


def current_selection(context: Mapping[str, Any]) -> dict[str, Any]:
    from . import tailoring
    from .cvbuild import validate_selection
    record = context["record"]
    return validate_selection(tailoring.apply(record["base"], record["plan"], tailoring.changes_of(record)),
                              context["cv_data"])


def hidden_keywords(config) -> list[str]:
    """Keywords the person marked "Not mine" (Job App Docs/ats_not_mine.yaml): concepts and comparison keys."""
    import yaml
    path = _documents(config) / NOT_MINE
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        return []
    items = raw.get("not_mine") if isinstance(raw, Mapping) else raw
    out = []
    for item in items or []:
        if isinstance(item, Mapping):
            out += [str(item.get("concept") or ""), *[str(form) for form in item.get("forms") or []]]
        else:
            out.append(str(item))
    return [item for item in out if item]


def write_application(folder: str | Path, config, *, ask: Callable[[str], tuple[str, Mapping[str, Any]]],
                      letter: bool = True, cv: bool = True) -> dict[str, Any]:
    """After "Ich bewerbe mich": one request for this package's CV lines and letter, checked and applied.

    ``cv`` False ("Write again", fix round 2026-12-12): only the letter is written, with the ad's keywords; the CV and
    its marks stay as they are.

    Returns {"done", "reason", "cv_changed", "letter", "refused", "tokens"}. Never raises for a refused answer: the
    rule-based CV and, without accepted letter parts, the standard letter stay."""
    from . import evidence, hooks, tailoring
    from .applications import usable_paragraph_bank as load_paragraph_bank
    from .claude_writer import standard_hook
    from .cvbuild import cv_content, package_context, rebuild_package_cv
    from .cvdata import CvDataError
    from .safeio import atomic_write_json
    folder = Path(folder)
    if not (folder / tailoring.RECORD_NAME).is_file():
        return {"done": False, "reason": "no CV built from data in this package"}
    try:
        context = package_context(folder, config)
    except (OSError, ValueError, CvDataError) as error:
        return {"done": False, "reason": f"the package or the CV data could not be read: {error}"}
    if str(context["manifest"].get("submission_status") or "") == "submitted":
        return {"done": False, "reason": "the application is submitted; its documents stay as sent"}
    selection = current_selection(context)
    record = analyse_package(folder, config, ad=context["ad"], title=context["title"], employer=context["employer"],
                             cv_data=context["cv_data"], selection=selection, hidden=hidden_keywords(config))
    extraction = extraction_of(record)
    configured = evidence.configured()
    bank_data = configured.get("bank") or {}
    tier2 = [str(item) for item in (bank_data.get("tier2_skills") or [])] if isinstance(bank_data, Mapping) else []
    found = atsmatch.match(extraction, atsmatch.facts_of(context["cv_data"], configured.get("ledger"), tier2=tier2,
                                                         selection=selection),
                           hidden=hidden_keywords(config), cv_data=context["cv_data"])
    proofs: list[str] = []
    letter_facts = None
    hook_check = None
    hook_judge = None
    if letter:
        try:
            bank = load_paragraph_bank(_bank_path(config))
        except (OSError, ValueError):
            bank = {}
        try:
            job = hooks._facts(folder, context["manifest"], bank)
        except (OSError, ValueError, KeyError):
            job = None
        if job is not None:
            proofs = [text for text in str(job["proof"]).split("\n") if text.strip()][:2]
            letter_facts = hooks.letter_facts(job, bank)
            proof_text = job["proof"]
            hook_check = lambda hook: hooks.check_hook(hook, "", proof_text, facts=letter_facts)  # noqa: E731
            hook_judge = lambda hook: hooks.judge_hook(hook, "", proof_text, facts=letter_facts)  # noqa: E731
        else:
            letter = False
    # The person unticked a keyword for this job (Keywords window, 2026-12-08): it is not given to Claude.
    left_out = skipped(folder)
    if left_out:
        found = atsmatch.Match(rows=[row for row in found.rows if row.keyword.concept not in left_out],
                               languages=found.languages, degree=found.degree, years=found.years)
    the_plan = plan(found, selection, context["cv_data"], title=context["title"], employer=context["employer"],
                    ad=context["ad"], proofs=proofs)
    if not letter:
        the_plan.lines = [line for line in the_plan.lines if line.kind in {"skills", "bullet"}]
    if not cv:
        the_plan.lines = [line for line in the_plan.lines if line.kind not in {"skills", "bullet"}]
    facts = evidence.facts(ad=context["ad"], title=context["title"], employer=context["employer"])
    written = write(the_plan, ask, facts, letter_facts=letter_facts, hook_check=hook_check, hook_judge=hook_judge)
    refuse_stuffed(written, extraction, the_plan)
    from . import lettercheck
    if cv:
        lettercheck.save_marks(folder, [item for item in written.marks if str(item["part"]).startswith("cv:")],
                               replace="cv")
    lettercheck.save_marks(folder, [item for item in written.marks if not str(item["part"]).startswith("cv:")],
                           replace="letter")
    # The CV: accepted lines become changes the person can undo in the app, checked whole and never longer.
    cv_record = dict(context["record"])
    kept = list(cv_record.get("changes") or [])
    added = []
    for line in the_plan.lines:
        new = written.cv.get(line.id)
        if not new:
            continue
        terms = [the_plan.target(concept).term for concept in line.targets if the_plan.target(concept)]
        if line.kind == "skills":
            name, _, details = new.partition(":")
            before = line.text.partition(":")[2].strip()
            added.append(tailoring.Change(f"ats-skills:{line.id}", "skills-line",
                                          "ATS Match: names " + ", ".join(f"'{term}'" for term in terms) +
                                          " (each backed by a confirmed fact); checked like every CV line",
                                          terms, line.label, before, details.strip()).as_dict())
        else:
            added.append(tailoring.Change(f"ats-bullet:{line.id}", "rephrase",
                                          "ATS Match: reworded by Claude Haiku to name " +
                                          ", ".join(f"'{term}'" for term in terms) + "; checked like every CV line",
                                          terms, line.station, line.text, new).as_dict())
    cv_changed = False
    if added:
        cv_record["changes"] = kept + added
        changes = tailoring.changes_of(cv_record)
        from .cvbuild import validate_selection
        selection_after = validate_selection(tailoring.apply(cv_record["base"], cv_record["plan"], changes),
                                             context["cv_data"])
        family_pages = int((cv_record.get("pages") or {}).get("family") or 0)
        pages = tailoring.page_count(cv_content(context["cv_data"], selection_after, context["profile"]))
        built = {"ok": False, "reason": f"the CV would grow to {pages} pages"} if family_pages and pages > family_pages \
            else rebuild_package_cv(context, cv_record)
        if built["ok"]:
            cv_changed = True
        else:
            written.refused += [{"id": change["id"].split(":", 1)[1], "text": str(change["after"])[:400],
                                 "problems": [built["reason"] or "the whole CV did not pass"],
                                 "keywords": change["terms"]} for change in added]
            cv_record["changes"] = kept
            rebuild_package_cv(context, cv_record)
    letter_source = ""
    if letter and written.intro and written.fit:
        hook = {"intro": written.intro, "company_paragraph": written.fit, "source": "claude-ats"}
        letter_source = hook["source"]
        (folder / "hook.json").write_text(json.dumps(hook, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if len(written.proofs) == 2:
            atomic_write_json(folder / LETTER_FILE, {"proofs": written.proofs, "source": "claude-ats",
                                                     "accepted": [item for item in written.accepted if item[:1] == "P"]})
    elif letter:
        # The keyword letter did not pass (2026-12-08: the generic standard text was too weak): the usual Claude
        # letter writer writes the opening and the fit paragraph with its own checks, after this step. A hook or
        # proof file of an earlier attempt would stop it, so they go.
        from .safeio import discard
        for name in ("hook.json", LETTER_FILE):
            discard(folder / name)
        letter_source = "usual"
    record = load_record(folder) or record
    if not cv:   # the CV lines written before stay on record for the keyword window
        before = record.get("written") or {}
        written.cv = dict(before.get("cv") or {})
        written.refused = [item for item in before.get("refused") or [] if item.get("id") not in {"INTRO+FIT"}
                           and not str(item.get("id") or "").startswith("P")] + written.refused
    letter_refusal = next((item for item in written.refused if item["id"] == "INTRO+FIT"), None)
    if letter_refusal:
        from .claude_writer import save_refused
        save_refused(folder, "claude-ats", written.answers, letter_refusal["problems"])
    record["written"] = {**written.as_dict(), "letter_source": letter_source,
                         "letter_reason": (letter_refusal or {}).get("reason", "") if letter_source in {"standard", "usual"} else "",
                         "placed": {target.term: target.place for target in the_plan.targets},
                         "letter_terms": [target.term for target in the_plan.targets if target.letter]}
    atomic_write_json(folder / RECORD, record)
    return {"done": True, "reason": "", "cv_changed": cv_changed, "letter": letter_source,
            "refused": len(written.refused), "tokens": written.tokens}


def measure_package(folder: str | Path, config) -> dict[str, Any] | None:
    """After the documents are written: the share of the ad's keywords in the finished CV and letter (no tokens)."""
    from .archive import letter_document_text
    from .cvbuild import body_text, cv_content, package_context
    from .safeio import atomic_write_json
    folder = Path(folder)
    record = load_record(folder)
    if record is None:
        return None
    cv_text, family_text = "", None
    try:
        context = package_context(folder, config)
        cv_text = body_text(cv_content(context["cv_data"], current_selection(context), context["profile"]))
        family_text = body_text(cv_content(context["cv_data"], context["record"]["base"], context["profile"]))
    except (OSError, ValueError, KeyError):
        pass
    manifest = {}
    try:
        manifest = json.loads((folder / "application.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        pass
    letter_text = ""
    letter_name = str(manifest.get("cover_letter") or "")
    if letter_name and (folder / letter_name).is_file():
        try:
            letter_text = letter_document_text(folder / letter_name)
        except (OSError, ValueError):
            letter_text = ""
    rows = [atsmatch.Row(keywords.Keyword(**{key: value for key, value in row_keyword(item).items()}), item["status"])
            for item in record["match"]["rows"]]
    record["after"] = coverage(extraction_of(record), cv_text, letter_text, rows=rows, before_cv=family_text)
    atomic_write_json(folder / RECORD, record)
    return record["after"]


def row_keyword(item: Mapping[str, Any]) -> dict[str, Any]:
    return {"term": item["term"], "canonical": item["canonical"], "kind": item["kind"], "priority": item["priority"],
            "weight": item["weight"], "concept": item["concept"], "esco": item.get("esco", ""),
            "group": item.get("group", ""), "where": item.get("where", ""), "knockout": item.get("knockout", False)}
