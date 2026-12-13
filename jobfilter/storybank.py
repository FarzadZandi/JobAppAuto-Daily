"""Experience bank (Story Agent, step 2): stories told from confirmed ledger entries only, sentence by sentence.

``Job App Docs/erfahrungen.yaml`` (format in ``erfahrungen.example.yaml``, schema
``templates/experience_bank.schema.json``) holds, per experience, one STAR story (situation, task, action, result;
40 to 90 words together, the length of a letter's proof paragraph), one to three CV bullets, a 50-word and a
150-word answer for application forms. Every sentence names the ledger entries it retells (``entries``). The guide
chat writes the bank in stage 5b from the details the person confirmed; this module checks it and the app uses it
(letters pick their proof paragraphs from it, form answers come from it before any model call). Nothing here
writes text or calls a model.

A sentence traces to the ledger when every entry it names exists, belongs to its experience, is T1 and confirmed
(basic knowledge is never told as experience, unclear and unconfirmed entries are never printed), and the sentence
retells them: each of its numbers is a number of those entries, each tool is theirs, an employer or school it
names is the station of one of them, and it shares their words. Every text also passes the evidence checker
(``evidence.check``; kind paragraph for the story, cv for bullets, answer for answers), so estimates keep "etwa"
or "rund" and numbers nobody can confirm are never printed. A part marked ``[FEHLT: ...]`` is not used.

Layout after mcmespinaa/job-application-toolkit (MIT, design only, no code copied; THIRD_PARTY_NOTICES.md): drop-in
pieces with their source and no invented metrics, and a visible marker for what only the person can supply.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import yaml

from .germantext import clean, fold, numbers, same_value, tokens

EXAMPLE_NAME = "erfahrungen.example.yaml"
PARTS = ("situation", "task", "action", "result")
TEXT_KINDS = ("star", "bullets", "answer_50", "answer_150")
EXPERIENCE_KEYS = ("id", "title", "station", "entries", "star", "bullets", "answer_50", "answer_150")
SENTENCE_KEYS = ("text", "entries")
STORY_WORDS = (40, 90)       # a letter's proof paragraph (paragraph_bank.MIN_WORDS, MAX_WORDS)
ANSWER_WORDS = {"answer_50": (20, 50), "answer_150": (40, 150)}  # 50 and 150 are the forms' limits; never padded
BULLET_CHARS = 180           # two CV lines (cvbuild: about 90 characters per bullet line)
MISSING = "[FEHLT"
CHECK_KIND = {"star": "paragraph", "bullets": "cv", "answer_50": "answer", "answer_150": "answer"}
FIRST_PERSON = re.compile(r"\b(?:ich|mein|meine|meinen|meinem|meiner|mich|mir)\b", re.IGNORECASE)
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}")


class BankError(ValueError):
    """The experience bank is missing or not valid; the message names every problem."""


def _text(value: object) -> str:
    return " ".join(str(value if value is not None else "").split())


@dataclass
class Sentence:
    text: str
    entries: list[str]

    def as_dict(self) -> dict[str, Any]:
        return {"text": self.text, "entries": list(self.entries)}


@dataclass
class Story:
    """One experience of the bank, cleaned. ``star`` maps each part to its sentences."""
    id: str
    title: str
    station: str
    entries: list[str]
    star: dict[str, list[Sentence]] = field(default_factory=dict)
    bullets: list[Sentence] = field(default_factory=list)
    answer_50: list[Sentence] = field(default_factory=list)
    answer_150: list[Sentence] = field(default_factory=list)

    def sentences(self, kind: str) -> list[Sentence]:
        if kind == "star":
            return [sentence for part in PARTS for sentence in self.star.get(part, [])]
        return list(getattr(self, kind))

    def text(self, kind: str) -> str:
        """The text of one kind as printed: the story as one paragraph, an answer as one text."""
        return " ".join(sentence.text for sentence in self.sentences(kind))

    def ready(self, kind: str) -> bool:
        found = self.sentences(kind)
        if kind == "star" and any(not self.star.get(part) for part in PARTS):
            return False
        return bool(found) and not any(MISSING in sentence.text for sentence in found)

    def all_sentences(self) -> list[tuple[str, Sentence]]:
        return [(kind, sentence) for kind in TEXT_KINDS for sentence in self.sentences(kind)]


# ------------------------------------------------------------------------------------------------- reading


def _sentences(value: object, where: str, problems: list[str]) -> list[Sentence]:
    if value in (None, ""):
        return []
    items = value if isinstance(value, list) else [value]
    found = []
    for index, item in enumerate(items, 1):
        label = f"{where} sentence {index}"
        if isinstance(item, str):
            problems.append(f"{label}: needs text and entries (the ledger ids it retells)")
            continue
        if not isinstance(item, Mapping):
            problems.append(f"{label}: must be text with entries")
            continue
        extra = sorted(set(map(str, item)) - set(SENTENCE_KEYS))
        if extra:
            problems.append(f"{label}: unknown keys {', '.join(extra)}")
        text = _text(item.get("text"))
        raw = item.get("entries")
        entries = [_text(raw)] if isinstance(raw, str) else [_text(value) for value in raw or [] if _text(value)]
        if not text:
            problems.append(f"{label}: text is missing")
        if not entries and MISSING not in text:
            problems.append(f"{label}: names no ledger entry; every sentence retells confirmed entries")
        found.append(Sentence(text, entries))
    return found


def validate_bank(raw: object) -> list[Story]:
    """The bank's experiences, or BankError naming every structural problem (the facts are checked by check_bank)."""
    problems: list[str] = []
    if isinstance(raw, list):
        raw = {"experiences": raw}
    if not isinstance(raw, Mapping):
        raise BankError("The file must contain the list experiences (id, title, station, entries, star, bullets, "
                        "answer_50, answer_150).")
    extra = sorted(set(map(str, raw)) - {"experiences"})
    if extra:
        problems.append(f"file: unknown keys {', '.join(extra)}")
    stories: list[Story] = []
    seen: set[str] = set()
    for index, item in enumerate(raw.get("experiences") or [], 1):
        if not isinstance(item, Mapping):
            problems.append(f"experience {index}: must have id, title, station, entries and the texts")
            continue
        story_id = _text(item.get("id"))
        where = f"experience {story_id or index}"
        unknown = sorted(set(map(str, item)) - set(EXPERIENCE_KEYS))
        if unknown:
            problems.append(f"{where}: unknown keys {', '.join(unknown)}")
        if not story_id or not ID.fullmatch(story_id):
            problems.append(f"{where}: id must be letters, digits, - or _ (for example X01)")
        elif fold(story_id) in seen:
            problems.append(f"{where}: id is used twice")
        seen.add(fold(story_id))
        entries = [_text(value) for value in item.get("entries") or [] if _text(value)]
        if not entries:
            problems.append(f"{where}: entries is empty (the ledger ids the experience retells)")
        star_raw = item.get("star") or {}
        if not isinstance(star_raw, Mapping):
            problems.append(f"{where}: star must have situation, task, action and result")
            star_raw = {}
        wrong = sorted(set(map(str, star_raw)) - set(PARTS))
        if wrong:
            problems.append(f"{where}: star has unknown parts {', '.join(wrong)}")
        story = Story(story_id, _text(item.get("title")), _text(item.get("station")).casefold(), entries)
        for part in PARTS:
            story.star[part] = _sentences(star_raw.get(part), f"{where} star {part}", problems)
        story.bullets = _sentences(item.get("bullets"), f"{where} bullets", problems)
        story.answer_50 = _sentences(item.get("answer_50"), f"{where} answer_50", problems)
        story.answer_150 = _sentences(item.get("answer_150"), f"{where} answer_150", problems)
        stories.append(story)
    if not stories and not problems:
        problems.append("file: no experiences")
    if problems:
        raise BankError("; ".join(problems))
    return stories


def load_bank(path: str | Path) -> list[Story]:
    bank_path = Path(path)
    if not bank_path.is_file():
        raise BankError(f"Experience bank not found: {bank_path}. Guide stage 5b writes it.")
    try:
        raw = yaml.safe_load(bank_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise BankError(f"{bank_path} is not valid YAML: {error}") from error
    try:
        return validate_bank(raw)
    except BankError as error:
        raise BankError(f"{bank_path}: {error}") from error


# ------------------------------------------------------------------------------------------------- tracing


def _content(text: str) -> list[tuple[str, str]]:
    """(stem, activity root) of each content word: four letters or more, no function word."""
    from .requirements import FUNCTION_WORDS
    from .tailoring import root
    return [(token.stem, root(token.folded)) for token in tokens(clean(text))
            if len(token.folded) >= 4 and token.folded not in FUNCTION_WORDS]


def _station_words(entries: Iterable[Mapping[str, Any]], known: Mapping[str, Mapping[str, Any]]) -> set[str]:
    words: set[str] = set()
    for entry in entries:
        station = known.get(entry.get("station") or "", {})
        for key in ("title", "employer", "school", "city", "degree", "field"):
            words |= {stem for stem, _ in _content(str(station.get(key) or ""))}
    return words


def _shares(word: tuple[str, str], cited: list[tuple[str, str]], parts: set[str]) -> bool:
    stem, activity = word
    if any(stem == other or (len(activity) >= 5 and activity == root_) for other, root_ in cited):
        return True
    if stem in parts or any(len(other) >= 5 and other in stem for other, _ in cited):
        return True
    # the same word in another form: "monatlich" and "Monat", "automatisierte" and "automatisch"
    return any(len(stem) >= 5 and len(other) >= 5 and stem[:5] == other[:5] for other, _ in cited)


# Words that tell a story without stating a fact (order, time, purpose, the STAR frame). Every other content word
# of a sentence must come from the ledger entries it names or from its station: a result, a role, a cause or a
# praise that no entry states is a new claim, however well the rest of the sentence retells the entry.
_NARRATIVE_WORDS = (
    "dafür dadurch dabei damit danach davor vorher zuvor zusätzlich außerdem zunächst anschließend schließlich später "
    "seitdem seither bevor nachdem während sobald deshalb daher somit hierfür hierzu dazu darin daraus wobei "
    "kommen kommt kamen gehen geht ging haben habe hatte sein werden wurde machen machte nutzen nutzte verwenden "
    "verwendete einsetzen setzte arbeiten arbeitete bestehen bestand besteht gehören gehörte lauten lautete "
    "Aufgabe Aufgaben Ziel Ergebnis Ausgangslage Situation Rahmen Arbeit Tätigkeit Zeit Zeitraum heute damals "
    "jeden jede jedes regelmäßig eigene eigenen selbst gemeinsam konkret"
)
_NARRATIVE: frozenset[str] = frozenset()


def _narrative() -> frozenset[str]:
    global _NARRATIVE
    if not _NARRATIVE:
        _NARRATIVE = frozenset(stem for stem, _ in _content(_NARRATIVE_WORDS)) | frozenset(
            token.stem for token in tokens(clean(_NARRATIVE_WORDS)))
    return _NARRATIVE


def _tool_keys(text: str, tools: Iterable[str]) -> dict[str, str]:
    from .detail import _tool_names
    from .evidence import tool_key
    return {tool_key(name): name for name in _tool_names(text, tools)}


def trace_problems(
    sentence: Sentence, story: Story, ledger: Mapping[str, Any], cv_data: Mapping[str, Any] | None, *,
    tools: Iterable[str] = (),
) -> list[str]:
    """Why a sentence does not trace to confirmed ledger entries (empty: it does)."""
    from .cvdata import stations
    from .evidence import tool_key
    from .germantext import split_compound
    if MISSING in sentence.text:
        return []
    by_id = {fold(entry["id"]): entry for entry in ledger.get("entries") or []}
    problems: list[str] = []
    cited = []
    for entry_id in sentence.entries:
        entry = by_id.get(fold(entry_id))
        if entry is None:
            problems.append(f"{entry_id} is not in the ledger")
            continue
        if fold(entry_id) not in {fold(value) for value in story.entries}:
            problems.append(f"{entry_id} is not one of the experience's entries")
        if entry["tier"] == "T2":
            problems.append(f"{entry_id} is basic knowledge (T2): never told as experience")
        elif entry["tier"] != "T1":
            problems.append(f"{entry_id} is unclear (tier U): never printed")
        elif not entry["confirmed"]:
            problems.append(f"{entry_id} is not confirmed yet: never printed")
        cited.append(entry)
    if not cited:
        return problems or ["names no ledger entry"]
    text = clean(sentence.text)
    values = [number["number"] for entry in cited for number in entry["numbers"] if number["number"] is not None]
    for number in numbers(text):
        if not any(same_value(number.value, value) for value in values):
            problems.append(f"the number {number.shown} is not in {', '.join(entry['id'] for entry in cited)}")
    own_tools = {tool_key(tool) for entry in cited for tool in entry["tools"]}
    own_tools |= set(_tool_keys(" ".join(entry["statement"] for entry in cited), tools))
    for key, name in _tool_keys(text, tools).items():
        if key not in own_tools:
            problems.append(f"the tool {name} is not in {', '.join(entry['id'] for entry in cited)}")
    known = stations(cv_data) if cv_data else {}
    folded = fold(text)
    places: dict[str, set[str]] = {}  # an employer can also be a school ("Beispieluniversität")
    for station_id, station in known.items():
        name = _text(station.get("employer") or station.get("school"))
        if name:
            places.setdefault(name, set()).add(station_id)
    for name, where in places.items():
        if fold(name) in folded and not any(entry["station"] in where for entry in cited):
            problems.append(f"{name} is not the station of {', '.join(entry['id'] for entry in cited)}")
    station_words = _station_words(cited, known)
    cited_words = [word for entry in cited for word in _content(entry["statement"])]
    parts = {part for stem, _ in cited_words for part in split_compound(stem, {other for other, _ in cited_words})}
    words = [word for word in _content(text) if word[0] not in station_words]
    shared = [word for word in words if _shares(word, cited_words, parts)]
    needed = 2 if len(words) >= 6 else 1
    if words and len(shared) < needed:
        problems.append(f"does not retell {', '.join(entry['id'] for entry in cited)} "
                        f"(shares {len(shared)} of {len(words)} words)")
    neutral = _narrative()
    spoken = {token.stem: token.text for token in tokens(text)}
    added = [spoken.get(word[0], word[0]) for word in words if word not in shared and word[0] not in neutral]
    counted = {fold(number.shown) for number in numbers(text)}  # a number has its own, clearer message
    added = [word for word in added if fold(word) not in counted]
    if added:
        problems.append(f"says more than {', '.join(entry['id'] for entry in cited)}: "
                        f"{', '.join(dict.fromkeys(added))} (confirm it as a detail in the ledger first, or leave it out)")
    return problems


# ------------------------------------------------------------------------------------------------- checking


@dataclass
class BankReport:
    errors: list[str] = field(default_factory=list)
    confirm: list[str] = field(default_factory=list)
    sentences: int = 0
    traced: int = 0
    ready: dict[str, list[str]] = field(default_factory=dict)   # story id -> kinds ready to use
    missing: dict[str, list[str]] = field(default_factory=dict)  # story id -> kinds still [FEHLT]

    @property
    def ok(self) -> bool:
        return not self.errors and not self.confirm

    @property
    def traced_percent(self) -> float | None:
        return round(100 * self.traced / self.sentences, 1) if self.sentences else None


def _dash_problems(text: str) -> list[str]:
    from .paragraph_bank import _dash_problems as dashes
    return dashes(text)


def _words(text: str) -> int:
    from .paragraph_bank import word_count
    return word_count(text)


def check_story(story: Story, ledger: Mapping[str, Any], cv_data: Mapping[str, Any] | None, *,
                tools: Iterable[str] = ()) -> tuple[list[str], list[str], int, int, list[str]]:
    """(errors, to confirm, sentences, traced sentences, kinds ready) of one experience.

    The evidence checker must be configured with the person's facts (``evidence.configure`` or
    ``configure_data``); every text is checked as the app prints it.
    """
    from . import evidence
    from .cvdata import stations
    tools = list(tools)
    label = story.id
    errors: list[str] = []
    confirm: list[str] = []
    by_id = {fold(entry["id"]): entry for entry in ledger.get("entries") or []}
    known = stations(cv_data) if cv_data else {}
    if story.station and story.station not in known:
        errors.append(f"{label}: station {story.station} is not an id in lebenslauf_daten.yaml")
    for entry_id in story.entries:
        entry = by_id.get(fold(entry_id))
        if entry is None:
            errors.append(f"{label}: entry {entry_id} is not in the ledger")
        elif entry["station"] and story.station and entry["station"] != story.station:
            errors.append(f"{label}: entry {entry_id} is at {entry['station']}, not at {story.station}")
    whole = bool(errors)  # a wrong station or entry of the experience: nothing of it is used
    total = traced = 0
    ready = []
    facts = evidence.facts()
    for kind in TEXT_KINDS:
        found = story.sentences(kind)
        if not found or any(MISSING in sentence.text for sentence in found):
            continue  # nothing written yet, or still [FEHLT]: not used
        own: list[str] = []
        own_confirm: list[str] = []
        for sentence in found:
            total += 1
            problems = trace_problems(sentence, story, ledger, cv_data, tools=tools)
            own += [f"{label} {kind}: \"{sentence.text[:60]}\": {problem}" for problem in problems]
            traced += not problems
            if kind == "bullets":
                if len(sentence.text) > BULLET_CHARS:
                    own.append(f"{label} bullets: {len(sentence.text)} characters, at most {BULLET_CHARS}")
                if FIRST_PERSON.search(sentence.text):
                    own.append(f"{label} bullets: a CV line has no 'ich' or 'mein' (verb first, as in the CV)")
        text = story.text(kind)
        words = _words(text)
        if kind == "star":
            if any(not story.star.get(part) for part in PARTS):
                own.append(f"{label} star: needs situation, task, action and result")
            low, high = STORY_WORDS
            if not low <= words <= high:
                own.append(f"{label} star: {words} words, expected {low} to {high}")
        elif kind in ANSWER_WORDS:
            low, high = ANSWER_WORDS[kind]
            if not low <= words <= high:
                own.append(f"{label} {kind}: {words} words, expected {low} to {high}")
        for value in ([text] if kind != "bullets" else [sentence.text for sentence in found]):
            for finding in evidence.check(value, facts, kind=CHECK_KIND[kind]):
                (own if finding.severity == "block" else own_confirm).append(f"{label} {kind}: {finding.message}")
            own += [f"{label} {kind}: {problem}" for problem in _dash_problems(value)]
            if "[" in value or "<" in value:
                own.append(f"{label} {kind}: contains a placeholder")
        errors += own
        confirm += own_confirm
        if not own and not own_confirm:
            ready.append(kind)
    if whole:
        ready = []
    return list(dict.fromkeys(errors)), list(dict.fromkeys(confirm)), total, traced, ready


def check_bank(stories: Sequence[Story], ledger: Mapping[str, Any], cv_data: Mapping[str, Any] | None, *,
               tools: Iterable[str] = ()) -> BankReport:
    """Every experience: traced sentences, evidence findings, lengths; what is ready to use."""
    report = BankReport()
    tools = list(tools)
    for story in stories:
        errors, confirm, total, traced, ready = check_story(story, ledger, cv_data, tools=tools)
        report.errors += errors
        report.confirm += confirm
        report.sentences += total
        report.traced += traced
        report.ready[story.id] = ready
        report.missing[story.id] = [kind for kind in TEXT_KINDS if story.sentences(kind)
                                    and any(MISSING in sentence.text for sentence in story.sentences(kind))]
    return report


def format_report(report: BankReport, path: str | Path, stories: Sequence[Story]) -> str:
    lines = [f"Experience bank: {path}"]
    for story in stories:
        ready = ", ".join(report.ready.get(story.id) or []) or "nothing"
        missing = report.missing.get(story.id) or []
        lines.append(f"  {story.id} {story.title}: ready {ready}" + (f"; FEHLT {', '.join(missing)}" if missing else ""))
    lines += [f"ERROR: {item}" for item in report.errors]
    lines += [f"CONFIRM: {item}" for item in report.confirm]
    percent = report.traced_percent
    lines.append(f"Summary: {len(stories)} experiences, {report.sentences} sentences, {report.traced} traced to "
                 f"confirmed ledger entries ({percent if percent is not None else 0} %), {len(report.errors)} error(s), "
                 f"{len(report.confirm)} to confirm")
    return "\n".join(lines)


# ------------------------------------------------------------------------------------------------- for the app


def usable(stories: Sequence[Story], report: BankReport, kind: str) -> list[Story]:
    """The experiences whose text of one kind passed every check."""
    return [story for story in stories if kind in (report.ready.get(story.id) or [])]


def bank_status(path: str | Path, ledger: Mapping[str, Any] | None, cv_data: Mapping[str, Any] | None, *,
                tools: Iterable[str] = ()) -> dict[str, Any]:
    """Machine-readable state for doctor --json: exists, valid, counts and the problems."""
    bank_path = Path(path)
    status: dict[str, Any] = {"path": str(bank_path), "exists": bank_path.is_file(), "valid": False, "error": "",
                              "experiences": 0, "stories": 0, "sentences": 0, "traced": 0, "errors": 0, "confirm": 0}
    if not status["exists"]:
        status["error"] = "missing: guide stage 5b writes it; until then letters use the paragraph bank"
        return status
    if ledger is None:
        status["error"] = "the ledger (nachweise.yaml) is missing or not valid: the bank cannot be checked"
        return status
    try:
        stories = load_bank(bank_path)
    except BankError as error:
        status["error"] = str(error)[:600]
        return status
    report = check_bank(stories, ledger, cv_data, tools=tools)
    status.update({"valid": True, "experiences": len(stories),
                   "stories": sum("star" in (report.ready.get(story.id) or []) for story in stories),
                   "sentences": report.sentences, "traced": report.traced, "errors": len(report.errors),
                   "confirm": len(report.confirm)})
    if report.errors or report.confirm:
        status["error"] = "; ".join([*report.errors, *report.confirm])[:600]
    return status
