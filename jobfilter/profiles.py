"""Online profiles as sources (guide stage 1 and 2): LinkedIn, Xing and GitHub.

LinkedIn and Xing cannot be read without signing in, and this package never signs in or creates an account. The
person saves their own profile as PDF ("Mehr" / "More" -> "Als PDF speichern" / "Save to PDF" on LinkedIn; the PDF
export on Xing) and puts it into workspace/sources/. GitHub is read from its public REST API (public data only, no
key, about two requests).

Nothing a profile says goes into the CV by itself. ``compare`` sets the profile against the CV data and the ledger and
turns every difference into a question for the person (a station that is only in the profile, other dates or another
title, a skill or language only in the profile, a public repository that is not in the CV). ``ledger_row`` turns the
person's answer into a stage 2 ledger row with the profile as its source: "applied" or "yes" a T1 row, "basic" a T2
row (Grundkenntnisse), "no" nothing. A row the person confirmed only from a profile rests on the person's word and the
profile, never on a document.

The PDF text is read page by page with pypdf. Profile PDFs have two columns and change their layout from time to
time, so the reader anchors on date lines and keeps the lines around each one as the entry's text; matching then
looks for the CV's employer and title in that text instead of trusting the order of the lines.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .germantext import fold

KINDS = ("linkedin", "xing", "github")
SOURCE_NAMES = {"linkedin": "LinkedIn-Profil", "xing": "Xing-Profil", "github": "GitHub"}
URL_PATTERNS = {
    "linkedin": re.compile(r"^https://(?:[a-z]{2,3}\.)?linkedin\.com/in/[A-Za-z0-9%_-]{2,100}/?$"),
    "xing": re.compile(r"^https://(?:www\.)?xing\.com/profile/[A-Za-z0-9%_-]{2,100}/?(?:cv)?$"),
    "github": re.compile(r"^https://github\.com/[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/?$"),
}
SECTIONS = {
    "experience": ("experience", "berufserfahrung", "erfahrung", "work experience", "beruflicher werdegang"),
    "education": ("education", "ausbildung", "bildung", "bildungsweg", "studium"),
    "skills": ("top skills", "top-kenntnisse", "top kenntnisse", "kenntnisse", "skills", "fähigkeiten",
               "kenntnisse und fähigkeiten", "ich biete", "kenntnisse & fähigkeiten"),
    "languages": ("languages", "sprachen"),
    "certifications": ("certifications", "zertifikate", "zertifizierungen", "qualifikationen"),
    "summary": ("summary", "zusammenfassung", "über mich", "about", "info"),
    "contact": ("contact", "kontakt", "kontaktinformationen"),
    "other": ("honors-awards", "auszeichnungen", "publications", "publikationen", "interests", "interessen",
              "ich suche", "organisationen", "organizations", "volunteer experience", "ehrenamt"),
}
_MONTHS = {
    "jan": 1, "januar": 1, "january": 1, "feb": 2, "februar": 2, "february": 2, "mär": 3, "maer": 3, "mar": 3,
    "märz": 3, "maerz": 3, "march": 3, "apr": 4, "april": 4, "mai": 5, "may": 5, "jun": 6, "juni": 6, "june": 6,
    "jul": 7, "juli": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9, "okt": 10,
    "oct": 10, "oktober": 10, "october": 10, "nov": 11, "november": 11, "dez": 12, "dec": 12, "dezember": 12,
    "december": 12,
}
_WHEN = r"(?:(?:[A-Za-zÄÖÜäöü]{3,10}\.?\s+)?\d{4}|\d{1,2}/\d{4})"
_PRESENT = r"(?:present|heute|gegenwart|now|aktuell|bis heute)"
DATE_LINE = re.compile(rf"^\s*(?:seit\s+(?P<since>{_WHEN})|(?P<start>{_WHEN})\s*(?:[-–]|bis)\s*(?P<end>{_WHEN}|{_PRESENT}))"
                       rf"(?:\s*[·(].*)?\s*$", re.IGNORECASE)
# LinkedIn's education line: "Master of Arts - MA, Kulturgeschichte · (2023 - 2026)": the dates stand at its end.
INLINE_DATES = re.compile(rf"^(?P<text>.+?)\s*[·,]?\s*\((?P<start>{_WHEN})\s*[-–]\s*(?P<end>{_WHEN}|{_PRESENT})\)\s*$",
                          re.IGNORECASE)
_DURATION = re.compile(r"^\s*(?:\d+\s+(?:years?|jahre?n?|months?|monate?n?|mos?|yrs?)\s*)+$", re.IGNORECASE)
_FOOTER = re.compile(r"^\s*(?:page|seite)\s+\d+\s+(?:of|von)\s+\d+\s*$", re.IGNORECASE)
_LANGUAGE_LINE = re.compile(r"^\s*(?P<name>[A-Za-zÄÖÜäöüß-]{3,20})\s*(?:\((?P<level>[^)]{1,60})\))?\s*$")
_CEFR = re.compile(r"\b([ABC][12])\b")
LANGUAGE_NAMES = {
    "deutsch": "Deutsch", "german": "Deutsch", "englisch": "Englisch", "english": "Englisch", "französisch": "Französisch",
    "franzoesisch": "Französisch", "french": "Französisch", "spanisch": "Spanisch", "spanish": "Spanisch",
    "italienisch": "Italienisch", "italian": "Italienisch", "türkisch": "Türkisch", "tuerkisch": "Türkisch",
    "turkish": "Türkisch", "russisch": "Russisch", "russian": "Russisch", "polnisch": "Polnisch", "polish": "Polnisch",
    "arabisch": "Arabisch", "arabic": "Arabisch", "persisch": "Persisch", "persian": "Persisch", "farsi": "Persisch",
    "niederländisch": "Niederländisch", "dutch": "Niederländisch", "portugiesisch": "Portugiesisch",
    "portuguese": "Portugiesisch", "chinesisch": "Chinesisch", "chinese": "Chinesisch", "ukrainisch": "Ukrainisch",
    "ukrainian": "Ukrainisch", "rumänisch": "Rumänisch", "romanian": "Rumänisch", "griechisch": "Griechisch",
    "greek": "Griechisch", "kroatisch": "Kroatisch", "croatian": "Kroatisch", "serbisch": "Serbisch",
}


class ProfileError(ValueError):
    pass


# ------------------------------------------------------------------------------------------------- links

def check_link(kind: str, url: str) -> str:
    """The cleaned profile link, or ProfileError with what is wrong (an example of the right form)."""
    if kind not in KINDS:
        raise ProfileError(f"unknown profile {kind!r}: linkedin, xing or github")
    value = str(url or "").strip()
    if value and not value.startswith("http"):
        value = "https://" + value.removeprefix("//")
    value = value.replace("http://", "https://", 1).split("?", 1)[0].split("#", 1)[0]
    if not URL_PATTERNS[kind].match(value):
        example = {"linkedin": "https://www.linkedin.com/in/max-muster", "xing": "https://www.xing.com/profile/Max_Muster",
                   "github": "https://github.com/maxmuster"}[kind]
        raise ProfileError(f"this does not look like a {SOURCE_NAMES[kind]} link; it should look like {example}")
    return value.rstrip("/")


def github_user(url: str) -> str:
    return check_link("github", url).rsplit("/", 1)[-1]


# ------------------------------------------------------------------------------------------------- reading a PDF

@dataclass
class Entry:
    section: str
    dates: str
    start: str               # MM/YYYY or YYYY
    end: str                 # MM/YYYY, YYYY or "" for current
    current: bool
    lines: list[str] = field(default_factory=list)   # the lines around the date line, as written

    @property
    def text(self) -> str:
        return " ".join(self.lines)

    def as_dict(self) -> dict[str, Any]:
        return {"section": self.section, "dates": self.dates, "start": self.start, "end": self.end,
                "current": self.current, "lines": list(self.lines)}


def _when(value: str) -> str:
    value = value.strip().rstrip(".")
    if re.fullmatch(r"\d{1,2}/\d{4}", value):
        month, year = value.split("/")
        return f"{int(month):02d}/{year}"
    match = re.fullmatch(r"([A-Za-zÄÖÜäöü]{3,10})\.?\s+(\d{4})", value)
    if match:
        month = _MONTHS.get(match.group(1).casefold())
        return f"{month:02d}/{match.group(2)}" if month else match.group(2)
    return value if re.fullmatch(r"\d{4}", value) else ""


def _heading(line: str) -> str:
    folded = line.strip().casefold().rstrip(":")
    for name, words in SECTIONS.items():
        if folded in words:
            return name
    return ""


def pdf_text(path: str | Path) -> list[str]:
    """The text lines of a saved profile PDF, page by page, without page footers."""
    from pypdf import PdfReader
    try:
        reader = PdfReader(str(path))
    except Exception as error:  # pypdf raises many kinds for a broken file
        raise ProfileError(f"{path}: cannot be read as PDF ({error})") from error
    lines: list[str] = []
    for page in reader.pages:
        for line in (page.extract_text() or "").splitlines():
            line = " ".join(line.split())
            if line and not _FOOTER.match(line):
                lines.append(line)
    if not lines:
        raise ProfileError(f"{path}: the PDF has no text (a scan or a picture); ask the person to save the profile "
                           "again with the site's own PDF button")
    return lines


def parse_lines(lines: Sequence[str], kind: str) -> dict[str, Any]:
    """Sections, entries anchored on their date lines, skills and languages of a profile's text."""
    section = "head"
    sections: dict[str, list[str]] = {}
    for line in lines:
        name = _heading(line)
        if name:
            section = name
            continue
        sections.setdefault(section, []).append(line)
    entries: list[Entry] = []
    for name in ("experience", "education"):
        block = sections.get(name) or []
        anchors = [index for index, line in enumerate(block) if DATE_LINE.match(line) or INLINE_DATES.match(line)]
        for position, index in enumerate(anchors):
            match = DATE_LINE.match(block[index])
            inline = None if match else INLINE_DATES.match(block[index])
            match = match or inline
            since = match.groupdict().get("since")
            start = _when(since or match.group("start") or "")
            end_raw = "" if since else (match.group("end") or "")
            current = bool(since) or bool(re.fullmatch(_PRESENT, end_raw.strip(), re.IGNORECASE))
            end = "" if current else _when(end_raw)
            before_from = max(anchors[position - 1] + 1 if position else 0, index - 3)
            after_to = min(anchors[position + 1] - 2 if position + 1 < len(anchors) else len(block), index + 4)
            own = [inline.group("text").rstrip(" ·,")] if inline else []
            around = [line for line in block[before_from:index] + own + block[index + 1:max(after_to, index + 1)]
                      if not _DURATION.match(line)]
            dates = f"{match.group('start')} - {match.group('end')}" if inline else block[index]
            entries.append(Entry(name, dates, start, end, current, around))
    skills: list[str] = []
    for line in sections.get("skills") or []:
        for part in re.split(r"\s*[·•,;|]\s*", line):
            part = part.strip(" -")
            if 1 < len(part) <= 60 and part.casefold() not in {item.casefold() for item in skills}:
                skills.append(part)
    languages: list[dict[str, str]] = []
    for line in sections.get("languages") or []:
        match = _LANGUAGE_LINE.match(line)
        if not match:
            continue
        name = LANGUAGE_NAMES.get(fold(match.group("name")), LANGUAGE_NAMES.get(match.group("name").casefold(), ""))
        if name:
            languages.append({"language": name, "level": (match.group("level") or "").strip()})
    head = sections.get("head") or []
    return {"kind": kind, "name": head[0] if head else "", "headline": head[1] if len(head) > 1 else "",
            "entries": [entry.as_dict() for entry in entries], "skills": skills, "languages": languages,
            "certifications": list(sections.get("certifications") or []), "summary": " ".join(sections.get("summary") or [])}


def read_pdf(path: str | Path, kind: str) -> dict[str, Any]:
    if kind not in ("linkedin", "xing"):
        raise ProfileError("read-pdf is for linkedin or xing; GitHub is read with the github command")
    profile = parse_lines(pdf_text(path), kind)
    profile["file"] = Path(path).name
    return profile


# ------------------------------------------------------------------------------------------------- GitHub

API = "https://api.github.com"


def read_github(user: str, *, session=None, timeout: float = 20.0) -> dict[str, Any]:
    """The public profile and the person's own public repositories (forks left out). Two requests, no key."""
    import requests
    http = session or requests.Session()
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
               "User-Agent": "jobfilter-profiles"}
    try:
        account = http.get(f"{API}/users/{user}", headers=headers, timeout=timeout)
        repos = http.get(f"{API}/users/{user}/repos?type=owner&sort=pushed&per_page=100", headers=headers, timeout=timeout)
    except requests.RequestException as error:
        raise ProfileError(f"GitHub could not be reached: {error}") from error
    for response in (account, repos):
        if response.status_code != 200:
            raise ProfileError(f"GitHub answered HTTP {response.status_code} for {user}")
    return github_profile(account.json(), repos.json())


def github_profile(account: Mapping[str, Any], repos: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    own = []
    for repo in repos:
        if repo.get("fork") or repo.get("archived") and not repo.get("description"):
            continue
        own.append({"name": str(repo.get("name") or ""), "description": str(repo.get("description") or ""),
                    "language": str(repo.get("language") or ""), "topics": [str(item) for item in repo.get("topics") or []],
                    "url": str(repo.get("html_url") or ""), "pushed_at": str(repo.get("pushed_at") or "")[:10]})
    return {"kind": "github", "user": str(account.get("login") or ""), "name": str(account.get("name") or ""),
            "bio": str(account.get("bio") or ""), "blog": str(account.get("blog") or ""),
            "location": str(account.get("location") or ""), "repos": own}


# ------------------------------------------------------------------------------------------------- comparing

def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]", " ", fold(text)).replace("  ", " ").strip()


_LEGAL = re.compile(r"\b(?:g?gmbh|ag|kg|se|ug|e v|ev|mbh|co|inc|ltd|llc)\b")


def _name_in(name: str, text: str) -> bool:
    """An employer, school or title of the CV inside a profile entry's text (legal forms and case ignored)."""
    core = " ".join(_LEGAL.sub(" ", _norm(name)).split())
    return bool(core) and len(core) >= 3 and core in " ".join(_LEGAL.sub(" ", _norm(text)).split())


_GENERIC_TITLE_WORDS = {"ausbildung", "studium", "master", "bachelor", "abschluss", "weiterbildung", "schule",
                        "of", "arts", "science", "zum", "zur", "als", "und", "der", "die", "das"}


def _title_in(title: str, text: str) -> bool:
    """A CV title inside a profile entry: every meaningful word of it ("M.A. Kulturgeschichte" in "Master of Arts - MA,
    Kulturgeschichte"; "Ausbildung Gesundheits- und Krankenpflege" in "Gesundheits- und Krankenpflege")."""
    words = [word for word in _norm(title).split() if len(word) >= 4 and word not in _GENERIC_TITLE_WORDS]
    haystack = _norm(text)
    return _name_in(title, text) or (bool(words) and all(word in haystack for word in words))


class _Known:
    """What the person's facts already say: tools, words, word roots and compound parts (as the CV tailoring reads
    them), so "Grundpflege" is found in "Grund- und Behandlungspflege" and "Wundversorgung" in "versorgt Wunden"."""

    def __init__(self, text: str, tools: Iterable[str], *, whole_words: bool = False) -> None:
        from .requirements import BASE_NOUNS, expand_ellipsis
        from .germantext import clean, tokens
        from .tailoring import root
        expanded = expand_ellipsis(clean(text), set(BASE_NOUNS) | {t.stem for t in tokens(clean(text))})
        self.folded = fold(expanded)
        self.tools = {fold(tool) for tool in tools}
        self.roots = {root(token.folded) for token in tokens(expanded)}
        self.stems = {token.stem for token in tokens(expanded)}
        # Setup for anyone (2026-12-11): with whole_words a name is found only as whole words (or the parts of a
        # compound), never inside another word: "Word" is not in "Keyword-Recherche".
        self.whole_words = whole_words
        self.words = [token.folded for token in tokens(expanded)]

    def has(self, phrase: str) -> bool:
        from .germantext import clean, contains_phrase, split_compound, tokens
        from .tailoring import root
        folded = fold(phrase)
        if folded in self.tools:
            return True
        if self.whole_words:
            parts = [token.folded for token in tokens(clean(phrase))]
            if parts and contains_phrase(self.words, parts):
                return True
        elif folded in self.folded:
            return True
        words = [token for token in tokens(clean(phrase)) if len(token.folded) >= 4]
        if not words:
            return False

        def single(part: str) -> bool:
            return root(part) in self.roots or part in self.stems or (
                not self.whole_words and len(part) >= 5 and part in self.folded)

        def modifier(part: str) -> bool:
            # The first part of a compound may be the start of a word of the facts ("Ausstellungstexte" in "die Texte
            # für die Ausstellungstafeln"); the last part, and a name of one part, stay whole words ("Word" is never
            # found in "Keywords", "Excel" never in "Excellence").
            return single(part) or (self.whole_words and len(part) >= 5 and any(item.startswith(part) for item in self.words))

        def known(word: str) -> bool:
            if root(word) in self.roots or word in self.stems:
                return True
            parts = split_compound(word, self.stems | self.roots) or ()
            if len(parts) >= 2 and all(modifier(part) for part in parts[:-1]) and single(parts[-1]):
                return True
            for cut in range(3, len(word) - 3):  # two parts the facts show as words: "Wund|versorgung"
                left, right = word[:cut], word[cut:]
                for linker in ("", "s", "es", "n", "en"):
                    base = left[: len(left) - len(linker)] if linker and left.endswith(linker) else ("" if linker else left)
                    if len(base) >= 3 and modifier(base) and single(right):
                        return True
            return False
        return all(known(token.folded) for token in words)


def _year(value: str) -> str:
    match = re.search(r"\d{4}", str(value or ""))
    return match.group(0) if match else ""


def _same_date(cv: str, profile: str) -> bool:
    if not cv or not profile:
        return True  # nothing to compare
    if "/" in cv and "/" in profile:
        return cv == profile
    return _year(cv) == _year(profile)


def _station_dates(station: Mapping[str, Any]) -> str:
    start, end = str(station.get("start") or ""), str(station.get("end") or "")
    current = str(station.get("current")).lower() in ("true", "yes")
    return f"{start} – {'heute' if current else end}"


def compare(profiles: Sequence[Mapping[str, Any]], cv_data: Mapping[str, Any], *, known_tools: Iterable[str] = (),
            ledger_text: str = "") -> list[dict[str, Any]]:
    """Every difference between the profiles and the CV data as a question for the person, with the ledger row each
    answer would write. Plain words, an example answer, no file names."""
    questions: list[dict[str, Any]] = []
    work = list(cv_data.get("work") or [])
    education = list(cv_data.get("education") or [])
    stations = [("work", item) for item in work] + [("education", item) for item in education]
    skills = {fold(item) for item in cv_data.get("skills") or []} | {fold(item) for item in known_tools}
    languages = {fold(item.get("language") or ""): str(item.get("level") or "") for item in cv_data.get("languages") or []}
    folded_ledger = fold(ledger_text)
    facts = _Known(ledger_text + " " + " ".join(cv_data.get("skills") or []), known_tools)

    def ask(kind: str, source: str, text: str, options: list[str], example: str, row: dict | None, **extra) -> None:
        questions.append({"id": f"P{len(questions) + 1:02d}", "kind": kind, "source": source, "question": text,
                          "options": options, "example": example, "row": row, **extra})

    for profile in profiles:
        kind = str(profile.get("kind") or "")
        source = SOURCE_NAMES.get(kind, kind)
        where = f"{source} (PDF, {profile.get('file') or 'gespeichert'})" if kind in ("linkedin", "xing") else source
        for entry in profile.get("entries") or []:
            wanted = "work" if entry["section"] == "experience" else "education"
            # the same kind of station first; profiles list a vocational training under either section
            pool = [item for section, item in stations if section == wanted] + [item for section, item in stations if section != wanted]
            named = [item for item in pool if _name_in(item.get("employer") or item.get("school") or "", " ".join(entry["lines"]))]
            # two degrees at the same university: the one that starts in the same year
            matched = next((item for item in named if _year(str(item.get("start") or "")) == _year(entry["start"])),
                           named[0] if named else None)
            label = " / ".join(entry["lines"][:2]) or entry["dates"]
            if matched is None:
                ask("station", source,
                    f"Your {source} lists \"{label}\" ({entry['dates']}). It is not in your CV. Is this something that "
                    "belongs in your CV?",
                    ["Ja, das gehört in den Lebenslauf", "Nein, lieber weglassen", "Das stimmt so nicht"],
                    "Ja, das war ein Praktikum von drei Monaten.",
                    {"claim": f"Laut {source}: {label} ({entry['dates']}).", "station": "", "source": where,
                     "tier": "U", "needs": "station id and a statement in the person's words before it can be used"},
                    entry=entry)
                continue
            name = matched.get("employer") or matched.get("school") or ""
            if not (_same_date(str(matched.get("start") or ""), entry["start"])
                    and (entry["current"] == (str(matched.get("current")).lower() in ("true", "yes"))
                         or _same_date(str(matched.get("end") or ""), entry["end"]))):
                profile_dates = f"{entry['start']} – {'heute' if entry['current'] else entry['end']}"
                ask("dates", source,
                    f"For {name}, your CV says {_station_dates(matched)} and your {source} says {profile_dates}. "
                    "Which is right?",
                    [_station_dates(matched), profile_dates, "Etwas anderes"], _station_dates(matched), None,
                    station=matched.get("id") or "")
            title = str(matched.get("title") or matched.get("field") or matched.get("degree") or "")
            if title and not _title_in(title, " ".join(entry["lines"])):
                ask("title", source,
                    f"For {name}, your CV says \"{title}\" and your {source} says \"{label}\". Which title is on "
                    "your contract or reference?",
                    [title, "Der Titel im Profil", "Etwas anderes"], title, None, station=matched.get("id") or "")
        for skill in profile.get("skills") or []:
            if fold(skill) in skills or facts.has(skill):
                continue
            ask("skill", source,
                f"Your {source} lists \"{skill}\". How did you use it? Applied: in a job, an internship or a project. "
                "Basic: only learned it (course, self-study).",
                ["Angewandt", "Grundkenntnisse", "Nein"], "Grundkenntnisse, aus einem Online-Kurs.",
                {"claim": skill, "tools": [skill], "station": "", "source": where}, skill=skill)
        for item in profile.get("languages") or []:
            name = item["language"]
            level = item.get("level") or ""
            cv_level = languages.get(fold(name))
            cefr = _CEFR.search(level)
            if cv_level is None:
                ask("language", source,
                    f"Your {source} lists {name}{f' ({level})' if level else ''}. It is not in your CV. What is your "
                    f"level in {name}?", ["A1", "A2", "B1", "B2", "C1", "C2", "Muttersprache", "Nicht angeben"],
                    "B1", None, language=name)
            elif cefr and cv_level not in ("Muttersprache", cefr.group(1)):
                ask("language", source,
                    f"Your CV says {name} {cv_level} and your {source} says {level}. Which level is right?",
                    [cv_level, cefr.group(1), "Etwas anderes"], cv_level, None, language=name)
        for repo in profile.get("repos") or []:
            named = fold(repo["name"]) in folded_ledger or fold(repo["name"].replace("-", " ")) in folded_ledger
            if not named:
                tools = [repo["language"]] if repo.get("language") else []
                ask("repository", source,
                    f"Your public GitHub repository \"{repo['name']}\"{(' (' + repo['description'] + ')') if repo.get('description') else ''} "
                    "is not in your CV. Did you build it yourself, and should it be in your CV?",
                    ["Ja, selbst gebaut, in den Lebenslauf", "Ja, aber nicht in den Lebenslauf", "Nein, nicht von mir"],
                    "Ja, selbst gebaut, für mein Studium.",
                    {"claim": f"Veröffentlichte das Projekt {repo['name']} auf GitHub"
                              + (f" ({repo['description'].rstrip('.')})" if repo.get("description") else "") + ".",
                     "tools": [], "station": "", "source": f"GitHub, öffentliches Repository {repo['url'] or repo['name']}"},
                    repo=repo["name"], language=tools[0] if tools else "")
            for tool in [repo.get("language") or ""]:
                if tool and fold(tool) not in skills and not facts.has(tool) and not any(
                        question.get("skill") == tool for question in questions):
                    ask("skill", source,
                        f"Your GitHub repository \"{repo['name']}\" is written in {tool}. How did you use {tool}? "
                        "Applied: in a job, an internship or a project. Basic: only learned it.",
                        ["Angewandt", "Grundkenntnisse", "Nein"], "Angewandt, in diesem Projekt.",
                        {"claim": tool, "tools": [tool], "station": "",
                         "source": f"GitHub, öffentliches Repository {repo['url'] or repo['name']}"}, skill=tool)
    return questions


# ------------------------------------------------------------------------------------------------- answers

ANSWERS = {"applied": "T1", "basic": "T2", "yes": "T1", "no": ""}


def ledger_row(question: Mapping[str, Any], answer: str, *, evidence_id: str, station: str = "", statement: str = "",
               today: date | None = None) -> dict[str, Any] | None:
    """The stage 2 ledger row for the person's answer, or None when nothing is written ("no", or a question about
    dates, titles or languages, which Claude settles in the CV data and the ledger itself)."""
    if answer not in ANSWERS:
        raise ProfileError("answer must be applied, basic, yes or no")
    row = question.get("row")
    if not row or answer == "no":
        return None
    tier = ANSWERS[answer]
    when = (today or date.today()).isoformat()
    kind = question.get("kind")
    tools = list(row.get("tools") or [])
    if kind == "skill":
        claim = (f"Grundkenntnisse in {row['claim']}." if tier == "T2"
                 else statement or f"Setzt {row['claim']} ein.")
        if tier == "T1" and not statement:
            raise ProfileError("an applied skill needs --statement: where and how the person used it, in their words")
    elif kind == "station":
        if not statement or not station:
            raise ProfileError("a station from a profile needs --station and --statement in the person's words")
        claim = statement
    else:
        claim = statement or str(row["claim"])
    source = f"{row['source']}; Auskunft der Person, {when}"
    return {"evidence_id": evidence_id, "station": station or str(row.get("station") or ""), "claim": claim,
            "tier": tier, "tools": tools, "numbers": [], "source": source, "source_file": str(row["source"]),
            "audit_status": "VERIFIED", "confirmed_by_person": when, "basis": "person and profile, no document"}


def load(path: str | Path) -> Any:
    target = Path(path)
    if not target.is_file():
        return None
    text = target.read_text(encoding="utf-8")
    if target.suffix == ".json":
        return json.loads(text)
    import yaml
    return yaml.safe_load(text)
