"""Validation for the cover-letter proof-paragraph bank (anschreiben_bausteine*.yaml).

Mechanical rules stay here: structure, length and dash usage. Every fact rule (banned phrases, skills that may
only appear as Grundkenntnisse, the German level) is the evidence checker's (``jobfilter/evidence.py``, kind
"paragraph"). With the evidence ledger (``Job App Docs/nachweise.yaml``) it also checks employers, tools, numbers
and the other facts against it; a detail the person has not confirmed puts the family on the confirm list.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Mapping

import yaml

MISSING_MARKER = "[FEHLT"
FAMILIES = tuple(f"B{index:02d}" for index in range(1, 11))
# 40 words (Setup for Everyone, 2026-12-02): a person with a short history writes two short, true paragraphs
# instead of padding them to 60.
MIN_WORDS = 40
MAX_WORDS = 90
# The fact rules live in the evidence checker; these names stay importable from here.
from .evidence import BANNED_PHRASES, GERMAN_LEVEL_CLAIM  # noqa: E402,F401
# Grundkenntnisse only: never presented as applied experience in a letter.
from .applicant import FORBIDDEN_SKILLS  # filled from the answer bank's tier2_skills
CONFIRM_MARK = ": needs confirmation: "
EN_DASH_RANGE = re.compile(r"[\d%)]\s*–\s*\d")


@dataclass
class BankReport:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    word_counts: dict[str, tuple[int, ...]] = field(default_factory=dict)
    complete: list[str] = field(default_factory=list)
    confirm: list[str] = field(default_factory=list)


def word_count(text: str) -> int:
    return sum(1 for token in text.split() if re.search(r"\w", token))


def _dash_problems(text: str) -> list[str]:
    problems = []
    if "—" in text:
        problems.append("contains an em dash")
    for match in re.finditer("–", text):
        window = text[max(0, match.start() - 3):match.end() + 3]
        if not EN_DASH_RANGE.search(window):
            problems.append("en dash outside a number or date range")
            break
    if re.search(r"\s-\s", text):
        problems.append("spaced hyphen used as a dash")
    return problems


# Output quality review (2026-12-11): the rules the stored paragraphs got in that round (what the station's facts
# state, how strongly, ability claims, who a result belongs to). Until the check is proven on real data a paragraph
# that fails them stays usable: the doctor, the keyword window and the setup check show the warning with the sentence
# and the fact. The setting strict_paragraph_bank: true leaves such paragraphs out of letters and makes them errors.
NEW_RULES = frozenset({"activity", "overstated", "ability", "owner"})
WARN_MARK = "fact check warning: "
_STRICT = {"bank": False}


def configure(*, strict: bool) -> None:
    """The setting strict_paragraph_bank (default false), set when the configuration is loaded."""
    _STRICT["bank"] = bool(strict)


def strict() -> bool:
    return _STRICT["bank"]


def check_paragraph(family: str, index: int, text: str, *, forbidden_skills: tuple[str, ...] | None = None, german_level: str = "") -> list[str]:
    """Return rule violations for one paragraph (empty list when it passes).

    Details the ledger has but the person has not confirmed come back as "<label>: needs confirmation: ...".
    """
    from . import evidence
    label = f"{family} paragraph {index}"
    problems: list[str] = []
    words = word_count(text)
    if not MIN_WORDS <= words <= MAX_WORDS:
        problems.append(f"{label}: {words} words, expected {MIN_WORDS} to {MAX_WORDS}")
    patterns = tuple(FORBIDDEN_SKILLS) if forbidden_skills is None else tuple(forbidden_skills)
    checked = evidence.facts(tier2_patterns=patterns, german_level=german_level)
    findings = evidence.check(text, checked, kind="paragraph")
    warned = [] if strict() else [finding for finding in findings if finding.rule in NEW_RULES
                                   and finding.severity == "block"]
    problems.extend(f"{label}: {problem}" for problem in shown_problems(text, [item for item in findings
                                                                              if item not in warned]))
    problems.extend(f"{label}: {WARN_MARK}{problem}" for problem in shown_problems(text, warned))
    problems.extend(f"{label}: {problem}" for problem in _dash_problems(text))
    return problems


def _sentence_of(text: str, words: str) -> str:
    """The sentence of ``text`` that holds ``words`` (the doctor shows it with the fact)."""
    for sentence in re.split(r"(?<=[.!?])\s+", " ".join(text.split())):
        if words and words in sentence:
            return sentence
    return ""


# The one thing to do for each kind of refusal (strict paragraph bank, 2026-12-13): the setup check names the sentence,
# the fact and this, and the person's Claude chat rewords the sentence until it passes.
TO_DO = {
    "activity": "remove what no fact of that station states, or put the sentence under the station whose fact states it",
    "overstated": "use the verb the fact uses (for example 'arbeitete mit' for 'Mitarbeit'), never a stronger one",
    "ability": "write what the person did, as the fact says, without a claim of ability",
    "owner": "name whose result it is, as the fact says",
    "role": "write 'Bei <employer> habe ich im Bereich <field> ...' or name the role the CV gives",
    "empty": "say what the person did there, as one fact states it",
    "number": "use the number exactly as the fact gives it, or leave it out",
    "date": "use the dates the CV or the fact gives",
    "title": "use the job title the CV gives",
    "employer": "use the employer's name as the CV gives it",
    "tool": "name only tools the facts give for that work",
    "tier2": "name a basic-knowledge tool only as basic knowledge, never as used in a job",
}


def to_do(rule: str) -> str:
    return TO_DO.get(rule, "reword the sentence so that it says only what a confirmed fact says")


def short_families(bank: Mapping[str, tuple[str, str]], families: Iterable[str] | None = None) -> list[str]:
    """Families with fewer than two usable paragraphs (strict paragraph bank, 2026-12-13): their letters stop with a
    clear message instead of being written without examples."""
    names = list(families) if families is not None else list(bank)
    return [family for family in names if sum(1 for text in bank.get(family, ("", "")) if str(text or "").strip()
                                              and MISSING_MARKER not in str(text)) < 2]


def shown_problems(text: str, findings) -> list[str]:
    """Findings as problem lines with the sentence they are about (Output quality, 2026-12-10: the doctor shows
    the sentence and the fact); confirm items keep their mark. In strict mode each refusal ends with the one thing to
    do (2026-12-13)."""
    lines = []
    for finding in findings:
        sentence = _sentence_of(text, finding.text) if finding.rule not in {"banned", "forbidden"} else ""
        message = f'{finding.message} (sentence: "{sentence}")' if sentence else finding.message
        if finding.severity == "block" and strict():
            message += f"; to do: {to_do(finding.rule)}"
        lines.append(message if finding.severity == "block" else f"needs confirmation: {message}")
    return list(dict.fromkeys(lines))


def letter_problems(text: str) -> list[str]:
    """Why a stored paragraph cannot go into a letter now: the fact check with the person's ledger (the station verb
    rule and "a result keeps its owner" included). Empty without a ledger: then the setup checks stay the gate."""
    from . import evidence
    if not evidence.ready():
        return []
    return shown_problems(text, evidence.check(text, evidence.facts(), kind="paragraph"))


def check_paragraph_bank(path: str | Path, *, families: tuple[str, ...] | None = None, tier2_skills: tuple[str, ...] = (), german_level: str = "") -> BankReport:
    report = BankReport()
    bank_path = Path(path)
    if not bank_path.exists():
        report.errors.append(f"File does not exist: {bank_path}")
        return report
    try:
        raw = yaml.safe_load(bank_path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        report.errors.append(f"Invalid YAML: {exc}")
        return report
    if not isinstance(raw, Mapping):
        report.errors.append("The bank must be a mapping of CV family codes (B01, B02, ...)")
        return report
    expected = families or FAMILIES
    unknown = sorted(set(map(str, raw)) - set(expected))
    if unknown:
        report.errors.append("Unknown keys: " + ", ".join(unknown))
    seen: dict[str, str] = {}
    forbidden = tuple(rf"\b{re.escape(skill.casefold())}\b" for skill in tier2_skills) if tier2_skills else tuple(FORBIDDEN_SKILLS)
    for family in expected:
        paragraphs = raw.get(family)
        if not isinstance(paragraphs, list) or len(paragraphs) != 2:
            report.errors.append(f"{family}: needs exactly two paragraphs")
            continue
        texts = [" ".join(str(value or "").split()) for value in paragraphs]
        if any(MISSING_MARKER in text for text in texts):
            report.missing.append(family)
            continue
        if texts[0] == texts[1]:
            report.errors.append(f"{family}: both paragraphs are identical")
        family_errors: list[str] = []
        family_confirm: list[str] = []
        for index, text in enumerate(texts, 1):
            for problem in check_paragraph(family, index, text, forbidden_skills=forbidden, german_level=german_level):
                (report.warnings if WARN_MARK in problem else family_confirm if CONFIRM_MARK in problem
                 else family_errors).append(problem)
            if text in seen:
                report.warnings.append(f"{family} paragraph {index} repeats {seen[text]}")
            else:
                seen[text] = f"{family} paragraph {index}"
        report.word_counts[family] = tuple(word_count(text) for text in texts)
        report.errors.extend(family_errors)
        report.confirm.extend(family_confirm)
        if not family_errors and not family_confirm:
            report.complete.append(family)
    return report


def format_bank_report(report: BankReport, path: str | Path) -> str:
    lines = [f"Paragraph bank: {path}"]
    for family in sorted(set(report.missing) | set(report.word_counts)):
        if family in report.missing:
            lines.append(f"  {family}  FEHLT (not usable until filled)")
        elif family in report.word_counts:
            counts = " / ".join(str(count) for count in report.word_counts[family])
            confirm = any(problem.startswith(f"{family} ") for problem in report.confirm)
            errors = any(problem.startswith(f"{family} ") for problem in report.errors)
            state = "OK" if family in report.complete else ("CONFIRM" if confirm and not errors else "ERROR")
            lines.append(f"  {family}  {state}  words {counts}")
    for error in report.errors:
        lines.append(f"ERROR: {error}")
    for item in report.confirm:
        lines.append(f"CONFIRM: {item.replace(CONFIRM_MARK, ': ')}")
    for warning in report.warnings:
        lines.append(f"WARNING: {warning}")
    lines.append(
        f"Summary: {len(report.complete)} usable, {len(report.missing)} FEHLT, "
        f"{len(report.errors)} error(s), {len(report.confirm)} to confirm, {len(report.warnings)} warning(s)"
    )
    return "\n".join(lines)
