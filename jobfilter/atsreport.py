"""The ATS Match section of the app, per job (ATS Match chat, step 5; setting ``ats_match``).

What the person sees for one job, without a token:
- before "Ich bewerbe mich": the estimate (how many of the ad's keywords confirmed facts back, must-haves apart);
- after the documents are written: the share of the ad's keywords in the CV, in the letter and in both, must-haves
  apart (a match estimate, never an "ATS score": no public evidence shows one formula);
- the keywords no confirmed fact backs, must-haves first, each with its kind, where the ad names it and in how many
  of the person's jobs it comes up (the missing fact that costs most is seen first);
- the keywords Claude was given but did not place, and those whose line the checks refused;
- knock-out conditions apart: required languages and levels, years of experience, degree.

What the person can do: "I have this" with level (applied or basic), the job, study or project it belongs to and one
true sentence: a confirmed ledger entry resting on the person's word (``Auskunft der Person, <date>``) in the
existing schema, checked like every other entry (``detail.check_entry``). "Not mine" hides the keyword for later jobs
(``Job App Docs/ats_not_mine.yaml``). Then this job's CV is rebuilt with the new facts (locally; after "Ich bewerbe
mich" also the letter, one request), and the re-setup applies new facts to every family CV (the person approves each
change) and leaves a note for the guide chat to turn them into letter material (Farzad's decision, 2026-12-05). The
app never adds a keyword by itself and never suggests claiming a skill.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Mapping

import yaml

from . import atsmatch, atswriter, keywords
from .keywords import fold

RESETUP_NOTE = "ats_resetup.md"
LEVELS = {"applied": "T1", "basic": "T2"}


# ------------------------------------------------------------------------------------------------- reading


def _record(folder: Path, config) -> dict[str, Any] | None:
    """The package's ats_match.json, made now (no tokens) when it is missing."""
    record = atswriter.load_record(folder)
    if record is not None:
        return record
    from .cvbuild import package_context
    from .cvdata import CvDataError
    try:
        context = package_context(folder, config)
    except (OSError, ValueError, CvDataError):
        return None
    return atswriter.analyse_package(folder, config, ad=context["ad"], title=context["title"],
                                     employer=context["employer"], cv_data=context["cv_data"],
                                     selection=atswriter.current_selection(context),
                                     hidden=atswriter.hidden_keywords(config))


def frequency(output_dir: Path) -> dict[str, int]:
    """In how many of the person's prepared jobs each keyword without a fact comes up (by concept)."""
    counts: dict[str, int] = {}
    for path in Path(output_dir).glob("*/" + atswriter.RECORD):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for concept in {row["concept"] for row in record["match"]["rows"] if row["status"] in {"missing", "basic"}}:
            counts[concept] = counts.get(concept, 0) + 1
    return counts


def skills_prompt(config, *, per_family: int = 15) -> str:
    """The message for the person's setup chat (Farzad, 2026-12-08: the family CVs should carry the skills their jobs
    ask for, found once in the setup chat rather than job by job). Per family: the skills of the prepared jobs'
    ads that no confirmed fact backs yet, the most frequent first. No tokens; nothing is decided here."""
    from .app import _queue_rows   # noqa: PLC0415 - the queue rows of the app
    hidden = {str(item) for item in atswriter.hidden_keywords(config)}
    families: dict[str, dict[str, dict[str, Any]]] = {}
    jobs: dict[str, int] = {}
    for row in _queue_rows(Path(config.application_output_dir)):
        try:
            manifest = json.loads((Path(str(row["package_dir"])) / "application.json").read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        family = str(manifest.get("primary_cv_family") or "").strip()
        record = atswriter.load_record(Path(str(row["package_dir"])))
        if not family or not record:
            continue
        jobs[family] = jobs.get(family, 0) + 1
        seen: set[str] = set()
        for item in record.get("match", {}).get("rows") or []:
            if item.get("status") not in {"missing", "basic"} or item.get("kind") not in {"tool", "skill", "method"}:
                continue
            concept = str(item.get("concept") or "")
            if not concept or concept in hidden or concept in seen:
                continue
            term = str(item.get("term") or "")
            if " " not in term.strip() and term == term.lower():
                continue   # a single small word ("communication", "challenge") is no skill to ask about
            seen.add(concept)
            entry = families.setdefault(family, {}).setdefault(concept, {"term": str(item.get("term") or ""), "jobs": 0,
                                                                          "basic": item.get("status") == "basic"})
            entry["jobs"] += 1
    if not families:
        return ("Skills round (JobAppAuto): please follow guide/13_maintenance.md, part \"Skills round\", for my family "
                "CVs. The app found no prepared job with keywords yet.")
    out = [
        "Skills round for my family CVs (JobAppAuto). Please follow guide/13_maintenance.md, part \"Skills round\".",
        "The ads of my prepared jobs ask for the skills below, but nothing in my evidence ledger backs them yet. Ask me "
        "about each one once, in boxes of four: \"Used in a job or study\" (then which one, offered as choices), "
        "\"Basic knowledge (course or self-study)\", or \"Not mine\". Write each answer as a confirmed fact on my word, "
        "add the confirmed ones to the family CVs (applied ones to the fitting skills line, basic ones to "
        "Grundkenntnisse), put \"Not mine\" into ats_not_mine.yaml, and run the checks of stage 11. Never add a skill I "
        "did not confirm, and never write basic knowledge as experience.",
        "",
    ]
    for family in sorted(families):
        ranked = sorted(families[family].values(), key=lambda value: (-value["jobs"], value["term"].casefold()))
        listed = [f"{value['term']} ({value['jobs']} of {jobs[family]} jobs{', now basic only' if value['basic'] else ''})"
                  for value in ranked[:per_family]]
        out.append(f"{family}: " + "; ".join(listed))
    return "\n".join(out)


def stations(config) -> list[dict[str, str]]:
    """Where a new fact can belong: the jobs and studies of the CV data, and "no station" (a course, a project)."""
    from .cvdata import load_cv_data
    try:
        cv = load_cv_data(config.cv_data_path)
    except Exception:  # noqa: BLE001 - without CV data a fact has no station
        return [{"id": "", "label": "No job or study (course, certificate, project)"}]
    out = [{"id": str(item.get("id") or ""), "label": f"{item.get('title', '')}, {item.get('employer', '')}"}
           for item in cv.get("work") or []]
    out += [{"id": str(item.get("id") or ""), "label": " ".join(str(item.get(name) or "") for name in
                                                                  ("degree", "field", "school")).strip()}
            for item in cv.get("education") or []]
    return out + [{"id": "", "label": "No job or study (course, certificate, project)"}]


def section(folder: Path, config, *, confirmed: bool = False) -> dict[str, Any]:
    """Everything the app's section shows for one job."""
    record = _record(folder, config)
    if record is None:
        raise ValueError("This package has no CV built from data; ATS Match needs the CV data and the evidence ledger.")
    counts = frequency(Path(config.application_output_dir))
    rows = record["match"]["rows"]

    def item(row: Mapping[str, Any]) -> dict[str, Any]:
        return {"term": row["term"], "canonical": row["canonical"], "concept": row["concept"], "kind": row["kind"],
                "priority": row["priority"], "must": row["priority"] in {"must", "title"}, "where": _plain(row["where"]),
                "status": row["status"], "jobs": counts.get(row["concept"], 0), "knockout": row.get("knockout", False),
                "facts": [{"id": backing["fact"], "text": backing["text"], "method": backing["method"],
                           "level": backing["level"], "word": backing.get("word", False)}
                          for backing in row.get("backings") or []][:3]}

    left_out = atswriter.skipped(folder)
    backed = [{**item(row), "send": row["concept"] not in left_out} for row in rows
              if row["status"] == "backed" and row["kind"] != "field"]
    backed.sort(key=lambda value: (not value["must"], value["term"].lower()))
    missing = [item(row) for row in rows if row["status"] in {"missing", "basic"}]
    missing.sort(key=lambda value: (not value["must"], -value["jobs"]))
    from .autofill import letter_review
    review = letter_review(folder)
    written = record.get("written") or {}
    placed = written.get("placed") or {}
    after = record.get("after") or {}
    in_documents = {row["concept"]: row for row in after.get("keywords") or []}
    not_placed = []
    for row in rows:
        if row["status"] != "backed" or not written:
            continue
        mark = in_documents.get(row["concept"], {})
        if after and not mark.get("cv") and not mark.get("letter"):
            not_placed.append({"term": row["term"], "place": placed.get(row["term"], ""), "priority": row["priority"]})
    refused = [{"id": entry["id"], "keywords": entry.get("keywords") or [], "problems": entry.get("problems") or []}
               for entry in written.get("refused") or []]
    extraction = record["extraction"]
    match = record["match"]
    knockouts = {
        "languages": match.get("languages") or [], "years": match.get("years") or {},
        "degree": extraction.get("degree") or {},
        "musts": [row["term"] for row in rows if row.get("knockout") and row["status"] != "backed"],
    }
    return {
        "title": extraction.get("title") or "", "employer": extraction.get("employer") or "",
        "language": extraction.get("language") or "", "estimate": record.get("estimate") or match.get("estimate"),
        "after": {key: after.get(key) for key in ("cv_percent", "letter_percent", "both_percent", "must",
                                                   "backed_must_in_cv", "stuffing")} if after else None,
        "keywords": [item(row) for row in rows], "backed": backed, "missing": missing, "not_placed": not_placed, "refused": refused,
        "knockouts": knockouts, "stations": stations(config), "confirmed": confirmed,
        "written": bool(written),
        "letter_source": "standard" if review and not review.get("letter_marks") else written.get("letter_source", ""),
        "letter_marks": review.get("letter_marks") or [],
        "letter_reason": review.get("letter_reason") or written.get("letter_reason", ""),
        "tokens": written.get("tokens") or {},
        "proof_fit": _proof_fit(folder),
        "label": "Match estimate (not an ATS score: no public evidence shows one formula for all systems)",
    }


def _proof_fit(folder: Path) -> dict[str, Any] | None:
    """Do the letter's two proofs serve a must-have of the ad that the person's facts back (Output quality,
    2026-12-10)? From letter_brief.json; None when the choice was not measured (no ledger)."""
    import json
    try:
        brief = json.loads((Path(folder) / "letter_brief.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    warnings = {str(key): [str(item) for item in value] for key, value in (brief.get("proof_warnings") or {}).items()}
    if "proof_fit" not in brief and not warnings:
        return None
    # The fact check's warnings for the letter's stored paragraphs (Output quality review, 2026-12-11): they stay in
    # the letter unless strict_paragraph_bank is on; the window shows each with its sentence and fact.
    return {"fit": bool(brief.get("proof_fit", True)), "must": list(brief.get("proof_must") or []),
            "backed": list(brief.get("proof_must_backed") or []), "keys": list(brief.get("proof_keys") or []),
            "warnings": warnings}


# ------------------------------------------------------------------------------------------------- acting


def _row(folder: Path, config, concept: str) -> dict[str, Any]:
    record = _record(folder, config)
    row = next((row for row in (record or {}).get("match", {}).get("rows", []) if row["concept"] == concept), None)
    if row is None:
        raise ValueError("This keyword is not in this job's ad.")
    return row


import threading
_WRITE = threading.Lock()   # two quick clicks once wrote the same new id twice (2026-12-08)


def _plain(text: str) -> str:
    import re
    return " ".join(re.sub(r"<[^>]{0,200}>", " ", str(text or "")).split())


def add_fact(folder: Path, config, **kwargs) -> dict[str, Any]:
    with _WRITE:
        return _add_fact(folder, config, **kwargs)


def _add_fact(folder: Path, config, *, concept: str, level: str, station: str, sentence: str,
             day: str = "") -> dict[str, Any]:
    """"I have this": one confirmed ledger entry resting on the person's word, checked like every other entry.

    The sentence must name the keyword (so the fact backs it) and must be true; nothing else is added."""
    from . import detail, evidence
    from .cvdata import load_cv_data
    from .ledger import load_ledger
    if level not in LEVELS:
        raise ValueError("Choose applied (used in a job, study or project) or basic (only learned).")
    sentence = " ".join(str(sentence or "").split())
    row = _row(folder, config, concept)
    if not sentence:
        # One click (2026-12-08): the person says "used in this job or study" or "I know it (basic)"; the fact says
        # exactly that and nothing more.
        sentence = f"{row['term']} in der Praxis eingesetzt." if level == "applied" else f"Grundkenntnisse in {row['term']}."
    if len(sentence) < 8:
        raise ValueError("Write one true sentence about it (what you did with it, where).")
    keyword = keywords.Keyword(**atswriter.row_keyword(row))
    probe = atsmatch.index(atsmatch.Fact("new", sentence, "ledger", "applied"))
    if not atsmatch.method(keyword, probe):
        raise ValueError(f"Name '{row['term']}' in the sentence, so that the fact backs this keyword.")
    bank_path = Path(config.answer_bank_path)
    try:
        bank = yaml.safe_load(bank_path.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        bank = {}
    tier2 = [str(item) for item in (bank.get("tier2_skills") or []) if str(item).strip()]
    tools = [row["term"]] if row["kind"] == "tool" else []
    if tools:
        # The checker knows some tools by a shorter name too ("Dynamics 365" in "Microsoft Dynamics 365"): the fact
        # lists every name of the tool it shows, so the checker finds each of them in the facts.
        from .evidence import TOOLS
        for name in TOOLS:
            if fold(name) != fold(tools[0]) and fold(name) in fold(tools[0]) and len(name) > 3:
                start = fold(sentence).find(fold(name))
                if start >= 0:
                    tools.append(sentence[start:start + len(name)])
    if level == "basic" and tools and fold(tools[0]) not in {fold(item) for item in tier2}:
        tier2.append(tools[0])     # a basic-knowledge tool belongs on the answer bank's tier2_skills list
    cv_data = load_cv_data(config.cv_data_path, tier2_skills=tier2)
    ledger_path = Path(config.evidence_path)
    raw = yaml.safe_load(ledger_path.read_text(encoding="utf-8")) if ledger_path.is_file() else {}
    raw = raw if isinstance(raw, Mapping) else {"entries": raw or []}
    existing = [str(item.get("id") or "") for item in raw.get("entries") or [] if isinstance(item, Mapping)]
    day = day or date.today().isoformat()
    # A number inside the keyword's name ("Microsoft Dynamics 365") is part of the name, not a claim: it is recorded
    # as the name's own number so that the ledger's rule (every number has a provenance) holds.
    import re
    named = [{"value": value, "unit": row["term"], "provenance": "verifiable"}
             for value in re.findall(r"\d+(?:[.,]\d+)?", row["term"]) if value in sentence]
    entry = detail.build_entry(entry_id=detail.new_seed_id(existing), station=station, statement=sentence,
                               tools=tools, tier=LEVELS[level], day=day, numbers_given=named)
    entry, problems = detail.check_entry(entry, raw, cv_data, tier2=tier2, bank=bank)
    if level == "basic" and entry.get("tools"):
        # Basic knowledge: every tool the sentence names goes on the tier2_skills list, then the check runs again.
        tier2 += [name for name in entry["tools"] if fold(name) not in {fold(item) for item in tier2}]
        cv_data = load_cv_data(config.cv_data_path, tier2_skills=tier2)
        entry, problems = detail.check_entry(entry, raw, cv_data, tier2=tier2, bank=bank)
    if problems:
        raise ValueError("The sentence was not saved: " + "; ".join(problems[:3]))
    known_basic = {fold(item) for item in bank.get("tier2_skills") or []}
    if level == "basic" and any(fold(name) not in known_basic for name in entry.get("tools") or []):
        from .answerbank import load_bank, write_bank
        loaded = load_bank(bank_path)
        loaded["tier2_skills"] = [*loaded.get("tier2_skills", []),
                                  *[name for name in entry.get("tools") or [] if fold(name) not in known_basic]]
        write_bank(bank_path, loaded)
    detail.append_entry(ledger_path, entry, cv_data=cv_data, tier2=tier2)
    evidence.reset()
    evidence.configure(cv_data_path=config.cv_data_path, ledger_path=ledger_path,
                       profile=config.applicant_profile_path, bank=bank_path, selection_dir=config.cv_selection_dir)
    _mark_new(config, entry, row["term"])
    reanalyse(folder, config)
    return {"saved": entry["id"], "entry": entry}


def not_mine(folder: Path, config, *, concept: str) -> dict[str, Any]:
    with _WRITE:
        return _not_mine(folder, config, concept=concept)


def _not_mine(folder: Path, config, *, concept: str) -> dict[str, Any]:
    """"Not mine": the keyword is hidden for later jobs (it still counts in the share of the ad)."""
    row = _row(folder, config, concept)
    path = atswriter._documents(config) / atswriter.NOT_MINE
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        raw = {}
    items = list(raw.get("not_mine") or []) if isinstance(raw, Mapping) else []
    if not any(isinstance(item, Mapping) and item.get("concept") == concept for item in items):
        items.append({"term": row["term"], "concept": concept, "forms": [keywords.key(row["term"], "de"),
                                                                        keywords.key(row["term"], "en")],
                      "since": date.today().isoformat()})
    from .safeio import atomic_write_text
    atomic_write_text(path, "# Keywords you marked \"Not mine\" in the app (ATS Match). Delete a line to see it again.\n"
                      + yaml.safe_dump({"not_mine": items}, allow_unicode=True, sort_keys=False))
    reanalyse(folder, config)
    return {"hidden": row["term"]}


def reanalyse(folder: Path, config) -> dict[str, Any] | None:
    """The estimate again with the person's current facts (no tokens); what was written stays recorded."""
    from .cvbuild import package_context
    from .cvdata import CvDataError
    old = atswriter.load_record(folder) or {}
    try:
        context = package_context(folder, config)
    except (OSError, ValueError, CvDataError):
        return None
    record = atswriter.analyse_package(folder, config, ad=context["ad"], title=context["title"],
                                       employer=context["employer"], cv_data=context["cv_data"],
                                       selection=atswriter.current_selection(context),
                                       hidden=atswriter.hidden_keywords(config))
    if old.get("written") or old.get("after"):
        from .safeio import atomic_write_json
        record["written"], record["after"] = old.get("written"), old.get("after")
        atomic_write_json(Path(folder) / atswriter.RECORD, record)
    return record


def rebuild_cv(folder: Path, config) -> dict[str, Any]:
    """This job's CV tailored again from the family CV with the person's current facts (rule-based, no tokens).
    The changes made before are replaced; the person's undo of a single change is lost for this rebuild."""
    from .cvbuild import load_selection, package_context, rebuild_package_cv, tailored_selection
    from .safeio import atomic_write_json
    context = package_context(folder, config)
    record = context["record"]
    if str(context["manifest"].get("submission_status") or "") == "submitted":
        raise ValueError("The application is submitted: its CV stays as it was sent.")
    family = str(record.get("family") or "")
    try:
        bank = yaml.safe_load(Path(config.answer_bank_path).read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        bank = {}
    tier2 = [str(item) for item in (bank.get("tier2_skills") or [])]
    base = load_selection(Path(config.cv_selection_dir) / f"{family}.yaml", context["cv_data"])
    _, new_record = tailored_selection(config, family, base, context["cv_data"], context["profile"],
                                       ad=context["ad"], title=context["title"], employer=context["employer"],
                                       tier2=tier2)
    if new_record is None:
        raise ValueError("The CV could not be tailored (no evidence ledger or no ad text).")
    new_record["cv_file"] = record.get("cv_file") or context["manifest"].get("selected_cv")
    built = rebuild_package_cv(context, new_record)
    if not built["ok"]:
        raise ValueError(f"The rebuilt CV did not pass the checks: {built['reason']}")
    for name in (atswriter.LETTER_FILE,):
        target = Path(folder) / name
        if target.exists():
            atomic_write_json(target, {"proofs": [], "source": "outdated"})
    reanalyse(folder, config)
    return {"rebuilt": True, "cv_version": built.get("cv_version"), "changes": built.get("changes")}


# ------------------------------------------------------------------------------------------------- re-setup


def _new_facts_path(config) -> Path:
    return atswriter._documents(config) / "ats_new_facts.yaml"


def _mark_new(config, entry: Mapping[str, Any], term: str) -> None:
    """New facts from "I have this" wait for the re-setup (the family CVs and the guide chat's letter material)."""
    path = _new_facts_path(config)
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        raw = {}
    items = list(raw.get("new") or [])
    items.append({"id": entry["id"], "keyword": term, "statement": entry["statement"], "tier": entry["tier"],
                  "station": entry.get("station") or "", "tools": list(entry.get("tools") or []), "done": False})
    from .safeio import atomic_write_text
    atomic_write_text(path, "# Facts added in the app (ATS Match, \"I have this\") that the re-setup has not applied yet.\n"
                      + yaml.safe_dump({"new": items}, allow_unicode=True, sort_keys=False))


def resetup_plan(config) -> dict[str, Any]:
    """What the re-setup would change: per family CV the new skills items (applied facts to the best skills line,
    basic knowledge to the Grundkenntnisse line), nothing else. The person approves each family."""
    from .cvbuild import iter_families
    from .tailoring import split_items
    try:
        raw = yaml.safe_load(_new_facts_path(config).read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        raw = {}
    new = [item for item in raw.get("new") or [] if not item.get("done")]
    families = []
    for path in iter_families(config.cv_selection_dir):
        try:
            selection = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except (OSError, ValueError):
            continue
        present = {fold(value) for line in selection.get("competencies") or []
                   for value in split_items(str(line.get("details") or ""))}
        present |= {fold(value) for value in selection.get("basic_knowledge") or []}
        changes = []
        for item in new:
            name = item["keyword"]
            if fold(name) in present:
                continue
            if item["tier"] == "T2":
                changes.append({"fact": item["id"], "item": name, "line": "Grundkenntnisse"})
            else:
                lines = selection.get("competencies") or []
                best = max(lines, key=lambda line: len(set(fold(str(line.get("details") or "")).split())
                                                         & set(fold(item["statement"]).split())), default=None)
                changes.append({"fact": item["id"], "item": name, "line": str(best.get("name")) if best else ""})
        if changes:
            families.append({"family": path.stem, "changes": changes})
    return {"new": new, "families": families}


def resetup_apply(config, family: str, items: Iterable[str]) -> dict[str, Any]:
    """Add the approved items to one family's selection file (keeping its comments), then mark the facts applied
    and write the note for the guide chat (letter material is made there, with the person)."""
    from .cvbuild import CvBuildError, load_selection
    from .cvdata import load_cv_data
    from .safeio import atomic_write_text
    plan = resetup_plan(config)
    wanted = {fold(item) for item in items}
    entry = next((value for value in plan["families"] if value["family"] == family), None)
    if entry is None:
        raise ValueError(f"Nothing to apply for family {family}.")
    path = Path(config.cv_selection_dir) / f"{family}.yaml"
    original = path.read_text(encoding="utf-8")
    data = yaml.safe_load(original) or {}
    applied = []
    for change in entry["changes"]:
        if fold(change["item"]) not in wanted:
            continue
        if change["line"] == "Grundkenntnisse":
            data.setdefault("basic_knowledge", []).append(change["item"])
        else:
            for line in data.get("competencies") or []:
                if str(line.get("name")) == change["line"]:
                    line["details"] = f"{line.get('details', '')}, {change['item']}".strip(", ")
                    break
            else:
                data.setdefault("competencies", []).append({"name": "Weitere", "details": change["item"]})
        applied.append(change)
    if not applied:
        return {"applied": 0}
    header = "".join(line for line in original.splitlines(keepends=True) if line.startswith("#"))
    atomic_write_text(path, header + yaml.safe_dump(data, allow_unicode=True, sort_keys=False))
    try:
        load_selection(path, load_cv_data(config.cv_data_path))
    except (CvBuildError, ValueError, OSError) as error:
        atomic_write_text(path, original)
        raise ValueError(f"The family CV would not be valid, nothing was changed: {error}") from error
    _write_note(config, plan["new"], family, applied)
    return {"applied": len(applied), "family": family}


def resetup_all(config) -> dict[str, Any]:
    """Every new fact goes onto every family CV's skills (or Grundkenntnisse) line at once (2026-12-08: the person
    says a skill once and never adds it to a CV by hand). A family whose CV would not be valid is left as it was."""
    done, failed = [], []
    for entry in resetup_plan(config)["families"]:
        try:
            result = resetup_apply(config, entry["family"], [change["item"] for change in entry["changes"]])
        except (ValueError, OSError) as error:
            failed.append(f"{entry['family']}: {error}")
            continue
        if result.get("applied"):
            done.append({"family": entry["family"], "items": [change["item"] for change in entry["changes"]]})
    return {"done": done, "failed": failed}

def _write_note(config, new: list[Mapping[str, Any]], family: str, applied: list[Mapping[str, Any]]) -> None:
    """The hand-over for the guide chat: which new facts may become letter material (stage 5b, with the person)."""
    from .safeio import atomic_write_text
    target = Path(config.applicant_profile_path).parent.parent / "workspace" / RESETUP_NOTE
    target.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# ATS Match re-setup: new facts for the letter material", "",
             "Written by the app. Tell the guide chat: \"ATS re-setup\". It reads this file and, with you, turns",
             "each confirmed fact below into a story or proof paragraph (guide stage 5b), only from what the fact",
             "says. Nothing here is printed before you confirm it there.", "", "## Facts (confirmed, on your word)", ""]
    lines += [f"- {item['id']} ({item['tier']}, {item.get('station') or 'no station'}): {item['statement']}"
              for item in new]
    lines += ["", f"## Family CVs updated in the app", "", f"- {family}: " +
              ", ".join(f"{change['item']} ({change['line']})" for change in applied), ""]
    previous = target.read_text(encoding="utf-8") if target.is_file() else ""
    marker = f"- {family}: "
    if previous and marker not in previous:
        lines = [previous.rstrip("\n"), f"- {family}: " + ", ".join(f"{change['item']} ({change['line']})"
                                                                    for change in applied), ""]
    atomic_write_text(target, "\n".join(lines))
