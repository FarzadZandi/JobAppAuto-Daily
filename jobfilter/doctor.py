from __future__ import annotations

from pathlib import Path
import os
import shutil
import platform
import sys
from datetime import datetime, timezone

import yaml

from .pdfopt import optimised_path


EXPLICIT_CONFIG_KEYS = (
    "answer_bank_path", "applicant_file_stem", "applicant_profile_path", "application_archive_dir",
    "autofill_extension_dir", "claude_model", "letter_model", "letter_prefetch", "letter_writer", "openai_model",
    "home_city", "home_coordinates", "company_ats_location_terms",
)


def directory_size(path: Path) -> int:
    return sum(item.stat().st_size for item in path.rglob("*") if item.is_file()) if path.is_dir() else 0


def replication_checks(config, config_path: str | Path) -> list[tuple[str, bool, str]]:
    path = Path(config_path)
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        raw = {}
    missing_keys = [key for key in EXPLICIT_CONFIG_KEYS if key not in raw]
    checks: list[tuple[str, bool, str]] = [
        ("config keys", not missing_keys, "complete" if not missing_keys else "missing: " + ", ".join(missing_keys)),
        ("Claude model", "haiku" in str(config.claude_model).casefold(), str(config.claude_model)),
    ]

    attachment_dir = config.job_documents_dir / "Attachements"
    oversized: list[str] = []
    for name in config.application_attachment_allowlist:
        source = attachment_dir / name
        optimized = optimised_path(source)
        candidate = optimized if optimized.is_file() and source.is_file() and optimized.stat().st_mtime >= source.stat().st_mtime else source
        if candidate.is_file() and candidate.stat().st_size > 5 * 1024 * 1024:
            oversized.append(f"{name} ({candidate.stat().st_size / 1024 / 1024:.1f} MB)")
    if getattr(config, "attachment_index", False):
        # The files the export built from the attachment index (one per category, pair and all combined).
        for built in sorted((config.autofill_extension_dir / "data" / "files" / "_index").rglob("*.pdf")):
            if built.stat().st_size > 5 * 1024 * 1024:
                oversized.append(f"{built.name} ({built.stat().st_size / 1024 / 1024:.1f} MB)")
    checks.append(("attachment upload size", not oversized, "within 5 MB" if not oversized else ", ".join(oversized)))

    extension_data = config.autofill_extension_dir / "data"
    extension_bytes = directory_size(extension_data)
    checks.append((
        "extension data size", extension_bytes <= 15 * 1024 * 1024,
        f"{extension_bytes / 1024 / 1024:.1f} MB (limit 15 MB)",
    ))

    referenced = {
        "applicant profile": config.applicant_profile_path,
        "answer bank": config.answer_bank_path,
        "paragraph bank": config.job_documents_dir / "anschreiben_bausteine.yaml",
    }
    if config.github_projects_enabled:
        referenced["GitHub catalog"] = config.github_catalog_path
    if getattr(config, "extended_form_filling", False):
        referenced["CV data for forms"] = config.cv_data_path
    for name in (*config.application_attachment_allowlist, *config.application_residence_attachment_names):
        referenced[f"attachment {name}"] = attachment_dir / name
    if config.applicant_status in {"enrolled", "graduating", "exams_done"}:
        for name in config.enrolment_attachment_names:
            referenced[f"enrolment attachment {name}"] = attachment_dir / name
    missing_files = [f"{name}: {file}" for name, file in referenced.items() if not Path(file).is_file()]
    checks.append((
        "configured Job App Docs files", not missing_files,
        "present" if not missing_files else "; ".join(missing_files),
    ))
    return checks


def doctor_checks(config, config_path: str | Path, *, fresh: bool = False) -> list[tuple[str, bool, str]]:
    """All CLI/app setup checks with the concrete fix included in every missing detail."""
    checks = replication_checks(config, config_path)
    docs = config.job_documents_dir
    checks.append(("documents folder", docs.is_dir(), str(docs) if docs.is_dir() else f"create or configure {docs}"))
    cvs = list(docs.glob("*Lebenslauf*.docx")) if docs.is_dir() else []
    checks.append(("CV families", bool(cvs), f"{len(cvs)} DOCX file(s)" if cvs else f"add Lebenslauf DOCX files to {docs}"))
    templates = list(docs.glob("*Anschreiben*.docx")) if docs.is_dir() else []
    checks.append(("cover-letter template", bool(templates), f"{len(templates)} DOCX file(s)" if templates else f"add an Anschreiben DOCX to {docs}"))
    try:
        profile = yaml.safe_load(config.applicant_profile_path.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        profile = {}
    required = ("first_name", "last_name", "email", "german_level", "english_level")
    missing = [key for key in required if not str(profile.get(key) or "").strip()]
    # Setup for anyone (2026-12-11): a start date the person does not know yet is an open point, not a problem: forms
    # leave the field to the person (an empty salutation is their answer "nur mit Namen" or also open; the setup's
    # own check tells the two apart).
    detail = "complete" if not missing else "fill: " + ", ".join(missing)
    if not missing and not str(profile.get("start_date") or "").strip():
        detail += " (open point: start_date; forms leave it to you)"
    checks.append(("profile", not missing, detail))
    checks.append(_job_sources_check(config))
    # The computer (system, browser and extension, PDF engine with a real test export, fonts, job search, port, keys):
    # the same checks as "Check my computer"; one source of truth in machine.py.
    from .machine import doctor_lines
    checks += doctor_lines(config, fresh=fresh)
    from .claude_writer import claude_status
    claude = claude_status()
    # Track B (writer B, Claude in Chrome, the cheap check) needs the sign-in as much as the classic letters do; a run
    # stops at once without it (HQ 2026-12-13).
    needed = config.letter_writer == "claude" or str(getattr(config, "writer", "")) == "agent" \
        or str(getattr(config, "form_filler", "")) == "claude"
    claude_ok = not needed or bool(claude.get("plan"))
    checks.append(("Claude plan", claude_ok, "not required" if not needed else (
        "signed in with your Claude plan" if claude_ok else
        "Claude is signed out. Sign in, then run again: " + str(claude.get("login") or "claude auth login"))))
    checks.append(_letter_model_check(config))
    checks.append(_writer_and_forms_check(config))
    try:
        from .mysearch import check_lines
        checks += [("my search", True, line) for line in check_lines(config)]   # what the app will do (HQ 2026-12-13)
    except Exception as error:  # noqa: BLE001 - Check setup never fails on this
        checks.append(("my search", False, f"the search settings could not be read: {error}"))
    data = config.autofill_extension_dir / "data" / "data.json"
    checks.append(("extension export", data.is_file(), str(data) if data.is_file() else "click Prepare or Update PDFs and form data"))
    if getattr(config, "extended_form_filling", False):
        cv = _cv_data_status(config, profile)
        checks.append(("CV data for forms", cv["valid"], (
            f"{cv['work']} stations, {cv['education']} degrees, {cv['skills']} skills, {cv['languages']} languages"
            if cv["valid"] else f"{cv['error']} (guide stage 6)")))
    checks.append(_ledger_check(_ledger_status(config, profile)))
    checks.append(_paragraph_bank_check(config))
    if getattr(config, "attachment_index", False):
        checks.append(_attachment_index_check(_attachment_index_status(config)))
    checks.append(_experience_bank_check(_experience_bank_status(config), bool(getattr(config, "experience_bank", False))))
    if getattr(config, "cv_from_data", False):
        checks.append(_cv_from_data_check(_cv_from_data_status(config, profile)))
    checks.append(_queue_order_check(config))
    return checks


def _job_sources_check(config) -> tuple[str, bool, str]:
    """Setup for anyone (HQ review, 2026-12-11): the job sources Prepare reads. Without any, Check setup says what is
    missing and the one thing to do, in the words Prepare uses ("No job source: ...")."""
    from .__main__ import job_sources, no_source_message
    try:
        urls, report = job_sources(config)
    except Exception as error:  # noqa: BLE001 - the doctor reports, it never stops on one check
        return ("job sources", False, f"could not be read: {str(error)[:200]}")
    if not urls:
        return ("job sources", False, no_source_message(config, report))
    found = []
    if report.get("searches"):
        found.append(f"{report['searches']} Arbeitsagentur search(es) from {Path(config.urls_path).name}")
    companies = len(urls) - int(report.get("searches") or 0) - (1 if report.get("indeed") else 0)
    if report.get("companies") and companies > 0:
        found.append(f"{companies} company board(s) from {Path(config.companies_path).name}")
    if report.get("indeed"):
        found.append("the Indeed import")
    return ("job sources", True, ", ".join(found) or f"{len(urls)} source(s)")


def _paragraph_bank_check(config) -> tuple[str, bool, str]:
    """Output quality, 2026-12-10: every stored paragraph of anschreiben_bausteine.yaml goes through the fact check
    (the station verb rule and "a result keeps its owner" included); the line names a failing one with its sentence
    and the fact. By default it stays usable and the line is a warning (Output quality review, 2026-12-11); with
    strict_paragraph_bank: true it is not used in letters and the line fails."""
    from . import evidence
    from .applications import MISSING_EVIDENCE, bank_refusals, load_paragraph_bank
    from .paragraph_bank import strict
    path = config.job_documents_dir / "anschreiben_bausteine.yaml"
    if not path.is_file():
        return ("paragraph bank check", True, "no paragraph bank yet")
    try:
        bank = load_paragraph_bank(path)
    except (OSError, ValueError) as error:
        return ("paragraph bank check", False, str(error)[:300])
    total = sum(1 for pair in bank.values() for text in pair if text and MISSING_EVIDENCE not in text)
    if not evidence.ready():
        return ("paragraph bank check", True, f"{total} paragraphs; checked against your facts once nachweise.yaml is set up")
    refused = bank_refusals(path)
    mode = ("strict mode (strict_paragraph_bank: true): a paragraph that fails is never used in a letter"
            if strict() else "lenient mode (strict_paragraph_bank: false or not set): a paragraph that fails stays "
            "usable with a warning")
    if not refused:
        return ("paragraph bank check", True, f"{mode}; all {total} paragraphs pass the fact check")
    if strict():
        from .applications import usable_paragraph_bank
        from .paragraph_bank import short_families
        short = short_families(usable_paragraph_bank(path))
        if short:
            return ("paragraph bank check", False,
                    f"{mode}; {', '.join(short)} {'has' if len(short) == 1 else 'have'} fewer than two paragraphs that "
                    "pass the fact check: letters of these CV versions stop until you fix them in "
                    f"anschreiben_bausteine.yaml: " + "; ".join(f"{key}: {problems[0]}" for key, problems
                                                                  in list(refused.items())[:3]))
    shown = "; ".join(f"{key}: {problems[0]}" for key, problems in list(refused.items())[:3])
    more = f" (and {len(refused) - 3} more)" if len(refused) > 3 else ""
    if not strict():
        return ("paragraph bank check", True,
                f"{mode}; warning: the fact check questions {len(refused)} of {total} paragraphs; they stay usable in letters "
                f"(strict_paragraph_bank: true leaves them out). Check each sentence against its fact in "
                f"anschreiben_bausteine.yaml: {shown}{more}")
    return ("paragraph bank check", False,
            f"{mode}; {len(refused)} of {total} paragraphs are not used in letters until you fix them in "
            f"anschreiben_bausteine.yaml: {shown}{more}")


def _writer_and_forms_check(config) -> tuple[str, bool, str]:
    """Track B: the models of writer B and of the forms, and whether this Claude Code can drive Claude in Chrome
    (token-free: its help text)."""
    writer = str(getattr(config, "writer", "classic") or "classic")
    line = (f"letters: writer {writer}, letter_model {getattr(config, 'letter_model', '') or 'sonnet'}, writer_model "
            f"{getattr(config, 'writer_model', 'sonnet')}, writer_effort {getattr(config, 'writer_effort', 'medium')}")
    filler = str(getattr(config, "form_filler", "extension") or "extension")
    if filler != "claude":
        return ("writer and forms", True, line + "; forms: the extension")
    line += f"; forms: Claude in Chrome, form_model {getattr(config, 'form_model', 'haiku')}"
    from .claude_writer import find_claude
    executable = find_claude()
    if not executable:
        return ("writer and forms", False, line + "; Claude Code is not installed")
    from .formfill import chrome_ready
    problem = chrome_ready(executable)
    return ("writer and forms", not problem, line + ("; " + problem if problem else "; --chrome available"))


def _letter_model_check(config) -> tuple[str, bool, str]:
    """The model and effort of the CV and letter requests (Output quality, 2026-12-10): a set letter_effort needs a
    model with an effort setting (Claude Haiku 4.5 has none); the line names the model and the flags it sends."""
    from .claude_writer import effort_problem, model_name, request_flags, resolve_model
    if getattr(config, "letter_writer", "claude") != "claude":
        return ("letter model and effort", True, "not used (the letter writer is not Claude)")
    model = getattr(config, "letter_model", "") or getattr(config, "claude_model", "haiku")
    effort = str(getattr(config, "letter_effort", "") or "")
    problem = effort_problem(model, effort)
    if problem:
        return ("letter model and effort", False, problem)
    return ("letter model and effort", True,
            f"{model_name(model)} ({resolve_model(model)}), {' '.join(request_flags(model, effort))}")


def _queue_order_check(config) -> tuple[str, bool, str]:
    """Winnability 3: the order of the queue and the experience level the chance uses, with its source; a warning
    (never a failure) when the CV data has no language levels, because the chance then cannot judge languages."""
    order = str(getattr(config, "queue_order", "lists") or "lists")
    detail = ("chance of being invited (Long shots stay, at the end)" if order == "chance"
              else "the Excel lists (set queue_order: chance in config.yaml for the chance of being invited)")
    try:
        from .chance import SENIORITY, _rank, _years_text, context
        found = context(config)
    except Exception as error:  # noqa: BLE001 - doctor reports, it never stops
        return ("queue order", True, f"{detail}; the level could not be read: {str(error)[:200]}")
    person = found["person"]
    years = (f"about {_years_text(person.level_years)} working years, " if person.level_years is not None else "")
    detail += f"; level {SENIORITY[person.level]} ({years}from {person.level_source})"
    levels = [entry for entry in (found["cv_data"].get("languages") or [])
              if isinstance(entry, dict) and _rank(entry.get("level"))]
    if not levels:
        detail += ("; warning: the CV data has no language levels, so the chance cannot judge languages (add them to "
                   "Job App Docs/lebenslauf_daten.yaml, guide stage 6)")
    return ("queue order", True, detail)


def _attachment_index_status(config) -> dict:
    """The attachment index (guide stage 1): problems that stop its use, open points, counts."""
    from .attachments import AttachmentError, index_status, load_index
    path = Path(getattr(config, "attachment_index_path", config.job_documents_dir / "anlagen.yaml"))
    state: dict = {"path": str(path), "exists": path.is_file(), "used": bool(getattr(config, "attachment_index", False))}
    if not path.is_file():
        return {**state, "ok": False, "problems": ["no attachment index yet (guide stage 1: python3 tools/attachments.py classify)"],
                "unclear": [], "unconfirmed": [], "documents": 0, "restricted": 0, "restricted_allowed": 0}
    try:
        index = load_index(path)
        from . import attachtypes
        if attachtypes.typed(index):
            lines = attachtypes.setup_lines(attachtypes.scan(config.job_documents_dir, index))
            state.update({"types": lines, "missing": [f"{line} (required)" for line in attachtypes.missing(index)]})
        return {**state, **index_status(index, config.job_documents_dir).as_dict()}
    except AttachmentError as error:
        return {**state, "ok": False, "problems": [str(error)], "unclear": [], "unconfirmed": [], "documents": 0,
                "restricted": 0, "restricted_allowed": 0}


def _attachment_index_check(state: dict) -> tuple[str, bool, str]:
    """Problems stop the index (the allowlist applies); unclear and unconfirmed documents are only not sent."""
    if state.get("types"):
        # Typed attachments (2026-12-13): one line per type; a missing or placeholder Unterlagen_gesamt.pdf fails.
        lines = state["types"]
        bad = state["problems"] + state.get("missing", [])
        return ("your attachments", not bad, "; ".join([*bad[:3], *lines]) if bad else "; ".join(lines))
    if state["problems"]:
        return ("attachment index", False, "; ".join(state["problems"][:3]) + " (run python3 tools/attachments.py check)")
    waiting = len(state["unclear"]) + len(state["unconfirmed"])
    detail = f"{state['documents']} document(s), {state['restricted_allowed']} of {state['restricted']} ID document(s) allowed"
    return ("attachment index", True, detail + (f"; {waiting} not sent until decided and confirmed in setup" if waiting else ""))


def _family_cv_check(config, code: str) -> str:
    """Build the family's CV once, as Prepare does for each job: a CV the fact check refuses would be refused for
    every job, and Prepare would end with nothing (seen in a real setup, 2026-12-02)."""
    import tempfile
    from .cvbuild import job_cv_builder
    try:
        with tempfile.TemporaryDirectory() as folder:
            built = job_cv_builder(config)(code, Path(folder) / f"{code}.docx", None)
    except Exception as error:  # the doctor reports, it never stops on one family
        return f"could not be built: {str(error)[:160]}"
    if built.get("ok"):
        return "ok"
    messages = [str(item) for item in built.get("messages") or [] if str(item).strip()]
    if messages:  # Setup for anyone (2026-12-11): the first message whole, with where and the one thing to do
        more = f" (and {len(messages) - 1} more in this CV)" if len(messages) > 1 else ""
        return f"the fact check refuses this CV: {messages[0]}{more}"
    return f"the fact check refuses this CV: {str(built.get('reason') or '')[:240]}"


def _cv_from_data_check(state: dict) -> tuple[str, bool, str]:
    """A family without a selection file keeps its family CV file (no failure); a broken selection file, broken
    CV data next to selection files, or a missing python-docx is one: those jobs would not get their CV from data."""
    selections = state["selections"]
    built = [code for code, value in selections.items() if value == "ok"]
    family_files = [code for code, value in selections.items() if value == "missing"]
    broken = [code for code, value in selections.items() if value not in {"ok", "missing"}]
    used = bool(built or broken or state.get("present"))
    problems = [] if not used else [*([] if state["docx"] else ["install python-docx (pip install python-docx)"]),
                                    *([state["error"]] if state["error"] else []),
                                    *(f"{code}: {selections[code]}" for code in broken)]
    if not used:
        return ("CV from data", True, "no selection files yet: every job gets its family CV file as it is "
                                      "(guide stage 6 writes them with tools/cv_selection.py)")
    parts = [f"from data and adapted to each ad: {', '.join(built)}" if built else "",
             f"family CV file as it is: {', '.join(family_files)} (no selection file)" if family_files else ""]
    detail = "; ".join(filter(None, [*problems, *parts]))
    return ("CV from data", not problems, detail + (" (tools/cv_selection.py writes the selection files)" if problems else ""))


def _cv_from_data_status(config, profile: dict) -> dict:
    """Selection files per family for cv_from_data: ok, missing or the first problem."""
    from .cvbuild import CvBuildError, load_selection
    from .cvdata import CvDataError, load_cv_data
    try:
        import docx  # noqa: F401
        has_docx = True
    except ImportError:
        has_docx = False
    state: dict = {"used": bool(getattr(config, "cv_from_data", False)), "docx": has_docx, "error": "", "selections": {}}
    try:
        from .scoring import family_codes, load_keywords
        families = list(family_codes(load_keywords(config.keywords_path)))
    except (OSError, ValueError, KeyError):
        families = []
    present = [code for code in families if (Path(config.cv_selection_dir) / f"{code}.yaml").is_file()]
    state["selections"] = {code: "missing" for code in families if code not in present}
    state["present"] = bool(present)
    if not present:
        return state  # every job keeps its family CV file; the CV data are checked under "CV data for forms"
    try:
        cv_data = load_cv_data(config.cv_data_path, tier2_skills=_bank_tier2(config), profile=profile if isinstance(profile, dict) else {})
    except CvDataError as error:
        state["error"] = f"lebenslauf_daten.yaml: {str(error)[:200]}"
        state["selections"] = {code: "not checked" if code in present else "missing" for code in families}
        return state
    for code in present:
        try:
            load_selection(Path(config.cv_selection_dir) / f"{code}.yaml", cv_data)
            state["selections"][code] = _family_cv_check(config, code) if state["used"] and has_docx else "ok"
        except CvBuildError as error:
            state["selections"][code] = str(error)[:200]
    state["selections"] = {code: state["selections"][code] for code in families}
    return state


def _ledger_check(ledger: dict) -> tuple[str, bool, str]:
    """A missing ledger is not a failure (the old checks run alone); a broken one is."""
    if not ledger["exists"]:
        return ("evidence ledger", True, "missing: letters, answers and the paragraph bank use the old checks only "
                                         f"(guide stage 11 writes {ledger['path']})")
    if not ledger["valid"]:
        return ("evidence ledger", False, f"{ledger['error']} (the old checks run alone until this is fixed)")
    return ("evidence ledger", True, (
        f"{ledger['entries']} entries ({ledger['t1']} T1, {ledger['t2']} T2, {ledger['u']} unclear), "
        f"{ledger['confirmed']} confirmed, {ledger['to_confirm']} to confirm"))


def _experience_bank_check(state: dict, used: bool = False) -> tuple[str, bool, str]:
    """A missing bank is no failure (letters use the paragraph bank); one the app cannot read is, when the setting
    experience_bank is on. Texts with findings only warn: the app never uses them, the others stay usable."""
    if not state["exists"]:
        return ("experience bank", True, f"missing: guide stage 5b writes {state['path']}")
    if not state["valid"]:
        return ("experience bank", not used, state["error"] + ("" if used else " (experience_bank is off)"))
    detail = (f"{state['experiences']} experiences, {state['stories']} stories ready, {state['traced']} of "
              f"{state['sentences']} sentences traced to confirmed entries")
    if state["errors"] or state["confirm"]:
        detail += f"; not used until fixed ({state['errors']} problems, {state['confirm']} to confirm): {state['error']}"
    return ("experience bank", True, detail)


def _experience_bank_status(config) -> dict:
    """State of Job App Docs/erfahrungen.yaml against the configured ledger and CV data (guide stage 5b)."""
    from . import evidence
    from .storybank import bank_status
    path = getattr(config, "experience_bank_path", config.job_documents_dir / "erfahrungen.yaml")
    facts = evidence.configured()
    tools = [*_bank_tier2(config), *(str(skill) for skill in (facts["cv"] or {}).get("skills") or [])]
    return bank_status(path, facts["ledger"], facts["cv"], tools=tools)


def _bank_tier2(config) -> tuple[str, ...]:
    try:
        bank = yaml.safe_load(config.answer_bank_path.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        bank = {}
    tier2 = bank.get("tier2_skills") if isinstance(bank, dict) else ()
    return tuple(str(item) for item in tier2 or () if str(item).strip())


def _cv_data_status(config, profile: dict) -> dict:
    """State of Job App Docs/lebenslauf_daten.yaml, checked against the profile and the answer bank's tier2_skills."""
    from .cvdata import cv_data_status
    return cv_data_status(config.cv_data_path, tier2_skills=_bank_tier2(config), profile=profile if isinstance(profile, dict) else {})


def _ledger_status(config, profile: dict) -> dict:
    """State of Job App Docs/nachweise.yaml, checked against lebenslauf_daten.yaml and the answer bank's tier2_skills."""
    from .cvdata import CvDataError, load_cv_data
    from .ledger import ledger_status
    path = getattr(config, "evidence_path", config.job_documents_dir / "nachweise.yaml")
    cv_data, cv_error = None, ""
    try:
        cv_data = load_cv_data(config.cv_data_path, tier2_skills=_bank_tier2(config),
                               profile=profile if isinstance(profile, dict) else {})
    except CvDataError as error:
        cv_error = str(error)[:300]
    return ledger_status(path, cv_data=cv_data, cv_error=cv_error, tier2_skills=_bank_tier2(config))


def _engine_name() -> str:
    from .officepdf import auto_engine
    engine = auto_engine()
    return "word" if engine.startswith("word") else engine


def status_report(config, config_path: str | Path, *, checks: list | None = None) -> dict:
    """Machine-readable setup state for the setup Claude (read through the folder connection)."""
    from .osutil import browser_path, claude_candidates
    checks = checks if checks is not None else doctor_checks(config, config_path)
    problems = [f"{name}: {detail}" for name, ok, detail in checks if not ok]
    browser = browser_path(config.browser)
    docs = config.job_documents_dir
    families: list[str] = []
    keywords_error = ""
    try:
        from .scoring import family_codes, load_keywords
        families = list(family_codes(load_keywords(config.keywords_path)))
    except (OSError, ValueError, KeyError) as error:
        keywords_error = str(error)[:200]
    cv_files = {code: bool(docs.is_dir() and list(docs.glob(f"*Lebenslauf*_{code[1:]}.docx"))) for code in families}
    bank: dict[str, str] = {}
    bank_path = docs / "anschreiben_bausteine.yaml"
    if families and bank_path.exists():
        from .paragraph_bank import check_paragraph_bank
        report = check_paragraph_bank(bank_path, families=tuple(families))
        for code in families:
            errors = any(problem.startswith(f"{code} ") for problem in report.errors)
            confirm = any(problem.startswith(f"{code} ") for problem in report.confirm)
            bank[code] = "ok" if code in report.complete else ("missing" if code in report.missing else (
                "confirm" if confirm and not errors else "problem"))
    try:
        profile = yaml.safe_load(config.applicant_profile_path.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        profile = {}
    attachments = docs / "Attachements"
    candidates = claude_candidates()
    return {
        "os": platform.system(), "os_version": platform.version(), "python_version": platform.python_version(),
        "python_found": True, "python_path": sys.executable,
        "venv_ok": sys.prefix != getattr(sys, "base_prefix", sys.prefix), "deps_ok": True,
        "browser": "edge" if browser and "edge" in browser.casefold() else ("chrome" if browser else "none"),
        "browser_path": browser or "",
        "pdf_engine": _engine_name() if any(name == "PDF engine" and ok for name, ok, _ in checks) else "none",
        "claude_cli": {"found": bool(candidates), "path": candidates[0] if candidates else ""},
        "claude_signed_in": next((ok for name, ok, _ in checks if name == "Claude plan"), False),
        "profile_missing_fields": [key for key in ("first_name", "last_name", "email", "german_level", "english_level", "start_date")
                                   if not str(profile.get(key) or "").strip()],
        "answers_ok": config.answer_bank_path.is_file(),
        "cv_data": {**_cv_data_status(config, profile), "used": bool(getattr(config, "extended_form_filling", False))},
        "ledger": {**(ledger := _ledger_status(config, profile)), "used": bool(ledger["valid"])},
        "experience_bank": {**_experience_bank_status(config), "used": bool(getattr(config, "experience_bank", False))},
        "attachment_index": _attachment_index_status(config),
        "cv_from_data": _cv_from_data_status(config, profile) if getattr(config, "cv_from_data", False) else {"used": False},
        "keywords": {"ok": bool(families), "families": len(families), "error": keywords_error},
        "cv_files": cv_files, "bank": bank,
        "letter_template_ok": bool(docs.is_dir() and list(docs.glob("*Anschreiben*.docx"))),
        "extension_folder_ok": config.autofill_extension_dir.is_dir(),
        "attachments_count": len([p for p in attachments.iterdir() if p.is_file()]) if attachments.is_dir() else 0,
        "archive_dir_ok": Path(config.jd_archive_dir).parent.is_dir(),
        "ready": not problems, "problems": problems,
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }
