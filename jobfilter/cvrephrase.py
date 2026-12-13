"""Optional rewording of a tailored CV with Claude Haiku (CV Tailoring chat, step 3; setting cv_rephrase).

One request per CV at most, only after the person pressed "Ich bewerbe mich" for that application, only through
the person's own Claude Code sign-in (``claude_writer.ask_claude``, Haiku, no tools, no settings). The request is
small: only the CV lines where an ad term fits the fact but is not written yet, each with those terms, and the
rules. No line with nothing to gain is sent; with nothing to gain no request is made.

Every line of the answer must pass two gates, or the original wording stays:
1. The evidence checker (``evidence.check(kind="cv")``) on the line, and later on the whole CV.
2. A no-new-content check against the original line: the same numbers and estimate words, the same tools, no verb
   that raises the role ("leitete", "verantwortete") unless the line had it, and every new noun is an ad term
   that this very line already serves (its compound parts or its skill group are in the line), no dash.
Accepted lines become changes of kind "rephrase" in cv_tailoring.json, each with the ad terms it now names; the
person can undo each in the app. Output tokens are logged (purpose "cv") and kept in the record.
"""
from __future__ import annotations

import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from .germantext import clean, fold, numbers, stem, tokens

MAX_LINES = 10
MAX_GROWTH = 1.4
SYSTEM = "Du formulierst einzelne Zeilen deutscher Lebensläufe um, ohne Fakten zu ändern, und antwortest nur mit JSON."
SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {"lines": {"type": "array", "maxItems": MAX_LINES, "items": {
        "type": "object", "additionalProperties": False,
        "properties": {"id": {"type": "string", "maxLength": 8}, "text": {"type": "string", "maxLength": 400}},
        "required": ["id", "text"],
    }}}, "required": ["lines"],
}
RULES = """Regeln:
- Keine neuen Fakten: keine neue Tätigkeit, kein neues Werkzeug, keine neue Zahl, kein Arbeitgeber, Titel, Abschluss oder Sprachniveau.
- Jede Zahl, jedes Werkzeug und jedes Schätzwort (rund, etwa, circa) der Zeile bleibt genau so erhalten.
- Keine stärkere Rolle: nicht "leitete", "verantwortete", "führte" oder "entwickelte", wenn die Zeile das nicht sagt.
- Verwende einen Begriff der Anzeige nur, wenn die Zeile genau diese Tätigkeit schon belegt.
- Formelles Deutsch im Stil der Zeile, höchstens ein Drittel länger, keine Gedankenstriche.
- Gib nur Zeilen zurück, die du geändert hast."""
# Verbs and nouns of leading or owning: never new in a reworded line (the checker cannot judge them, L21).
ROLE_WORDS = re.compile(
    r"\b(?:leit\w*|verantwort\w*|führ(?:t|te|ten|ung)\w*|fuehr(?:t|te|ten|ung)\w*|manag\w*|steuer(?:t|te|ten)\b|"
    r"koordinier\w*|entwickel\w*|konzipier\w*|initiier\w*|etablier\w*|gründ\w*|gruend\w*|verhandel\w*|"
    r"betreu\w*|beriet|berät|beraet)", re.IGNORECASE)
ESTIMATE = re.compile(r"\b(?:rund|etwa|circa|ca\.|zirka|ungefähr|ungefaehr|knapp|schätzungsweise|annähernd)\b", re.IGNORECASE)


# Words that connect without adding a fact ("Sicherte ... durch die Bereinigung").
NEUTRAL = frozenset({"sicher", "durch", "mittels", "mithilfe", "dabei", "sowie", "jeweils", "anhand", "nutz", "verwend",
                     "einsatz", "rahmen", "bereich", "basis", "grundlag", "zur", "zum", "fuer", "insbesonder"})


def _root(word: str) -> str:
    from .tailoring import root
    return root(stem(fold(word)))


def _content(token) -> bool:
    from .requirements import FUNCTION_WORDS
    return len(token.folded) >= 3 and token.folded not in FUNCTION_WORDS and not token.text.isdigit()


def _roots(text: str, analyser) -> set[str]:
    found = set()
    for token in tokens(clean(text)):
        if _content(token):
            found.add(_root(token.folded))
            found |= {_root(part) for part in analyser.parts(token.folded)}
    return found


def _plan_lines(record: Mapping[str, Any], selection: Mapping[str, Any]) -> list[tuple[str, str]]:
    lines: list[tuple[str, str]] = []
    if str(selection.get("profile") or "").strip():
        lines.append(("p1", str(selection["profile"])))
    number = 0
    for item in selection.get("stations") or []:
        for text in item.get("bullets") or []:
            number += 1
            lines.append((f"b{number}", str(text)))
    return lines


def candidates(record: Mapping[str, Any], selection: Mapping[str, Any], matrix, analyser) -> list[tuple[str, str, list[str]]]:
    """(id, line, ad terms) for the lines where an ad term fits the fact (45 to 89 %) but is not written yet."""
    from .tailoring import Unit, match
    # Titles never: the ad's job title in the profile would be a title the person never held.
    from .tailoring import ACTIONS
    # Activities alone ("Pflege") are no reason to reword: the same word names other work ("Pflege von Stammdaten").
    wanted = [requirement for requirement in matrix.requirements if requirement.priority in {"must", "task", "nice"}
              and requirement.kind in {"concept", "field"} and requirement.key not in ACTIONS]
    found = []
    for line_id, text in _plan_lines(record, selection):
        unit = analyser.unit(Unit(line_id, "bullet", text))
        terms = []
        for requirement in wanted:
            item = match(requirement, unit, analyser)
            # The fact is in the line in other words (compound, noun or verb), or the same skill at 60 % or more.
            if not item.literal and (item.direct or (item.transferable and item.confidence >= 60)):
                terms.append(requirement.term)
        if terms:
            found.append((line_id, text, terms[:4]))
    found.sort(key=lambda entry: -len(entry[2]))
    return found[:MAX_LINES]


def prompt(found: Sequence[tuple[str, str, list[str]]], matrix) -> str:
    terms = [requirement.term for requirement in matrix.requirements if requirement.priority in {"must", "title", "task"}][:20]
    lines = [f"[{line_id}] (passend: {', '.join(fit)}) {text}" for line_id, text, fit in found]
    return "\n\n".join([
        "Formuliere diese Zeilen eines Lebenslaufs so um, dass sie die passenden Begriffe der Stellenanzeige verwenden.",
        RULES,
        f"Begriffe der Anzeige: {', '.join(terms)}",
        "Zeilen:\n" + "\n".join(lines),
        'Antworte nur mit JSON: {"lines": [{"id": "b1", "text": "..."}]}',
    ])


def guard(original: str, new: str, matrix, analyser, facts) -> list[str]:
    """Why a reworded line may not replace the original; empty when it may."""
    from . import evidence
    from .tailoring import Unit, match, root
    problems: list[str] = []
    new = " ".join(str(new or "").split())
    if not new or new == original:
        return ["no change"]
    if len(new) > MAX_GROWTH * len(original) + 30:
        problems.append("more than a third longer")
    if "—" in new or re.search(r"\s–\s", new):
        problems.append("a dash")
    if sorted(round(item.value, 6) for item in numbers(original)) != sorted(round(item.value, 6) for item in numbers(new)):
        problems.append("the numbers changed")
    if bool(ESTIMATE.search(original)) and not ESTIMATE.search(new):
        problems.append("the estimate word is gone")
    if analyser.tools(original) != analyser.tools(new):
        problems.append("the tools changed")
    before_roles = {fold(word) for word in ROLE_WORDS.findall(original)}
    raised = [word for word in ROLE_WORDS.findall(new) if fold(word) not in before_roles
              and not any(root(fold(word)) == root(other) for other in before_roles)]
    if raised:
        problems.append(f"a stronger role: {raised[0]}")
    from . import claims
    if claims.strongest(new)[0] > claims.strongest(original)[0]:
        problems.append("a stronger verb than the original line")
    old_unit = analyser.unit(Unit("old", "bullet", original))
    served = [requirement for requirement in matrix.requirements if match(requirement, old_unit, analyser).confidence >= 45]
    allowed = _roots(original, analyser) | NEUTRAL
    for requirement in served:
        allowed |= _roots(requirement.term, analyser)
    added = []
    for token in tokens(clean(new)):
        if _content(token) and _root(token.folded) not in allowed:
            parts = analyser.parts(token.folded)
            if not parts or not {_root(part) for part in parts} <= allowed:
                added.append(token.text)
    if added:
        problems.append("words that are not in the line or in an ad term it serves: " + ", ".join(dict.fromkeys(added)))
    findings = evidence.check(new, facts, kind="cv")
    problems += [getattr(item, "message", str(item)) for item in findings]
    return problems


def _parse(text: str) -> list[dict[str, str]]:
    raw = str(text or "").strip()
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    try:
        data = json.loads(match.group(0) if match else raw)
    except ValueError:
        return []
    lines = data.get("lines") if isinstance(data, Mapping) else None
    return [item for item in lines or [] if isinstance(item, Mapping) and item.get("id") and item.get("text")]


def rephrase(
    record: Mapping[str, Any], cv_data: Mapping[str, Any], profile: Mapping[str, Any], *, ad: str, title: str,
    employer: str, ask: Callable[[str], tuple[str, Mapping[str, Any]]],
) -> dict[str, Any]:
    """One rewording request for one CV. ``ask(prompt)`` returns (answer text, usage record).

    Returns {"changes": [Change, ...], "rejected": [{id, text, problems}], "tokens": {...}, "request": bool}. The
    evidence checker must be configured (as for the tailoring).
    """
    from . import evidence, requirements, tailoring
    from .cvbuild import validate_selection
    base = record["base"]
    changes = tailoring.changes_of(record)
    selection = validate_selection(tailoring.apply(base, record["plan"], changes), cv_data)
    matrix = requirements.build(ad, title, employer, tools=[str(skill) for skill in cv_data.get("skills") or []])
    texts = [line for _, line in _plan_lines(record, selection)] + [item.term for item in matrix.requirements]
    analyser = tailoring.Analyser(texts, [str(skill) for skill in cv_data.get("skills") or []])
    found = candidates(record, selection, matrix, analyser)
    result: dict[str, Any] = {"changes": [], "rejected": [], "tokens": {"input": 0, "output": 0}, "request": False,
                              "lines_sent": len(found)}
    if not found:
        result["reason"] = "no CV line where an ad term fits and is not written yet"
        return result
    text, usage = ask(prompt(found, matrix))
    result["request"] = True
    result["tokens"] = {"input": int(usage.get("input_tokens") or 0), "output": int(usage.get("output_tokens") or 0)}
    facts = evidence.facts(ad=ad, title=title, employer=employer)
    originals = {line_id: line for line_id, line, _ in found}
    for number, item in enumerate(_parse(text)):
        line_id, new = str(item["id"]), " ".join(str(item["text"]).split())
        original = originals.get(line_id)
        if original is None:
            continue
        problems = guard(original, new, matrix, analyser, facts)
        if problems:
            if problems != ["no change"]:
                result["rejected"].append({"id": line_id, "text": new, "problems": problems})
            continue
        before_terms = {requirement.term for requirement in matrix.requirements
                        if tailoring.match(requirement, analyser.unit(tailoring.Unit("o", "bullet", original)), analyser).literal}
        after_terms = [requirement.term for requirement in matrix.requirements if requirement.term not in before_terms
                       and tailoring.match(requirement, analyser.unit(tailoring.Unit("n", "bullet", new)), analyser).literal]
        shown = ", ".join(f"'{term}'" for term in after_terms[:3]) or "the ad's wording"
        result["changes"].append(tailoring.Change(
            f"rephrase:{line_id}", "rephrase", f"reworded by Claude Haiku: names {shown}; checked like every CV line",
            after_terms, "", original, new))
    return result


def rephrase_package(
    folder: str | Path, config, *, runner: Callable[..., object] = subprocess.run,
    usage_path: str | Path | None = None,
) -> dict[str, Any]:
    """Reword the tailored CV of one package once, rebuild its DOCX, update the record. Never raises for a missing
    sign-in or a refused answer: the rule-based CV stays and the reason is returned."""
    from . import tailoring
    from .claude_writer import ClaudeUnavailable, ask_claude, check_plan
    from .cvbuild import package_context, rebuild_package_cv
    from .cvdata import CvDataError
    folder = Path(folder)
    if not (folder / tailoring.RECORD_NAME).is_file():
        return {"done": False, "reason": "no tailored CV in this package"}
    if not getattr(config, "cv_rephrase", False) or getattr(config, "letter_writer", "claude") != "claude":
        return {"done": False, "reason": "rewording is off (cv_rephrase) or the letter writer is not Claude"}
    try:
        context = package_context(folder, config)
    except (OSError, ValueError, CvDataError) as error:
        return {"done": False, "reason": f"the package or the CV data could not be read: {error}"}
    record = dict(context["record"])
    if record.get("rephrased"):
        return {"done": False, "reason": "already reworded once"}
    if str(context["manifest"].get("submission_status") or "") == "submitted":
        return {"done": False, "reason": "the application is submitted; its CV stays as sent"}

    def ask(text: str) -> tuple[str, Mapping[str, Any]]:
        # The CV is writing for the employer: the letter model writes it (Sonnet if set); forms stay on claude_model.
        model = getattr(config, "letter_model", "") or getattr(config, "claude_model", "haiku")
        answer, usage = ask_claude(text, model=model, runner=runner, usage_path=usage_path,
                                   purpose="cv", jobs=1, schema=SCHEMA, return_usage=True, system_prompt=SYSTEM,
                                   effort=getattr(config, "letter_effort", ""))
        return answer, usage

    try:
        check_plan(runner)
        result = rephrase(record, context["cv_data"], context["profile"], ad=context["ad"], title=context["title"],
                          employer=context["employer"], ask=ask)
    except ClaudeUnavailable as error:
        return {"done": False, "reason": f"Claude is not available, the rule-based CV stays: {error}"}
    record["rephrased"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    record["rephrase"] = {key: result[key] for key in ("rejected", "tokens", "request", "lines_sent")}
    kept = record["changes"]
    record["changes"] = kept + [change.as_dict() for change in result["changes"]]
    built = rebuild_package_cv(context, record)
    if not built["ok"]:
        # The whole CV did not pass with the reworded lines: keep the rule-based CV, note why.
        record["rephrase"]["rejected"] += [{"id": change.id, "text": change.after, "problems": [built["reason"]]}
                                           for change in result["changes"]]
        record["changes"] = kept
        result["changes"] = []
        built = rebuild_package_cv(context, record)
    return {"done": True, "changed": len(result["changes"]), "rejected": len(result["rejected"]),
            "tokens": result["tokens"], "request": result["request"], "cv_version": built.get("cv_version", "")}
