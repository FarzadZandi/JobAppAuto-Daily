"""Letters and form answers from the experience bank (Story Agent, step 3; setting ``experience_bank``, off in the
code and switched on by guide stage 11 for a person whose bank prints OK).

Letters: instead of one fixed pair per family (``anschreiben_bausteine.yaml``), each job gets the two stories of the
bank (``jobfilter/storybank.py``) that serve its requirement matrix (``requirements.py``) best, with the
requirements the CV leaves open counted first: the tailored CV's own verdicts (``cv_tailoring.json``) or, without
them, the requirements no CV line matches. Two stories of the same station are taken only when no other serves the
ad. The next best stories go to the fit paragraph that Claude Haiku writes ("WEITERE BELEGE"), so its prompt holds
these few texts instead of every paragraph of every family. With fewer than two stories that serve the ad, the
family pair is used as before.

Form answers: a free-text question about the person's experience (not one about the employer) and a question about
a tool the answer bank has no example for are answered with a 50- or 150-word answer of the bank when one of its
stories retells what the question asks (the question's own terms, matched like requirements); the job's ad only
breaks ties. Only what is left goes into the one combined Claude request of the page. Every text passes the
evidence checker with the job's facts before it is used. Rules and data only: no model, no network.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .germantext import fold

OPEN_BOOST = 2.0         # a requirement the CV leaves open counts double
SAME_STATION = 0.8       # a second story of the same station is worth less
QUESTION_FLOOR = 60      # a story answers a question only when it serves one of its terms at least as transferable
FURTHER = 2              # stories for the fit paragraph, after the two proofs
STORY_QUESTION = re.compile(
    r"erfahrung|beispiel|situation|projekt|schilder|beschreib|erz[aä]hl|herausforderung|erfolg|problem|vorgehen|"
    r"aufgabe|kenntnis|umgang|arbeit|t[aä]tigkeit|leist|beitrag|einbring|"
    r"experience|example|project|describe|tell us|challenge|achievement|accomplish|approach|worked|background",
    re.IGNORECASE)
SCENARIO = re.compile(r"beispiel|situation|schilder|beschreib|erz[aä]hl|star\b|vorgehen|herausforderung|"
                      r"example|situation|scenario|describe|tell us|challenge|approach", re.IGNORECASE)
_CACHE: dict[str, Any] = {"key": None, "bank": None}


@dataclass
class CheckedBank:
    """The experience bank with its check against the configured ledger: only what passed is ever used."""
    stories: list[Any]
    report: Any
    path: Path

    def ready(self, kind: str) -> list[Any]:
        return [story for story in self.stories if kind in (self.report.ready.get(story.id) or [])]


def load_checked(path: str | Path | None, *, tools: Iterable[str] = ()) -> CheckedBank | None:
    """The bank of ``path`` checked against the ledger the evidence checker uses; None without a valid bank or ledger.

    The check runs once per change of the bank file or of the configured ledger.
    """
    from . import evidence
    from .storybank import BankError, check_bank, load_bank
    if not path or not Path(path).is_file() or not evidence.ready():
        return None
    facts = evidence.configured()
    stat = Path(path).stat()
    key = (str(path), stat.st_mtime_ns, stat.st_size, id(facts["ledger"]), id(facts["cv"]))
    if _CACHE["key"] == key:
        return _CACHE["bank"]
    try:
        stories = load_bank(path)
    except BankError:
        _CACHE.update({"key": key, "bank": None})
        return None
    tools = [*tools, *(str(skill) for skill in (facts["cv"] or {}).get("skills") or []),
             *(str(name) for name in (facts["bank"] or {}).get("tier2_skills") or [])]
    report = check_bank(stories, facts["ledger"], facts["cv"], tools=tools)
    bank = CheckedBank(stories, report, Path(path))
    _CACHE.update({"key": key, "bank": bank})
    return bank


def reset() -> None:
    _CACHE.update({"key": None, "bank": None})


# ------------------------------------------------------------------------------------------------- letters


@dataclass
class Pick:
    story: Any
    text: str
    score: float
    serves: list[str] = field(default_factory=list)       # ad terms it serves, strongest first
    open_serves: list[str] = field(default_factory=list)  # of those, the ones the CV leaves open

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.story.id, "title": self.story.title, "station": self.story.station,
                "entries": sorted({entry for sentence in self.story.sentences("star") for entry in sentence.entries}),
                "score": round(self.score, 3), "serves": self.serves[:8], "open": self.open_serves[:8]}


def open_requirements(matrix: Any, record: Mapping[str, Any] | None = None, cv_lines: Sequence[str] = (), *,
                      tools: Iterable[str] = ()) -> set[str]:
    """Keys of the ad's requirements the CV does not show: the tailoring record's verdicts when there is one, else
    the requirements no line of the CV matches directly."""
    if record and record.get("requirements"):
        return {str(row["key"]) for row in record["requirements"] if row.get("verdict") not in {"present", "covered"}}
    from .tailoring import Analyser, Unit, match
    lines = [line for line in cv_lines if str(line).strip()]
    analyser = Analyser([*lines, *(item.term for item in matrix.requirements)], list(tools))
    units = [analyser.unit(Unit(f"l{index}", "line", str(line))) for index, line in enumerate(lines)]
    found = set()
    for requirement in matrix.requirements:
        if not any(match(requirement, unit, analyser).direct for unit in units):
            found.add(requirement.key)
    return found


def _scores(stories: Sequence[Any], matrix: Any, kind: str, tools: Iterable[str]) -> dict[str, dict[str, tuple[float, str]]]:
    """Per story: requirement key -> (value, term) for each requirement it serves (confidence 45 or more)."""
    from .tailoring import PRIORITY_FACTOR, Analyser, Unit, match
    requirements = [item for item in matrix.requirements if item.priority != "body"]
    analyser = Analyser([*(story.text(kind) for story in stories), *(item.term for item in requirements)], list(tools))
    found: dict[str, dict[str, tuple[float, str]]] = {}
    for story in stories:
        unit = analyser.unit(Unit(story.id, "bullet", story.text(kind), story.station))
        served = {}
        for requirement in requirements:
            confidence = match(requirement, unit, analyser).confidence
            if confidence >= 45:
                served[requirement.key] = (requirement.weight * PRIORITY_FACTOR[requirement.priority] * confidence / 100,
                                           requirement.term)
        found[story.id] = served
    return found


def pick_proofs(
    bank: CheckedBank, matrix: Any, *, open_keys: Iterable[str] = (), ad: str = "", title: str = "",
    employer: str = "", count: int = 2, tools: Iterable[str] = (),
) -> tuple[list[Pick], list[Pick]]:
    """(the proofs for the letter, the stories for the fit paragraph). Empty proofs: use the family pair.

    Greedy: each proof adds the most of what the proofs before it did not serve yet, the CV's open requirements
    counted double; the first proof serves an open requirement whenever a story can. A story whose text the
    evidence checker finds anything in, with this job's facts, is never used.
    """
    from . import evidence
    facts = evidence.facts(ad=ad, title=title, employer=employer)
    candidates = [story for story in bank.ready("star")
                  if not evidence.check(story.text("star"), facts, kind="paragraph")]
    if len(candidates) < count:
        return [], []
    open_set = set(open_keys)
    scores = _scores(candidates, matrix, "star", tools)
    chosen: list[Pick] = []
    served: set[str] = set()

    def gain(story: Any) -> float:
        own = scores[story.id]
        value = sum(score * (OPEN_BOOST if key in open_set else 1.0) for key, (score, _) in own.items() if key not in served)
        if any(pick.story.station == story.station for pick in chosen):
            value *= SAME_STATION
        return value

    def opens(story: Any) -> bool:
        return any(key in open_set and key not in served for key in scores[story.id])

    remaining = list(candidates)
    while remaining and len(chosen) < count:
        # The first proof serves an open requirement whenever a story can; then the largest gain; then the id.
        ranked = sorted(remaining, key=lambda story: (-(opens(story) and not chosen), -gain(story), story.id))
        best = ranked[0]
        own = scores[best.id]
        if not own:
            break  # it serves nothing of the ad: the family pair is used
        ordered = sorted(own.items(), key=lambda item: -item[1][0])
        chosen.append(Pick(best, best.text("star"), gain(best), [term for _, (_, term) in ordered],
                           [term for key, (_, term) in ordered if key in open_set]))
        served |= set(own)
        remaining.remove(best)
    if len(chosen) < count:
        return [], []
    further = sorted(remaining, key=lambda story: (-sum(value for value, _ in scores[story.id].values()), story.id))
    extra = [Pick(story, story.text("star"), sum(value for value, _ in scores[story.id].values()),
                  [term for _, term in sorted(scores[story.id].values(), key=lambda pair: -pair[0])])
             for story in further[:FURTHER] if scores[story.id]]
    return chosen, extra


def proof_record(picks: Sequence[Pick], further: Sequence[Pick]) -> dict[str, Any]:
    """What letter_brief.json keeps of the choice (the app, the hook prompt and the letter read it from there)."""
    return {"proof_source": "experience bank", "proof_paragraphs": [pick.text for pick in picks],
            "proof_stories": [pick.as_dict() for pick in picks],
            "further_proof": [pick.text for pick in further],
            "further_stories": [pick.as_dict() for pick in further]}


def proof_picker(config) -> Any:
    """For prepare_application_packages (setting experience_bank): the job's proofs, or None for the family pair."""
    if not getattr(config, "experience_bank", False):
        return None

    def pick(job: Any, family: str, record: Mapping[str, Any] | None, cv_path: Path | None, *,
             keep: Mapping[str, Any] | None = None) -> dict[str, Any] | None:
        from . import requirements
        from .autofill import cv_text
        bank = load_checked(getattr(config, "experience_bank_path", None))
        if bank is None:
            return None
        from . import evidence
        facts = evidence.configured()
        if keep and len(keep.get("proof_paragraphs") or []) == 2:
            # A letter whose hook is written keeps its two stories while both are still ready and pass the checker.
            job_facts = evidence.facts(ad=str(getattr(job, "full_text", "") or ""), title=str(getattr(job, "title", "") or ""),
                                       employer=str(getattr(job, "employer", "") or ""))
            ready = {story.text("star") for story in bank.ready("star")
                     if not evidence.check(story.text("star"), job_facts, kind="paragraph")}
            if all(str(text) in ready for text in keep["proof_paragraphs"]):
                return dict(keep)
        tools = [*(str(skill) for skill in (facts["cv"] or {}).get("skills") or []),
                 *(str(name) for name in (facts["bank"] or {}).get("tier2_skills") or [])]
        ad = str(getattr(job, "full_text", "") or "")
        title, employer = str(getattr(job, "title", "") or ""), str(getattr(job, "employer", "") or "")
        matrix = requirements.build(ad, title, employer, tools=tools)
        lines: list[str] = []
        if not (record and record.get("requirements")) and cv_path is not None and Path(cv_path).is_file():
            import zipfile
            try:
                lines = cv_text(cv_path).splitlines()
            except (OSError, ValueError, KeyError, zipfile.BadZipFile):
                lines = []  # an unreadable CV: every requirement counts as open
        open_keys = open_requirements(matrix, record, lines, tools=tools)
        picks, further = pick_proofs(bank, matrix, open_keys=open_keys, ad=ad, title=title, employer=employer,
                                     tools=tools)
        return proof_record(picks, further) if picks else None

    return pick


# ------------------------------------------------------------------------------------------------- form answers


# Words every experience question has: they say how to answer, not what about ("Beschreiben Sie ein Projekt, in dem
# Sie eine Auswertung automatisiert haben" asks about the Auswertung).
QUESTION_WORDS = frozenset("""
erfahrung erfahrungen beispiel beispiele situation situationen projekt projekte aufgabe aufgaben herausforderung
herausforderungen problem probleme vorgehen erfolg erfolge kenntnis kenntnisse umgang arbeit taetigkeit taetigkeiten
leistung beitrag stelle position unternehmen bereich bereiche thema themen
experience example project projects task tasks challenge problem approach background role position
""".split())
SHORT = re.compile(r"\bkurz\b|\bknapp\b|\bbriefly\b|\bshort\b|in wenigen s[aä]tzen", re.IGNORECASE)


def answer_from_bank(
    bank: CheckedBank, label: str, *, max_chars: int = 600, ad: str = "", title: str = "", employer: str = "",
    used: Iterable[str] = (), tools: Iterable[str] = (),
) -> tuple[str, Any, str] | None:
    """(answer text, story, "answer_50" or "answer_150") for one form question, or None when no story retells what
    it asks.

    Each ready answer that fits the field is matched on its own against the question's terms (without the words every
    such question has); the answer that serves the most of them, most strongly, wins; then the 150-word answer for a
    question about an example or situation (the 50-word one when it asks for a short answer); then a story not used
    on this page yet; then the job's ad.
    """
    from . import requirements
    from .tailoring import Analyser, Unit, match
    question = requirements.build(str(label or ""), "", "", tools=list(tools))
    asked = [item for item in question.requirements
             if item.kind != "soft" and not (item.kind != "tool" and fold(item.term) in QUESTION_WORDS)]
    if not asked:
        return None
    options = [(story, kind) for story in bank.stories for kind in ("answer_150", "answer_50")
               if kind in (bank.report.ready.get(story.id) or []) and len(story.text(kind)) <= max_chars]
    if not options:
        return None
    analyser = Analyser([*(story.text(kind) for story, kind in options), *(item.term for item in asked)], list(tools))
    job = requirements.build(ad, title, employer, tools=list(tools)) if ad.strip() else None
    stories = list({story.id: story for story, _ in options}.values())
    job_scores = _scores(stories, job, "answer_50", tools) if job else {}
    long_wanted = bool(SCENARIO.search(str(label or ""))) and not SHORT.search(str(label or ""))
    used = set(used)
    ranked = []
    for story, kind in options:
        unit = analyser.unit(Unit(f"{story.id}:{kind}", "bullet", story.text(kind), story.station))
        confidences = [match(item, unit, analyser).confidence for item in asked]
        served = sum(value >= QUESTION_FLOOR for value in confidences)
        if not served:
            continue
        on_job = sum(value for value, _ in job_scores.get(story.id, {}).values())
        ranked.append(((served, max(confidences), (kind == "answer_150") == long_wanted, story.id not in used, on_job),
                       story.id, kind, story))
    if not ranked:
        return None
    ranked.sort(key=lambda item: (item[0], [-ord(char) for char in item[1]]), reverse=True)
    _, _, kind, story = ranked[0]
    return story.text(kind), story, kind


def is_story_question(label: str) -> bool:
    """A question about the person's own experience (examples, tasks, projects, tools), not about the employer."""
    from .answerbank import EMPLOYER_FREE
    text = str(label or "")
    return bool(STORY_QUESTION.search(text)) and not EMPLOYER_FREE.search(text)

