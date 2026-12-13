"""How the fact check treats a letter or a CV line Claude wrote (fix round, HQ 2026-12-12; setting letter_check).

review (default): a Claude letter is never refused as a whole and never replaced by the standard letter because of the
    fact check. Each sentence the check doubts stays and is marked; the letter window and the keyword window show it
    with the reason in plain words and two buttons: "True, keep" (the person confirms it, so the same sentence is not
    asked again) and "Remove" (the sentence goes and the text closes over it). The letter is ready, and uploaded, when
    no marked sentence is left.
off: no fact check on letters and CV lines.
strict: the behaviour before: a failing draft is refused, a refused letter ends as the standard letter.

Hard stops refuse a draft in every mode: a second greeting, text about the writing task, a placeholder, a missing part,
and a wrong employer or job title (evidence rules "employer" and "title"). The marks of a package are stored in
``letter_check.json`` next to its documents; the sentences the person kept in ``bestaetigte_saetze.yaml`` next to the
answer bank.
"""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Mapping

import yaml

MODES = ("review", "off", "strict")
RECORD = "letter_check.json"
CONFIRMED_NAME = "bestaetigte_saetze.yaml"

_state: dict[str, Any] = {"mode": "review", "confirmed": None}

# Evidence rules that are hard stops: a wrong employer or job title in the letter.
HARD_RULES = {"employer", "title", "forbidden", "name"}
# Problems of the letter checks (jobfilter/hooks.py) that are hard stops in every mode.
HARD = re.compile(r"contains a greeting|talks about the writing task|contains a placeholder|: empty$|^missing$")
# Problems that are about the form of the text, not about facts: they never refuse a letter in review or off mode and
# are not shown as marks (the letter stays as Claude wrote it).
FORM_ONLY = re.compile(r"words, expected|generic filler|bridge sentences|no sentence tells your experience|"
                       r"names neither the company nor the job|states a gap|a dash|an en dash|em dash")
# Problems of a CV line that are about its form (yesterday's rules: no keyword wedged in, no longer line): they keep
# refusing the line in every mode; every other problem of a line is a fact doubt.
CV_FORM = ("a dash", "more than a third longer", "the estimate word is gone", "the line's language changed",
           "the verb lost its ending", "the keyword was", "a label was put", "a word of the line was replaced",
           "more sentences than the line", "repeats a word the line already has", "the tools changed",
           "the group name changed", "an item of the line is gone", "items no backed keyword asks for", "an item twice",
           "the request did not ask")

# The reason of a fact doubt in plain words, by evidence rule.
PLAIN = {
    "activity": "None of your confirmed facts says you did this there",
    "overstated": "Your facts say this more modestly",
    "ability": "This claims an ability your facts do not show",
    "owner": "Your facts do not say this result was yours",
    "role": "A department is used as if it were a person",
    "empty": "This sentence says nothing beyond the job or the tool",
    "number": "This number is not in your facts",
    "number_context": "This number is used for something your facts do not say",
    "date": "This date is not in your facts",
    "tool": "Your facts do not name this tool for that work",
    "tier2": "This tool is basic knowledge in your facts, not used in a job",
    "degree": "This degree is not in your facts",
    "language": "This language level is above your profile",
    "ad_as_experience": "This comes from the ad, not from your experience",
    "ad_task_done": "This task comes from the ad, not from your experience",
    "bridge_experience": "This sentence presents the job's task as your experience",
    "bridge_level": "This sentence claims a level your facts do not show",
    "cannot_confirm": "Your facts cannot confirm this",
    "estimate": "This estimate is stated as a fact",
}


def configure(mode: str = "review", confirmed: str | Path | None = None) -> None:
    value = str(mode or "review").strip().casefold()
    _state["mode"] = value if value in MODES else "review"
    _state["confirmed"] = Path(confirmed) if confirmed else None


def mode() -> str:
    return str(_state["mode"])


def confirmed_path() -> Path | None:
    return _state["confirmed"]


def _norm(sentence: str) -> str:
    return " ".join(re.findall(r"\w+", str(sentence or "").casefold()))


def confirmed_sentences(path: str | Path | None = None) -> list[str]:
    """The sentences the person confirmed with "True, keep" (newest last)."""
    target = Path(path) if path else confirmed_path()
    if not target or not target.is_file():
        return []
    try:
        data = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return []
    return [str(item.get("sentence") or "") for item in data.get("sentences") or [] if isinstance(item, Mapping)
            and str(item.get("sentence") or "").strip()]


def is_confirmed(sentence: str, path: str | Path | None = None) -> bool:
    wanted = _norm(sentence)
    return bool(wanted) and any(_norm(item) == wanted for item in confirmed_sentences(path))


def keep(sentence: str, *, employer: str = "", path: str | Path | None = None) -> bool:
    """Store a sentence the person confirmed ("True, keep"): it is not asked again, and later checks read it as a fact
    the person stated (evidence.facts adds it to the facts). Returns False without a place to store it."""
    target = Path(path) if path else confirmed_path()
    if not target or not str(sentence or "").strip():
        return False
    try:
        data = yaml.safe_load(target.read_text(encoding="utf-8")) or {} if target.is_file() else {}
    except (OSError, yaml.YAMLError):
        data = {}
    items = [item for item in data.get("sentences") or [] if isinstance(item, Mapping)]
    if not any(_norm(item.get("sentence")) == _norm(sentence) for item in items):
        items.append({"sentence": " ".join(str(sentence).split()), "confirmed": date.today().isoformat(),
                      "seen_in": employer})
    target.parent.mkdir(parents=True, exist_ok=True)
    header = ("# Sentences you confirmed as true with \"True, keep\" in the letter or keyword window. The fact check\n"
              "# reads them as your own facts and does not ask again. Delete a line to take it back.\n")
    target.write_text(header + yaml.safe_dump({"sentences": items}, allow_unicode=True, sort_keys=False),
                      encoding="utf-8")
    return True


def plain(rule: str, message: str) -> str:
    """The reason of a doubt in plain words, with the checker's detail after it."""
    lead = PLAIN.get(rule, "Your confirmed facts do not show this")
    return f"{lead} ({message})" if message else lead


def sentence_of(text: str, part: str) -> str:
    """The sentence of ``text`` that contains ``part`` (the whole text when none does)."""
    for sentence in re.split(r"(?<=[.!?])\s+", " ".join(str(text or "").split())):
        if part and part in sentence:
            return sentence.strip()
    return " ".join(str(text or "").split())


def cv_fact_problem(problem: str) -> bool:
    """Is a problem of a reworded CV line a fact doubt (marked in review mode, ignored with off)?"""
    return not str(problem).startswith(CV_FORM)


# ------------------------------------------------------------------------------------------------- marks


def load(folder: str | Path) -> dict[str, Any]:
    try:
        data = json.loads((Path(folder) / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"marks": []}
    return data if isinstance(data, dict) else {"marks": []}


def save_marks(folder: str | Path, marks: Iterable[Mapping[str, Any]], *, replace: str) -> list[dict[str, Any]]:
    """Store the marks of one part of a package: ``replace`` "letter" replaces the letter's marks (parts intro and
    company_paragraph), "cv" the marks of the CV lines; the other part's marks stay. Returns all marks."""
    from .safeio import atomic_write_json
    folder = Path(folder)
    data = load(folder)
    keep_other = [item for item in data.get("marks") or []
                  if (str(item.get("part") or "").startswith("cv:")) != (replace == "cv")]
    new = []
    for item in marks:
        entry = {key: item[key] for key in ("part", "sentence", "reasons", "original") if key in item}
        entry["status"] = "open"
        new.append(entry)
    combined = keep_other + new
    for number, item in enumerate(combined, 1):
        item["id"] = f"m{number}"
    data = {"mode": mode(), "marks": combined}
    try:
        atomic_write_json(folder / RECORD, data)
    except OSError:
        pass
    return combined


def open_marks(folder: str | Path) -> list[dict[str, Any]]:
    return [item for item in load(folder).get("marks") or [] if item.get("status") == "open"]


def set_status(folder: str | Path, mark_id: str, status: str) -> dict[str, Any]:
    from .safeio import atomic_write_json
    data = load(folder)
    found = next((item for item in data.get("marks") or [] if item.get("id") == mark_id), None)
    if found is None:
        raise ValueError("This sentence is not marked any more.")
    found["status"] = status
    atomic_write_json(Path(folder) / RECORD, data)
    return found


def summary(folder: str | Path) -> str:
    """One line why the uploads wait, or ""."""
    marks = open_marks(folder)
    if not marks:
        return ""
    count = len(marks)
    return (f"{count} sentence{'s' if count != 1 else ''} of Claude's letter or CV need{'s' if count == 1 else ''} your "
            "check (True, keep or Remove in the letter window); the letter and CV are uploaded when none is left")


def remove_sentence(text: str, sentence: str) -> str:
    """``text`` without ``sentence``, the gap closed (one space between the sentences around it)."""
    value = " ".join(str(text or "").split())
    target = " ".join(str(sentence or "").split())
    if not target or target not in value:
        return value
    value = value.replace(target, " ", 1)
    value = " ".join(value.split())
    value = re.sub(r"\s+([.,;:!?])", r"\1", value)
    return value.strip()
