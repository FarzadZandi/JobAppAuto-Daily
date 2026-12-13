"""CV build messages a person can act on (Setup for anyone, 2026-12-11).

The evidence checker (jobfilter/evidence.py) says what it found in its own words ("'Google Analytics' is basic
knowledge only (T2)", "tool 'MS Office' is not in the facts", "number 'zwei' is not in the facts"). A person setting
up their applications needs three things instead: what is wrong, where in which CV, and the one thing to do. This
module writes that from the checker's finding and the CV content; the checker itself is not changed.
"""
from __future__ import annotations

import re
from typing import Any, Iterable, Mapping

from .germantext import clean, fold

_HEADINGS = {"profile": "Profil", "experience": "Berufserfahrung", "education": "Ausbildung",
             "competencies": "Fachkompetenzen", "projects": "Projekte", "publications": "Publikationen",
             "languages": "Sprachen", "career_breaks": "Studien- und Berufsunterbrechung", "interests": "Interessen",
             "basic_knowledge": "Grundkenntnisse"}
SETUP = "your setup chat"


def _short(text: str, size: int = 70) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= size else text[: size - 3].rstrip() + "..."


def _lines(content: Mapping[str, Any]) -> list[tuple[str, str]]:
    """(where, line) for every line of the CV body, in order."""
    found: list[tuple[str, str]] = []
    if content.get("profile"):
        found.append(("Profil", str(content["profile"])))
    for item in content.get("experience") or []:
        station = f"Berufserfahrung, {item.get('role') or ''} at {item.get('employer') or ''}".strip(", ")
        found.append((station, f"{item.get('role') or ''}, {item.get('employer') or ''}"))
        for bullet in item.get("bullets") or []:
            found.append((station, str(bullet)))
    for item in content.get("education") or []:
        found.append((f"Ausbildung, {item.get('institution') or ''}", f"{item.get('degree') or ''}, {item.get('institution') or ''}"))
    for item in content.get("competencies") or []:
        found.append(("Fachkompetenzen", f"{item.get('name') or ''}: {item.get('details') or ''}"))
    for item in content.get("projects") or []:
        text = f"{item.get('name') or ''}: {item.get('description') or ''}" if isinstance(item, Mapping) else str(item)
        found.append(("Projekte", text))
    for key in ("publications", "career_breaks", "interests"):
        for item in content.get(key) or []:
            found.append((_HEADINGS[key], str(item)))
    if content.get("languages"):
        found.append(("Sprachen", ", ".join(map(str, content["languages"]))))
    if content.get("basic_knowledge"):
        found.append(("Grundkenntnisse", "Grundkenntnisse: " + ", ".join(map(str, content["basic_knowledge"]))))
    return found


def locate(content: Mapping[str, Any] | None, text: str) -> str:
    """Where a finding's text stands in the CV: the section (and station) and the line, shortened."""
    if not content or not str(text or "").strip():
        return ""
    wanted = fold(clean(text))
    for where, line in _lines(content):
        if wanted and wanted in fold(clean(line)):
            return f"{where}, line \"{_short(line)}\""
    return ""


def _cv(family: str) -> str:
    return f"the CV {family}" if family else "the CV"


def explain(finding: Any, content: Mapping[str, Any] | None = None, *, family: str = "") -> str:
    """One finding of the CV check as: what is wrong, where, and the one thing to do."""
    rule, text, message = str(getattr(finding, "rule", "")), str(getattr(finding, "text", "")), str(getattr(finding, "message", ""))
    entry = str(getattr(finding, "entry", "") or "")
    where = locate(content, text)
    at = f" in {_cv(family)}" + (f", {where}" if where else "")
    name = _short(text, 50)
    if getattr(finding, "severity", "block") == "confirm":
        return (f"'{name}'{at} rests on a fact you have not confirmed yet{f' ({entry})' if entry else ''}. "
                f"One thing to do: confirm or correct {entry or 'that fact'} in {SETUP}'s list; until then the line is not printed.")
    if rule == "tier2":
        return (f"'{name}'{at} is named like a skill you used, but your facts have it as basic knowledge (Grundkenntnisse). "
                f"One thing to do: tell {SETUP} whether you used {name} in a job, an internship or a project; "
                f"if not, it moves to the Grundkenntnisse line.")
    if rule == "tool":
        from .suites import SUITES
        suite = next(((parts, spellings) for suite_name, spellings, parts in SUITES
                      if fold(suite_name) == fold(text) or fold(text) in {fold(item) for item in spellings}), None)
        if suite:
            return (f"'{name}'{at} is backed only when at least two of its parts ({', '.join(suite[0][:4])}) are in your "
                    f"facts and none of them is basic knowledge. One thing to do: tell {SETUP} which of these parts you used.")
        return (f"'{name}'{at} is in none of your facts. One thing to do: tell {SETUP} where you used {name} "
                f"(a job, an internship or a project), or take it out of {_cv(family)}.")
    if rule == "number":
        return (f"The number '{name}'{at} is in none of your facts. One thing to do: tell {SETUP} where '{name}' comes "
                f"from (your CV, a document or your estimate), or take it out of the line.")
    if rule == "number_context":
        owner = re.search(r"belongs to (.+?), not to", message)
        return (f"'{name}'{at} uses a number of another fact{f' ({owner.group(1)})' if owner else ''}. "
                f"One thing to do: write the number only with what it counts in that fact.")
    if rule in {"estimate"}:
        return (f"'{name}'{at} is your estimate. One thing to do: write it with \"rund\", \"etwa\" or \"circa\".")
    if rule == "cannot_confirm":
        return (f"'{name}'{at} is a number nobody can confirm, so it is never printed. One thing to do: take it out of the line.")
    if rule == "date":
        detail = message.split(":", 1)[1].strip() if ":" in message else ""
        return (f"The date '{name}'{at} does not fit the dates of that station in your facts{f' ({detail})' if detail else ''}. "
                f"One thing to do: tell {SETUP} the right dates of that station, or take the date out of the line.")
    if rule in {"name", "product"}:
        return (f"The name '{name}'{at} is in none of your facts. One thing to do: tell {SETUP} what '{name}' is "
                f"(a tool, a company or a project you worked on), or take it out of {_cv(family)}.")
    if rule == "title":
        return (f"The job title '{name}'{at} is not a title of your stations. One thing to do: use the title your CV "
                f"data has for that station, or tell {SETUP} the right title.")
    if rule == "degree":
        return (f"The degree '{name}'{at} is not in your facts. One thing to do: write the degree as your certificate "
                f"says, or tell {SETUP} about it.")
    if rule == "language":
        return (f"The language '{name}'{at} has no level in your profile or CV data. One thing to do: tell {SETUP} your "
                f"level of {name.split()[0]} (A1 to C2 or Muttersprache).")
    if rule == "ad_as_experience":
        return (f"'{name}'{at} comes from the job ad, not from your experience. One thing to do: nothing; the app leaves it "
                f"out of this job's CV.")
    return (f"{message}{at}. One thing to do: show this line to {SETUP}.")


def explain_all(findings: Iterable[Any], content: Mapping[str, Any] | None = None, *, family: str = "") -> list[str]:
    return list(dict.fromkeys(explain(finding, content, family=family) for finding in findings))
