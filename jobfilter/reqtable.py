"""The requirement table of one job, built before the letter is written (HQ 14 Dec afternoon, Farzad's priority B).

Every requirement and task term of the ad, in the ad's own words, and for each whether she has it (with the line of
her files that backs it), partly (basic knowledge only) or not. No model: the ad's keywords (jobfilter.keywords) matched
to her confirmed facts (jobfilter.atsmatch: CV lines, confirmed ledger entries, skills, education).

The table goes to the writer (job.md, section 7), into the package (keywords.json, merged with any term the writer
adds) and is what the quality record checks the CV and the letter against.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Mapping, Sequence

STATUS = {"backed": "she has it", "basic": "partly", "missing": "missing", "hidden": "missing"}
KINDS = ("task", "skill", "tool", "field", "soft")
# HQ 14 Dec 14:30 (item 1): five classes. Only documented and confirmed terms are written as her experience;
# transferable terms as transferable; inferred and unknown terms never as history: they become questions for her.
CLASSES = ("documented", "confirmed", "inferred", "transferable", "unknown")
AS_EXPERIENCE = {"documented", "confirmed"}


def usable(row: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The backings that may count: a project line is never evidence for a task (HQ Monday test, item 8c: a project's
    "Beratung zu Produkten, Preisen" became her task)."""
    backings = [item for item in row.get("backings") or [] if isinstance(item, Mapping)]
    if str(row.get("kind") or "") == "task":
        backings = [item for item in backings if not str(item.get("fact") or "").startswith("project:")]
    return backings


def classify(row: Mapping[str, Any], inferred_terms: Sequence[str] = ()) -> str:
    """The class of one ad term from its backings: a line of her files (documented), her own answer (confirmed), a
    related line only (transferable: the app's derived names of her stations' work), a task her stations very likely
    had and she has not answered yet (inferred), or nothing (unknown)."""
    backings = usable(row)
    own = [item for item in backings if not str(item.get("fact") or "").startswith("derived:")
           or str(item.get("fact") or "") == "derived:ms-office"]
    if own:
        return "confirmed" if all(item.get("word") for item in own) else "documented"
    if backings:
        return "transferable"
    from .quality import same
    if any(same(row.get("term"), term) for term in inferred_terms):
        return "inferred"
    return "unknown"


def _row(row: Mapping[str, Any], inferred_terms: Sequence[str] = ()) -> dict[str, Any]:
    backings = usable(row)
    kind = classify(row, inferred_terms)
    own = [item for item in backings if not str(item.get("fact") or "").startswith("derived:")
           or str(item.get("fact") or "") == "derived:ms-office"]
    line = (own or backings or [{}])[0]
    status = STATUS.get(str(row.get("status") or ""), "missing") if kind in AS_EXPERIENCE else \
        ("transferable" if kind == "transferable" else "missing")
    if kind in AS_EXPERIENCE and not any(item.get("level") == "applied" for item in own):
        status = "partly"
    return {"term": str(row.get("term") or ""), "kind": str(row.get("kind") or ""),
            "must": str(row.get("priority") or "") in {"must", "title"}, "priority": str(row.get("priority") or ""),
            "class": kind, "status": status, "her_line": str(line.get("text") or "")[:200],
            "station": str(line.get("station") or ""), "source": "table",
            "scope": "station" if line.get("station") else "project" if str(line.get("fact") or "").startswith("project:") else "general",
            "canonical": str(row.get("canonical") or "")}


DEGREE_OR_SIMILAR = re.compile(r"studium|hochschulabschluss|abschluss|bachelor|master|degree", re.I)
SIMILAR = re.compile(r"vergleichbar|oder (?:ä|ae)hnlich|or similar|or comparable|oder eine? (?:vergleichbare|"
                     r"ähnliche|aehnliche)", re.I)


SUBJECTS = {
    "business": r"bwl|betriebswirt|wirtschaft|business|kaufm|management|marketing|kommunikation|vertrieb|handel|"
                r"oekonom|ökonom|econom|international|medien|tourismus|logistik|personal|controlling|finanz",
    "health": r"gesundheit|krankenhaus|klinik|pflegemanagement|medizinmanagement|public health",
    "technical": r"informatik|ingenieur|elektrotechnik|elektronik|maschinenbau|mechatronik|pharma|chemie|physik|"
                 r"mathematik|biolog|verfahrenstechnik|bauingenieur|architektur|computer science|engineering",
    "law": r"jura|rechtswissenschaft|\blaw\b|jurist",
}


def _subjects(text: str) -> set[str]:
    folded = str(text or "").casefold()
    return {name for name, pattern in SUBJECTS.items() if re.search(pattern, folded)}


def degree_subject(requirement: str) -> str:
    subject = re.split(r"\b(?:oder|or)\s+(?:\w+\s+)?(?:vergleichbar\w*|ähnlich\w*|similar|comparable)\b",
                       requirement.casefold(), maxsplit=1)[0]
    return re.sub(r"\b(?:abgeschlossen\w*|erfolgreich\w*|einschlägig\w*|studium|hochschulabschluss|"
                  r"abschluss|bachelor|master|fachrichtung|studiengang|degree|im|in|der|des|ein\w*|bereich)\b",
                  "", subject).strip(" .,:;–-")


def subject_match(requirement: str, her_degrees: Sequence[str]) -> bool | None:
    """None means the advertised subject is unspecified in our subject groups and needs a review."""
    subject = degree_subject(requirement)
    if not subject:
        return bool(her_degrees)
    wanted = _subjects(subject)
    if not wanted:
        return None
    mine = {group for degree in her_degrees for group in _subjects(degree)}
    return bool(wanted & mine)


def subject_fits(requirement: str, her_degrees: Sequence[str]) -> bool:
    return subject_match(requirement, her_degrees) is True


def degrees_of(config) -> list[str]:
    """Her degrees as the CV prints them ("M.Sc. International Business ..."), from her CV data."""
    try:
        import yaml
        cv = yaml.safe_load(Path(config.cv_data_path).read_text(encoding="utf-8")) or {}
    except Exception:  # noqa: BLE001 - none known
        return []
    names = []
    for item in cv.get("education") or []:
        if isinstance(item, Mapping):
            name = " ".join(str(item.get(key) or "") for key in ("degree", "field")).strip()
            if name:
                names.append(name)
    return names


JOIN = re.compile(r"\s+(?:und|sowie|bzw\.?|oder)\s+|\s*,\s*|\s*/\s*")


def split(item: Mapping[str, Any]) -> list[dict[str, Any]]:
    """HQ 15 Dec, item 11 (review 3 P1-8): a combined requirement ("Marktbeobachtung und Wettbewerbsanalyse") becomes
    one row per component, each with the row's status and class, so each component is scored on its own. A term
    whose parts are not each a noun of five letters or more stays whole ("Vertrieb und Kundenbetreuung" splits,
    "Deutsch und Englisch" splits, "MS Office" does not)."""
    term = str(item.get("term") or "")
    parts = [part.strip() for part in JOIN.split(term) if part and part.strip()]
    if len(parts) < 2 or len(term.split()) > 8 or not all(re.match(r"^[A-ZÄÖÜ][\wäöüß-]{4,}", part) for part in parts):
        return [dict(item)]
    return [{**dict(item), "term": part, "parent": term} for part in parts]


def facts_text(fixed: str) -> str:
    """Her facts and CV data from the writer's fixed file: not the instructions above them, not the topics she said
    no to."""
    text = str(fixed or "").split("# Feste Eingaben", 1)[-1]
    for heading in ("## Nicht ihre Erfahrung", "## Erfahrungsbibliothek"):
        text = text.split(heading, 1)[0]
    return text


def approved_facts(config):
    """The CV fields and confirmed ledger statements that can establish writing permission."""
    from .atsmatch import Fact, facts_of
    from .profilecheck import _yaml
    from .occurrence import BASIC, GAP

    def records(name):
        path = getattr(config, name, None)
        return _yaml(Path(path)) if path else {}

    cv = records("cv_data_path")
    ledger = records("evidence_path")
    # Keep project content separate from employment. An ID, school, filename or note is never a skill.
    clean_cv = {
        "work": [{"id": row.get("id"), "title": row.get("title"), "description": row.get("description")}
                 for row in cv.get("work") or [] if isinstance(row, Mapping)],
        "education": [{"id": row.get("id"), "degree": row.get("degree"), "field": row.get("field")}
                      for row in cv.get("education") or [] if isinstance(row, Mapping)],
        "skills": [skill for skill in cv.get("skills") or [] if isinstance(skill, str)],
    }
    facts = facts_of(clean_cv, None)
    for row in cv.get("languages") or []:
        if isinstance(row, Mapping) and row.get("language") and row.get("level"):
            facts.append(Fact("language:" + str(row["language"]), f"{row['language']} {row['level']}",
                              "skills", "applied"))
    for row in cv.get("projects") or []:
        if isinstance(row, Mapping):
            text = " ".join(str(row.get(key) or "") for key in ("title", "description")).strip()
            if text:
                facts.append(Fact("project:" + str(row.get("id") or ""), text, "cv", "applied"))
    for row in ledger.get("entries") or []:
        if not isinstance(row, Mapping) or not row.get("confirmed") or row.get("tier") not in {"T1", "T2"}:
            continue
        if any(isinstance(number, Mapping) and number.get("provenance") == "cannot-confirm"
               for number in row.get("numbers") or []):
            continue
        text = str(row.get("statement") or "").strip()
        if text:
            station = "" if row.get("scope") == "general" else str(row.get("station") or "")
            level = "basic" if row["tier"] == "T2" else "applied"
            facts.append(Fact(str(row.get("id") or ""), text, "ledger", level, station, True))
    bank = records("answer_bank_path")
    for number, name in enumerate(bank.get("tier2_skills") or []):
        if isinstance(name, str) and name.strip():
            facts.append(Fact(f"basic:{number}", name.strip(), "basic", "basic"))
    return [Fact(fact.id, fact.text, fact.source, "basic" if BASIC.search(fact.text) else fact.level,
                 fact.station, fact.word)
            for fact in facts if fact.text and not GAP.search(fact.text)
            and not re.search(r"\b(?:keine[rnms]?|niemals|nie|ohne)\b", fact.text, re.I)]


def her_records_text(config) -> str:
    return "\n".join(fact.text for fact in approved_facts(config) if fact.level == "applied")


def _match_approved(row: Mapping[str, Any], indexes) -> dict[str, Any]:
    """Reuse the ATS matcher, using only live evidence and never the cached backing text."""
    from .atsmatch import Backing, method
    from .keywords import Keyword
    from .occurrence import exact
    term = str(row.get("term") or "")
    keyword = Keyword(term, str(row.get("canonical") or term), str(row.get("kind") or ""),
                      str(row.get("priority") or ""), 1, str(row.get("concept") or ""),
                      esco=str(row.get("esco") or ""))
    backings = []
    for item in indexes:
        fact = item.fact
        if keyword.kind == "task" and fact.id.startswith(("project:", "edu:")):
            continue
        how = method(keyword, item)
        # A name such as Power BI is often written inside a hyphenated compound.
        names_tool = keyword.kind == "tool" and exact(term, fact.text)
        if how or named_in(term, fact.text) or names_tool or (term.casefold() == "anfragen" and exact(term, fact.text)):
            backings.append(vars(Backing(fact.id, fact.text, how or "exact", fact.level, fact.source,
                                        fact.station, fact.word)))
    backings.sort(key=lambda item: item["level"] != "applied")
    status = "backed" if any(item["level"] == "applied" for item in backings) else "basic" if backings else "missing"
    return {**row, "status": status, "backings": backings}


def build(folder: Path, config, context: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    """The rows for this package: from ats_match.json when Prepare made one, else matched now. This table, made before
    writing, is final (HQ 14 Dec 21:00, P0.1): it alone says what may be written as her experience and it is the
    only denominator of every score. A term her files name literally (MS Office, Englisch) is set here, before
    writing, never afterwards."""
    folder = Path(folder)
    rows: Sequence[Mapping[str, Any]] = []
    try:
        record = json.loads((folder / "ats_match.json").read_text(encoding="utf-8"))
        rows = record.get("rows") or (record.get("match") or {}).get("rows") or []
    except (OSError, ValueError):
        rows = []
    if not rows:
        try:
            from . import chance, keywords
            from .agentwriter import ad_text
            manifest = json.loads((folder / "application.json").read_text(encoding="utf-8-sig"))
            context = context or chance.context(config)
            cv_data = context.get("cv_data") or {}
            extraction = keywords.extract(ad_text(folder)[0], str(manifest.get("title") or ""),
                                          str(manifest.get("employer") or ""),
                                          tools=[str(skill) for skill in cv_data.get("skills") or []])
            rows = [keyword.as_dict() for keyword in extraction.keywords]
        except Exception:  # noqa: BLE001 - without a table the writer reads the ad as before
            return []
    try:
        from .enrichment import open_terms
        inferred = open_terms(Path(config.job_documents_dir)) if config is not None else []
    except Exception:  # noqa: BLE001 - without proposals nothing is inferred
        inferred = []
    from .atsmatch import index
    indexes = [index(fact) for fact in approved_facts(config)]
    her_degrees = degrees_of(config)
    table, seen = [], set()
    for row in rows:
        item = _row(_match_approved(row, indexes), inferred)
        key = item["term"].casefold()
        if not item["term"] or key in seen or str(row.get("priority") or "") == "body" and item["status"] == "missing":
            continue
        seen.add(key)
        degree = DEGREE_OR_SIMILAR.search(item["term"]) and SIMILAR.search(item["term"] + " " + str(row.get("where") or ""))
        if degree and her_degrees and subject_fits(item["term"], her_degrees):
            # HQ Monday test, item 8a: "Abgeschlossenes Studium ... oder vergleichbar" is met by her degree; the CV's
            # education line carries it.
            # Filtering equivalence only: the CV and letter state her actual degree, never the advertised one.
            item.update({"status": "she has it", "class": "documented", "her_line": her_degrees[0],
                         "source": "her degree", "synonyms": her_degrees, "advertised_subject": degree_subject(item["term"]),
                         "comparable_for_filtering": True,
                         "may_claim_qualification": False})
        parts = split(item)
        if len(parts) == 1 or item.get("may_claim_qualification") is False:
            table.append(item)
        else:
            for part in parts:
                term = part["term"]
                new = _row(_match_approved({**row, "term": term, "canonical": term, "concept": "", "esco": ""}, indexes),
                           inferred)
                table.append({**new, "parent": item["term"]})
    order = {"must": 0, "title": 0, "task": 1, "nice": 2, "body": 3}
    return sorted(table, key=lambda item: (order.get(item["priority"], 4), item["status"] != "she has it"))


def section(table: Sequence[Mapping[str, Any]]) -> str:
    """Section 7 of job.md: one line per term."""
    if not table:
        return ""
    lines = ["## 7. Anforderungstabelle (vom Programm aus ihren Dateien; Pflicht für Lebenslauf und Brief)", "",
             "Jede Zeile: Begriff der Anzeige | Pflicht oder nicht | Art | Klasse | Status | ihre Zeile. Klassen: "
             "documented (eine Zeile ihrer Dateien) und confirmed (ihre Antwort mit Ort): als ihre Erfahrung, in den "
             "Worten der Anzeige im Lebenslauf (Kopfzeile, Profil oder Fachkompetenzen) und, wenn Pflicht, im Brief "
             "mit Station oder Ergebnis; \"partly\" nur als Grundkenntnisse. transferable: nur als übertragbare "
             "Erfahrung (\"übertragbar\", \"vergleichbar\"). inferred und unknown: nie als ihre Erfahrung und nie "
             "als Vergangenheit; eine Lücke nennt der Brief nur, wenn die Anzeige sie verlangt.", ""]
    lines.append("Belege gelten nur im genannten Umfang. Allgemeine Angaben bleiben ohne Arbeitgeberzuordnung.")
    for item in table:
        if item.get("may_claim_qualification") is False:
            lines.append(f"- {item['term']} | Nur für die Stellenprüfung vergleichbar. "
                         f"Im Lebenslauf und Brief nur den tatsächlichen Abschluss nennen: {item['her_line']}. "
                         "Den geforderten Abschluss oder eine Gleichwertigkeit nicht als ihre Qualifikation ausgeben.")
            continue
        lines.append(f"- {item['term']} | {'Pflicht' if item['must'] else 'weitere'} | {item['kind']} | "
                     f"{item.get('class', '')} | {item['status']} | {item['her_line'] or '-'} | "
                     f"{item.get('scope', '')} {item.get('station', '')}".rstrip())
    return "\n".join(lines)


GENERIC_NAMED = re.compile(r"^(?:erfahrung|kenntnisse|kunden|vertrieb|arbeit|team|analyse|daten)$", re.I)


def named_in(term: str, her_text: str) -> str:
    """The line of her files that names the term itself as a whole word (at least four letters, not a generic word),
    or ""."""
    from .quality import fold
    wanted = " ".join(fold(term).split())
    if len(wanted) < 4 or GENERIC_NAMED.match(wanted):
        return ""
    pattern = re.compile(rf"(?<![\w-]){re.escape(wanted)}(?![\w-])")
    for line in str(her_text or "").splitlines():
        if pattern.search(" ".join(fold(line).split())):
            return line.strip(" -:")[:200]
    return ""


def _traced(line: str, her_text: str) -> bool:
    from .quality import fold
    line = " ".join(fold(line).split())
    return len(line) >= 12 and line in " ".join(fold(her_text).split())


def merge(table: Sequence[Mapping[str, Any]], written: Mapping[str, Any] | None, her_text: str = "") -> dict[str, Any]:
    """keywords.json: the table exactly as it was made before writing (HQ 14 Dec 21:00, P0.1). What the writer
    proposes (another status, another line of her files, a term the table does not name) changes no class, no
    status, no score and no permission: it is kept apart in "writer_proposals" and becomes a question for her."""
    from .quality import same
    rows = [dict(item) for item in table]
    proposals: list[dict[str, Any]] = []
    for item in (written or {}).get("requirements") or []:
        if not isinstance(item, Mapping) or not str(item.get("term") or "").strip():
            continue
        term = str(item.get("term")).strip()
        status, line = str(item.get("status") or ""), str(item.get("her_line") or "")
        match = next((row for row in rows if same(term, row["term"])), None)
        if match is not None and (status == match["status"] or status not in {"she has it", "partly"}):
            continue   # the writer agrees with the table, or claims nothing more
        proposals.append({"term": term, "kind": str(item.get("kind") or (match or {}).get("kind") or ""),
                          "must": bool(item.get("must")) if match is None else bool(match.get("must")),
                          "writer_status": status or "missing", "her_line": line[:200],
                          "line_in_her_files": _traced(line, her_text),
                          "table_status": match["status"] if match else "not in the table",
                          "table_class": match.get("class", "") if match else ""})
    return {**dict(written or {}), "requirements": rows, "writer_proposals": proposals, "table": True,
            "frozen": True}


def proposal_questions(docs: Path, proposals: Sequence[Mapping[str, Any]]) -> int:
    """The writer's proposals that would change what she has become questions for her (same store as the profile
    questions, never asked twice). Returns how many were added."""
    from . import enrichment
    docs = Path(docs)
    asked = enrichment._asked(docs)
    new, seen = [], set()
    for item in proposals:
        if item.get("writer_status") not in {"she has it", "partly"}:
            continue
        key = enrichment._fold(item.get("term"))
        if not key or key in asked or key in seen:
            continue
        seen.add(key)
        new.append({"kind": "skill", "topic": key, "terms": [str(item["term"])],
                    "question": enrichment.skill_question(str(item["term"])), "stations": [],
                    "source": "the letter writer thought her files show it" +
                              (f" (\"{item['her_line'][:80]}\")" if item.get("her_line") else ""),
                    "detail": enrichment.DETAIL, "status": "open"})
    if new:
        enrichment.write(docs.parent, new, docs)
    return len(new)
