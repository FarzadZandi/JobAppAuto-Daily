"""The cheap check before any letter (Track B, HQ 2026-12-12): one Claude Haiku request per job.

In: the ad's tasks and requirements and a profile summary of at most 200 words, built from her files without a model.
Out (HQ 14 Dec afternoon): {"hard_stop": true|false, "which": the hard reason, "requirements": the 5 main
requirements}. Only a hard reason stops a job: a required qualification, licence or protected profession she does not
have and cannot replace, a language level above hers that the ad requires, or a wish of hers the ad breaks (travel,
field sales, level). General fit is never judged here; it is the chance. A stopped job is listed under "Not for you
today" with the reason and "Apply anyway". Tokens: out/check_usage.jsonl.

Her My search settings decide first, without a model (jobfilter.mysearch.rule): a CV version she switched off, an
employer she skips, a field she avoids, a staffing agency when she wants none, a job above her level when no station of
hers shows that level. Nothing about one person is written here; the profile summary is built from her current files
and settings on every run, and a verdict is made again when a setting changed (HQ 2026-12-13).
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import yaml

# HQ 14 Dec afternoon (Farzad's priority A): the check answers only whether a HARD reason stops the job. It never
# judges general fit: "weak match" or "experience lies elsewhere" lowers the chance and is shown, it never stops a job.
SCHEMA = {
    "type": "object",
    "properties": {
        "hard_stop": {"type": "boolean"},
        "which": {"type": "string"},
        "which_en": {"type": "string"},
        "quote": {"type": "string"},
        "requirements": {"type": "array", "items": {"type": "string"}, "maxItems": 5},
    },
    "required": ["hard_stop", "which", "which_en", "quote", "requirements"],
}
# hard-stop-2 (HQ Monday test 14 Dec): the stop must quote the ad word for word and the quote is checked in code;
# her stations' work and her degrees are in the summary; D1 (her degree for a kaufmännische Ausbildung); D2.
RULES_VERSION = "hard-stop-2"   # part of a verdict's key: verdicts made under the old fit rules are made again
SYSTEM = ("Du prüfst für eine Bewerberin nur, ob ein harter Ausschlussgrund vorliegt. Du beurteilst nie, wie gut die "
          "Stelle allgemein passt. Antworte nur mit dem verlangten JSON, kurz und sachlich.")



def _yaml(path: Path) -> dict:
    try:
        return yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        return {}


# The writer's knock-outs, read without a model (HQ 2026-12-13: six Sonnet sessions stopped for travel and for
# "verhandlungssichere Deutschkenntnisse" after Haiku had passed them). A requirement marked as a plus never counts.
TRAVEL_DEMAND = re.compile(r"reisebereitschaft|reisetaetigkeit|reiseanteil|willingness to travel|willing to travel|"
                           r"travel(?:ling)? (?:is )?(?:required|expected)|regelmaessig\w* (?:\w+ )?reisen|dienstreisen|"
                           r"geschaeftsreisen|business travel|reisen zu (?:unseren |den )?kunden")
LEVELS = ("a1", "a2", "b1", "b2", "c1", "c2")
GERMAN_DEMAND = (
    ("c2", re.compile(r"deutsch\w* (?:als |auf )?muttersprach\w*|muttersprach\w* deutsch\w*|deutsche muttersprache|"
                      r"native (?:german|speaker of german)|german native")),
    ("c1", re.compile(r"verhandlungssicher\w* deutsch|deutsch\w*[^.;:|\n]{0,40}verhandlungssicher|"
                      r"deutsch\w*[^.;:|\n]{0,25}\bc1\b|\bc1\b[^.;:|\n]{0,25}deutsch|perfekt\w* deutsch|"
                      r"deutsch\w*[^.;:|\n]{0,15}\bc2\b|\bc2\b[^.;:|\n]{0,15}deutsch")),
)
ENGLISH_DEMAND = (("c2", re.compile(r"englisch\w* (?:als |auf )?muttersprach\w*|muttersprach\w* englisch|"
                                    r"native english|english native|native speaker of english")),)


def _level(value: object) -> int:
    found = re.search(r"\b([abc][12])\b", str(value or "").casefold())
    if found:
        return LEVELS.index(found.group(1))
    return 6 if re.search(r"muttersprach|native", str(value or ""), re.I) else -1


NEXT_REQUIREMENT = re.compile(r"\s(?:jede weitere|weitere\w*|bereitschaft|erfahrung\w*|\w*kenntnisse|sehr gute\w*|"
                              r"gute\w*|abgeschlossene\w*|fuehrerschein|idealerweise|wir bieten|ihre aufgaben|"
                              r"teamfaehigkeit|selbststaendig\w*|hohe\w*|ausgepraegte\w*)\b")


def _demanded(text: str, match: re.Match) -> bool:
    """A requirement, not a plus: the requirement it stands in does not call it an advantage. The window ends at the
    marks and also at the end of a neighbour's "von Vorteil" before it and at the start of the next requirement after
    it (HQ Monday test, item 4b: in flattened ad text the neighbour's plus was read as this requirement's)."""
    from .fitgate import NICE
    marks = ".;\n\u2022|"
    start = max([text.rfind(mark, 0, match.start()) for mark in marks] + [match.start() - 80, 0])
    before = list(NICE.finditer(text, start, match.start()))
    if before:
        start = before[-1].end()
    ends = [index for index in (text.find(mark, match.end()) for mark in marks) if index >= 0]
    end = min(ends + [match.end() + 80, len(text)])
    following = NEXT_REQUIREMENT.search(text, match.end(), end)
    if following:
        end = following.start()
    heading = NICE_INTRO.search(text, match.end(), end)   # "Nice to have: ..." after it is about what follows
    if heading:
        end = heading.start()
    return not NICE.search(text[start:end])


TRAVEL_TASK = re.compile(r"(?:organisier|plan|buch|koordinier|vorbereit|abrechn)\w*\W+(?:\w+\W+){0,2}$|"
                         r"^\W*(?:\w+\W+){0,2}(?:organisier|plan|buch|koordinier|vorbereit|abrechn)\w*")
OTHER_LANGUAGES = {"franzoesisch": ("french", "fr"), "spanisch": ("spanish", "es"), "italienisch": ("italian", "it"),
                   "polnisch": ("polish", "pl"), "niederlaendisch": ("dutch", "nl"), "tuerkisch": ("turkish", "tr"),
                   "russisch": ("russian", "ru"), "chinesisch": ("chinese", "zh"), "japanisch": ("japanese", "ja"),
                   "tschechisch": ("czech", "cs"), "portugiesisch": ("portuguese", "pt"), "arabisch": ("arabic", "ar"),
                   "rumaenisch": ("romanian", "ro"), "ungarisch": ("hungarian", "hu"), "schwedisch": ("swedish", "sv"),
                   "daenisch": ("danish", "da")}
LANGUAGE_REQUIRED = r"(?:verhandlungssicher|fliessend|sehr gut\w*|gut\w*|zwingend|erforderlich|vorausgesetzt|" \
                    r"muttersprach\w*|\b[bc][12]\b|fluent|required|business)"
GERMAN_EN = re.compile(r"german\W{0,3}\(?\s*(c1|c2)\b|german[^.;|\n]{0,20}\b(c1|c2)\b|fluent (?:in )?german|"
                       r"native (?:level )?german")
OCCASIONAL = re.compile(r"gelegentlich\w*\s+(?:\w+\s+){0,2}(?:kundenbesuch|kundentermin|reise|dienstreise|"
                        r"aussentermin)\w*|kundenbesuche?\b|kundentermin\w* vor ort|aussentermin\w*|"
                        r"(?:ausgewaehlt\w*|einzeln\w*|wenige\w*) (?:veranstaltungen|events|messen|messetag\w*)|"
                        r"(?:veranstaltungen|events|messen)[^.;|\n]{0,40}reisebereit\w*|reisebereit\w*[^.;|\n]{0,40}"
                        r"(?:veranstaltungen|events|messen)|max\.? ?\d ?x? ?(?:pro |im )?jahr|vor ort (?:bei|beim) "
                        r"(?:unseren |den |ihren )?kunden|persoenlich vor ort")


def her_languages(config) -> set[str]:
    """Folded names of every language in her files (CV data and profile)."""
    from .keywords import fold
    names = set()
    for item in (_yaml(Path(config.cv_data_path)).get("languages") or []):
        if isinstance(item, Mapping):
            names.add(fold(item.get("language") or item.get("name") or ""))
    profile = _yaml(Path(config.applicant_profile_path))
    if profile.get("german_level"):
        names.add("deutsch")
    if profile.get("english_level"):
        names.add("englisch")
    return {name for name in names if name}


def occasional_travel(config) -> bool | None:
    """D2 (Farzad, 14 Dec 23:20): her answer to "does 'keine Reisetätigkeit' also exclude occasional customer visits
    or a few event days?": True (fine), False (excluded) or None (not answered yet)."""
    try:
        from .enrichment import occasional_travel_answer
        return occasional_travel_answer(Path(config.job_documents_dir))
    except Exception:  # noqa: BLE001 - no answer
        return None


NICE_INTRO = re.compile(r"(?:idealerweise|wuenschenswert|von vorteil|nice to have|ideally|optional|pluspunkte?|"
                        r"bonus|gerne auch|waere schoen)[^:.;|\n]{0,60}:")
SECTION_END = re.compile(r"wir bieten|was wir bieten|das bieten wir|benefits|unser angebot|deine vorteile|"
                         r"ihre vorteile|what we offer|good reasons|kontakt|ansprechpartner|zusaetzlich erwartet|"
                         r"das bringst du mit|das bringen sie mit|ihr profil|dein profil|anforderungen|your profile|"
                         r"requirements|must have|was sie mitbringen|was du mitbringst")


def nice_spans(text: str) -> list[tuple[int, int]]:
    """The parts of a folded ad that a heading calls ideal ("Idealerweise bringst Du Folgendes mit:", "Nice to
    have:"), each up to the next section heading (codex review 3, job with an "Idealerweise" section)."""
    spans = []
    for intro in NICE_INTRO.finditer(text):
        end = SECTION_END.search(text, intro.end())
        spans.append((intro.start(), end.start() if end else len(text)))
    return spans


def in_nice_section(text: str, at: int) -> bool:
    return any(start <= at < end for start, end in nice_spans(text))


def _degrees(config) -> list[str]:
    try:
        from .reqtable import degrees_of
        return degrees_of(config)
    except Exception:  # noqa: BLE001 - unknown: every alternative counts
        return []


def knockout_rule(config, ad: str) -> str:
    """A knock-out the ad states and her profile answers, without a model; "" when none applies: travel she excluded,
    a German or English level above hers. One that stands only in a section the ad calls ideal is no stop:
    "review: ..." (HQ 15 Dec, item 10: visible, waits for her)."""
    from .keywords import fold
    full = fold(ad)
    must = full
    for start, end in reversed(nice_spans(full)):
        must = must[:start] + " " * (end - start) + must[end:]
    found = _knockout(config, must)
    if found:
        return found
    soft = _knockout(config, full)
    return f"review: {soft} (in a part the ad calls ideal)" if soft else ""


def _knockout(config, ad: str) -> str:
    from .fitgate import NO_TRAVEL_AT_ALL, OFFICE_SIGNALS, says_no_travel
    from .keywords import fold
    profile = _yaml(Path(config.applicant_profile_path))
    text = fold(ad)
    travel = str(getattr(config, "travel", "") or "")
    no_travel = travel == "none" or (travel not in {"some", "any"} and says_no_travel(profile.get("travel_willingness")))
    if no_travel and not NO_TRAVEL_AT_ALL.search(text) and not OFFICE_SIGNALS.search(text):
        for match in TRAVEL_DEMAND.finditer(text):
            # "Geschäftsreisen organisieren" is a task, not travel (HQ Monday test, item 4a).
            if TRAVEL_TASK.search(text[max(0, match.start() - 40):match.start()]) or \
                    TRAVEL_TASK.search(text[match.end():match.end() + 40]):
                continue
            if _demanded(text, match):
                return f"knock-out: the ad asks for travel (\u201e{match.group(0)}\u201c); her profile excludes travel"
    if no_travel and not NO_TRAVEL_AT_ALL.search(text):
        occasional = OCCASIONAL.search(text)
        if occasional and occasional_travel(config) is not True:
            answer = occasional_travel(config)
            return ("travel: occasional customer visits or event days (\u201e" + occasional.group(0) + "\u201c); " +
                    ("she excludes these too" if answer is False else
                     "she has not said yet whether occasional visits are fine (profile question)"))
    german = _level(profile.get("german_level"))
    found = GERMAN_EN.search(text)   # "German (C1)" written in English (HQ Monday test, item 4c)
    if found and german >= 0 and _demanded(text, found):
        wanted = next((value for value in found.groups() if value), "c1")
        if LEVELS.index(wanted) > german:
            return (f"knock-out: the ad asks for German {wanted.upper()} (\u201e{found.group(0)}\u201c); her profile "
                    f"says {str(profile.get('german_level')).strip()}")
    mine = her_languages(config)
    for name, (english, _) in OTHER_LANGUAGES.items():
        if name in mine or english in mine:
            continue
        for match in re.finditer(rf"\b(?:{name}|{english})\w*", text):
            window = text[max(0, match.start() - 60):match.end() + 60]
            if re.search(LANGUAGE_REQUIRED, window) and _demanded(text, match):
                return (f"knock-out: the ad requires {name.capitalize()} (\u201e{window.strip()[:80]}\u201c); "
                        "her files name no such language")
    for language, field, demands in (("German", "german_level", GERMAN_DEMAND), ("English", "english_level", ENGLISH_DEMAND)):
        hers = _level(profile.get(field))
        if hers < 0:
            continue
        for level, pattern in demands:
            match = pattern.search(text)
            if match and LEVELS.index(level) > hers and _demanded(text, match):
                return (f"knock-out: the ad asks for {language} {level.upper()} (\u201e{match.group(0)}\u201c); "
                        f"her profile says {str(profile.get(field)).strip()}")
    return ""


def verdict_key(ad: str, title: str, employer: str, summary: str) -> str:
    import hashlib
    return hashlib.sha256(json.dumps([ad, title, employer, summary, RULES_VERSION], ensure_ascii=False)
                          .encode("utf-8")).hexdigest()[:16]


def _json_file(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def profile_summary(config) -> str:
    """At most 200 words about her, from her own files only."""
    docs = Path(config.job_documents_dir)
    profile = _yaml(Path(config.applicant_profile_path))
    cv = _yaml(Path(config.cv_data_path))
    parts = []
    stations = []
    for item in cv.get("work") or []:
        years = f"{str(item.get('start') or '')[:4]}–{'heute' if item.get('current') else str(item.get('end') or '')[:4]}"
        # Her work in a few words per bullet (HQ Monday test, item 1: "no marketing experience" for a co-founder in
        # digital marketing, because the check saw only titles).
        work = "; ".join(" ".join(str(line).split()[:7]) for line in (item.get("description") or [])[:6])
        stations.append(f"{item.get('title')} bei {item.get('employer') or ''} ({years})" + (f": {work}" if work else ""))
    if stations:
        parts.append("Stationen: " + " | ".join(stations) + ".")
    degrees = [f"{item.get('degree')} {item.get('field') or ''}".strip() for item in cv.get("education") or []]
    if degrees:
        parts.append("Abschlüsse: " + "; ".join(degrees) + ".")
    skills = [str(item.get("name") if isinstance(item, Mapping) else item) for item in cv.get("skills") or []][:15]
    if skills:
        parts.append("Kenntnisse: " + ", ".join(skills) + ".")
    parts.append(f"Sprachen: Deutsch {profile.get('german_level') or '?'}, Englisch {profile.get('english_level') or '?'}.")
    travel = str(profile.get("travel_willingness") or "")
    parts.append(f"Reisebereitschaft: {travel or 'keine Angabe'}. Führerschein: {profile.get('driving_licence') or 'keine Angabe'}.")
    parts.append(f"Wohnort: {profile.get('city') or '?'}; Umzug: {profile.get('relocation') or 'keine Angabe'}.")
    from .mysearch import summary_lines
    parts += summary_lines(config)
    facts = _yaml(docs / "nachweise.yaml").get("entries") or []
    confirmed = [str(item.get("statement") or "") for item in facts if item.get("confirmed") and item.get("tier") == "T1"]
    words = " ".join(parts).split()
    for statement in confirmed:
        if len(words) + len(statement.split()) > 300:
            break
        words += statement.split()
    return " ".join(words[:320])


def rule_skip(config, title: str, employer: str, ad: str, family: str, cv: Mapping[str, Any]) -> str:
    """Her settings that leave a job out without a model; "" when none does."""
    from .mysearch import rule
    stations = " ".join(f"{item.get('title') or ''}" for item in cv.get("work") or [])
    return rule(config, title, employer, ad, family, stations)


FIT_AD_CHARS = 2500   # HQ 14 Dec: the check gets the ad's tasks and requirements only (it got up to 6,000 characters)


def fit_ad(ad: str, limit: int = FIT_AD_CHARS) -> str:
    """The tasks and requirements of the ad, at most ``limit`` characters; an ad without those headings is cut."""
    from .requirements import sections
    try:
        found, mode = sections(ad)
    except Exception:  # noqa: BLE001 - the plain text is the fallback
        found, mode = {}, "flat"
    parts = [f"{head}:\n" + "\n".join(f"- {item}" for item in found[name])
             for name, head in (("tasks", "Aufgaben"), ("must", "Anforderungen"), ("nice", "Wünschenswert"))
             if found.get(name)]
    if mode != "sections" or not (found.get("tasks") or found.get("must")):
        return str(ad or "")[:limit]
    return "\n\n".join(parts)[:limit]


OFFERS_REMOTE = re.compile(r"\bremote|home[\s\u00ad-]?office|mobile[sn]? arbeiten|telearbeit|deutschlandweit|bundesweit", re.I)


def distance_rule(config, location: str, ad: str = "") -> str:
    """A job farther than her searches reach (her town and radius, the larger towns with 25 km each), unless it is
    remote and she works remote; "" when it is near or the place is unknown."""
    try:
        from .geography import enrich_location
        from .mysearch import read_urls, _urls_path
        from .searchlist import TOWN_RADIUS, distance, towns_near, where_is
        urls = read_urls(_urls_path(config))
        town, radius = urls.get("city") or str(getattr(config, "home_city", "") or ""), int(urls.get("radius") or 0)
        home = where_is(town)
        if not home or not radius or not location:
            return ""
        reach = max([radius] + [distance(home, where_is(name)) + TOWN_RADIUS for name in towns_near(home, radius, own=town)])
        # Her own number of kilometres when config.yaml has it (chance_weights: {onsite_km: 80}): the Jobsuche only
        # offers steps (100), so a search reaches farther than she said.
        own = (getattr(config, "chance_weights", None) or {}).get("onsite_km")
        reach = min(reach, float(own)) if own else reach
        km = enrich_location(str(location), home).distance_from_home_km
    except Exception:  # noqa: BLE001 - no rule without the place list
        return ""
    if km is None or km <= reach + 10:
        return ""
    # Her yes to remote work lets a far job pass only when its ad offers it (fix of 2026-12-17: before, every far job
    # passed as soon as remote was on).
    if (str(getattr(config, "remote", "") or "") == "yes" or urls.get("remote")) and (not ad or OFFERS_REMOTE.search(ad)):
        return ""
    return f"{int(km)} km from {town}, farther than your searches reach ({int(reach)} km)"


def prompt(ad: str, title: str, employer: str, summary: str) -> str:
    return (f"Stelle: {title} bei {employer}\n\nAnzeige (Aufgaben und Anforderungen):\n{fit_ad(ad)}\n\n"
            f"Bewerberin (nur diese Angaben zählen):\n{summary}\n\n"
            "Aufgabe: hard_stop = true NUR, wenn die Anzeige etwas ausdrücklich als Voraussetzung VERLANGT, das sie "
            "nicht hat und nicht ersetzen kann: (1) eine bestimmte Qualifikation, Zulassung, einen Führerschein oder "
            "einen geschützten Beruf (z. B. examinierte Pflegefachkraft, Steuerberater, Elektroniker mit Abschluss); "
            "ihr Studium erfüllt eine verlangte kaufmännische Ausbildung, außer die Anzeige nennt einen bestimmten "
            "Ausbildungsberuf UND Berufserfahrung in dessen Fachgebiet (z. B. Bankkaufmann mit Erfahrung im "
            "Kreditgeschäft); (2) ein Sprachniveau über ihrem oder eine Sprache, die sie gar nicht hat "
            "(\"verhandlungssicheres\" oder C1-Deutsch bei Deutsch B2); (3) etwas, das ihren Einstellungen "
            "widerspricht: Reisen, die sie ausschließt, Außendienst, den sie ausschließt, eine Führungs- oder "
            "Senior-Ebene über ihrer; (4) mehrjährige Berufserfahrung in einem bestimmten Fachgebiet, in dem sie nach "
            "ihren Stationen nie gearbeitet hat (z. B. Personaldienstleistung, Kreditorenbuchhaltung, Zerspanung), "
            "wenn die Anzeige sie ausdrücklich verlangt und keine Quereinsteiger einlädt. Sonst hard_stop = false. "
            "Nie ein Ausschlussgrund: kürzere Berufserfahrung als verlangt, eine andere Branche bei passender "
            "Tätigkeit, ein anderer Schwerpunkt, alles mit \"Wünschenswert\", \"von Vorteil\", \"idealerweise\", "
            "\"gerne\" oder einer und/oder-Alternative, die sie erfüllt. Lies ihre Stationen genau: Marketing, "
            "Content, CMS, SEO, Vertrieb, Kundenbetreuung und ihre Abschlüsse stehen dort. quote: die verlangende "
            "Anforderung der Anzeige WORTGETREU (sonst \"\"). which: der harte Grund in einem Satz (Anforderung und "
            "was ihr Profil sagt), sonst \"\"; which_en: dasselbe auf Englisch. requirements: die 5 wichtigsten "
            "Anforderungen der Anzeige in den Worten der Anzeige.")


ALTERNATIVE = re.compile(r"\boder\b|und/oder|bzw\.?|alternativ|vergleichbar\w*|quereinsteig\w*|ähnlich\w*|aehnlich\w*")
TRADE = re.compile(r"bankkauf|bank\w* ausbildung|speditionskauf|spedition|zoll|arbeitsschutz|kaelte|kälte|elektro|"
                   r"steuerfach|versicherungskauf|immobilienkauf|industriemechan|zerspan|mechatron|schreiner|tischler|"
                   r"pflegefach|medizinische\w* fachangestellt|verwaltungsfach|notarfach|rechtsanwaltsfach|buchhalt|kreditoren|"
                   r"debitoren|lohnabrechnung|werkzeugmechan|maschinenbau|techniker", re.I)
AUSBILDUNG = re.compile(r"ausbildung|berufsausbildung|kauffrau|kaufmann|kaufleute|abschluss", re.I)


OPEN_ALTERNATIVE = re.compile(r"vergleichbar\w*|quereinsteig\w*|ähnlich\w*|aehnlich\w*|alternativ\w*|kaufm\w*|"
                              r"studium|hochschul\w*|berufserfahrung")


def _alternative_open(tail: str, degrees: Sequence[str] | None) -> bool:
    """An alternative she could meet: not an "oder" between trades only (Zerspanungsmechaniker oder
    Industriemechaniker), and not a subject of study none of her degrees has (Maschinenbau ... oder vergleichbar)
    when her degrees are known (HQ 15 Dec, item 7 on the cheap check too)."""
    if TRADE.search(tail) and not OPEN_ALTERNATIVE.search(tail):
        return False
    if degrees:
        from .reqtable import subject_match
        if re.search(r"studium|hochschulabschluss|bachelor|master|degree", tail):
            return subject_match(tail, degrees) is not False  # an unknown subject needs review, not rejection
        from .reqtable import _subjects
        return bool(_subjects(tail) & {group for degree in degrees for group in _subjects(degree)}) or not _subjects(tail)
    return True


def quote_holds(ad: str, quote: str, which: str = "", degrees: Sequence[str] | None = None) -> tuple[bool, str]:
    """HQ Monday test, item 1: a hard stop holds only when its quote stands in the ad word for word (spacing and case
    aside), in the requirements and not among the pluses, not in a sentence with idealerweise, von Vorteil,
    wünschenswert or gerne, and not as an oder-alternative; a kaufmännische Ausbildung is met by her degree unless the
    ad names a specific trade plus experience in its field (D1). Returns (holds, why not)."""
    from .fitgate import NICE
    from .keywords import fold
    flat_ad, flat_quote = " ".join(fold(ad).split()), " ".join(fold(quote).split()).strip(" .\"'„“")
    if len(flat_quote) < 6:
        return False, "the check quoted no requirement of the ad"
    if flat_quote not in flat_ad:
        # The same words in the same order with other punctuation between them (a comma the model left out, "werbe,-"
        # for "werbe-,") are the same passage: take the ad's own wording of it.
        words = re.findall(r"\w+", flat_quote)
        found = re.search(r"\W+".join(map(re.escape, words)), flat_ad) if len(words) >= 2 else None
        if found:
            flat_quote = found.group(0)
    if flat_quote not in flat_ad:
        # HQ 15 Dec, item 10 (review 3, P0-6): the quote must be a contiguous passage of the ad; scattered words
        # are not a quote.
        return False, f"the quoted requirement is not a passage of the ad: \u201e{quote[:80]}\u201c"
    at = flat_ad.find(flat_quote) if flat_quote in flat_ad else -1
    sentence = tail = flat_quote
    if at >= 0:
        if in_nice_section(flat_ad, at):
            return False, f"the requirement stands in a part the ad calls ideal: \u201e{quote[:80]}\u201c"
        # In flattened text a sentence can run over many requirements: at most 100 characters before the quote
        start = max([flat_ad.rfind(mark, 0, at) for mark in (". ", "; ", " - ", "•", "|")] + [at - 100, 0])
        ends = [index for index in (flat_ad.find(mark, at + len(flat_quote)) for mark in (". ", "; ", "•", "|"))
                if index >= 0]
        end = min(ends + [at + len(flat_quote) + 60, len(flat_ad)])
        # a heading after the requirement ("Nice to have: ...") is about what follows it
        heading = NICE_INTRO.search(flat_ad, at + len(flat_quote), end)
        if heading:
            end = heading.start()
        # "Idealerweise ..." right after the quote starts the next requirement (it is that one's plus)
        starts_next = re.match(r"\W*(?:idealerweise|ideally|gerne|optional|wuenschenswert)\b", flat_ad[at + len(flat_quote):end])
        if starts_next:
            end = at + len(flat_quote)
        sentence = flat_ad[start:end]
        tail = flat_ad[at:end]   # an "oder" before the quote belongs to the requirement before it
    if NICE.search(sentence):
        return False, f"the requirement is a plus, not a must: \u201e{quote[:80]}\u201c"
    try:
        from .requirements import sections
        found, mode = sections(ad)
        if mode == "sections" and any(flat_quote[:40] in " ".join(fold(item).split()) for item in found.get("nice") or []):
            return False, f"the requirement stands among the pluses: \u201e{quote[:80]}\u201c"
    except Exception:  # noqa: BLE001 - no sections: the sentence decides
        pass
    language_stop = re.search(r"sprach|deutsch|englisch|german|english|niveau|level|reise|travel|aussendienst|"
                              r"außendienst", fold(which + " " + quote))
    if ALTERNATIVE.search(tail) and not language_stop and _alternative_open(tail, degrees):
        return False, f"the ad offers an alternative: \u201e{quote[:80]}\u201c"
    commercial = re.search(r"kaufm|kauffrau|kaufleute|buerokauf|industriekauf|bueromanagement", sentence)
    if commercial and AUSBILDUNG.search(sentence) and not language_stop:
        if not (TRADE.search(sentence) and re.search(r"erfahrung", sentence)):
            return False, "her degree meets a kaufmännische Ausbildung (Farzad's decision D1)"
    return True, ""


def remember_knockout(folder: Path, config, reason: str) -> dict[str, Any]:
    """The writer stopped this job as a knock-out: kept as the job's verdict under the same key as the cheap check, so
    the job is "Not for you today" at 0 tokens until the ad or her profile changes."""
    from .agentwriter import ad_text, write_json
    folder = Path(folder)
    manifest = json.loads((folder / "application.json").read_text(encoding="utf-8-sig"))
    text, _ = ad_text(folder)
    why = " ".join(str(reason or "the ad requires something she does not have").split())[:300]
    verdict = {"fit": False, "skip": True, "reason": f"knock-out (writer): {why}", "knockout": why, "requirements": [],
               "by": "writer", "tokens": 0, "key": verdict_key(text, str(manifest.get("title") or ""),
                                                             str(manifest.get("employer") or ""), profile_summary(config)),
               "time": time.strftime("%Y-%m-%dT%H:%M:%S")}
    from .mysearch import fingerprint
    verdict["settings"] = fingerprint(config)
    write_json(folder / "fit_check.json", verdict)
    return verdict


def check(folder: Path, config, *, runner: Callable[..., Any] | None = None, ask=None) -> dict[str, Any]:
    """The verdict for one package, saved as fit_check.json in the package and logged with its tokens."""
    from .agentwriter import ad_text, employer_words, write_json
    folder = Path(folder)
    manifest = json.loads((folder / "application.json").read_text(encoding="utf-8-sig"))
    application_id = str(manifest.get("application_id") or folder.name.split("_")[0])
    title, employer = str(manifest.get("title") or ""), str(manifest.get("employer") or "")
    cv = _yaml(Path(config.cv_data_path))
    started = time.perf_counter()
    from .mysearch import fingerprint
    settings = fingerprint(config)
    text, _ = ad_text(folder)
    summary = profile_summary(config)
    # Never check a job twice (HQ 2026-12-13: a changed daily_min_chance made all 43 verdicts look stale): the
    # verdict is kept while the ad, the job and her profile summary (her files and the settings it names) stay the same.
    key = verdict_key(text, title, employer, summary)
    knock = knockout_rule(config, text)
    soft = knock if knock.startswith("review:") else ""
    reason = rule_skip(config, title, employer, text, str(manifest.get("primary_cv_family") or ""), cv) \
        or ("" if soft else knock) or distance_rule(config, str(manifest.get("location") or ""), text)
    earlier = _json_file(folder / "fit_check.json")
    same = earlier.get("key") == key or (not earlier.get("key") and earlier.get("settings") == settings)
    if reason:
        verdict = {"fit": False, "reason": reason, "requirements": [], "knockout": reason if reason.startswith("knock-out")
                   else "", "by": "rule", "tokens": 0, "decision": "stop"}
        if reason.startswith("knock-out"):
            verdict["reason"] = reason
    elif soft:
        verdict = {"fit": True, "reason": soft, "requirements": [], "knockout": "", "by": "rule", "tokens": 0,
                   "overruled": soft[len("review: "):], "decision": "review"}
    elif earlier.get("by") in {"haiku", "writer"} and same:
        verdict = {**earlier, "tokens": 0, "reused": True}
        if earlier.get("decision") == "review" and earlier.get("quote") and earlier.get("overruled"):
            # The quote check is the app's own and may have changed since (no model): checked again on reuse.
            claimed = str(earlier.get("claimed") or earlier.get("quote"))
            held, why_not = quote_holds(text, str(earlier["quote"]), claimed, _degrees(config))
            if held:
                verdict.update(knockout=claimed, reason="hard stop: " + claimed, overruled="", decision="stop")
            else:
                verdict["overruled"] = why_not
    else:
        if employer_words(text) < 60:
            verdict = {"fit": True, "reason": "the ad text could not be read; checked when she pastes it",
                       "requirements": [], "knockout": "", "by": "none", "tokens": 0}
        else:
            from .claude_writer import ask_claude
            ask = ask or ask_claude
            kwargs = {"runner": runner} if runner else {}
            answer, record = ask(prompt(text, title, employer, summary), model=str(getattr(config, "claude_model", "") or "haiku"),
                                 purpose="fitcheck", schema=SCHEMA, structured_output=True, return_usage=True,
                                 system_prompt=SYSTEM, **kwargs)
            try:
                data = json.loads(answer) if isinstance(answer, str) else dict(answer)
            except ValueError:
                match = re.search(r"\{.*\}", str(answer), re.S)
                data = json.loads(match.group(0)) if match else {"hard_stop": False, "which": "", "requirements": []}
            tokens = sum(int(record.get(key) or 0) for key in ("input_tokens", "output_tokens", "cache_creation_input_tokens"))
            which = str(data.get("which") or data.get("knockout") or "")[:300] if data.get("hard_stop", bool(data.get("knockout"))) else ""
            overruled, claimed = "", ""
            if which:
                held, why_not = quote_holds(text, str(data.get("quote") or ""), which, _degrees(config))
                if not held:   # HQ Monday test, item 1: a stop the ad's own words do not carry is no stop
                    claimed, which, overruled = which, "", why_not
            # The model's answer is a hard stop or none; it never says "not a fit" (HQ 14 Dec, priority A).
            verdict = {"fit": True, "reason": ("hard stop: " + which) if which else "no hard stop",
                       "requirements": [str(item)[:120] for item in data.get("requirements") or []][:5],
                       "knockout": which, "knockout_en": str(data.get("which_en") or "")[:300] if which else "",
                       "quote": str(data.get("quote") or "")[:300], "overruled": overruled, "claimed": claimed,
                       # PASS, REVIEW (a hard stop the ad's words did not prove) or STOP (HQ 15 Dec, item 10)
                       "decision": "stop" if which else "review" if overruled else "pass",
                       "by": "haiku", "tokens": tokens, "cache_reads": int(record.get("cache_read_input_tokens") or 0)}
    verdict["settings"] = settings
    verdict["key"] = key
    verdict["seconds"] = round(time.perf_counter() - started, 1)
    # Only a hard reason stops a job: a rule of her settings (a wish the ad breaks, a field or employer she avoids) or a
    # knock-out. Everything else is let in; the chance shows how well it fits.
    verdict["skip"] = (not verdict["fit"]) or bool(verdict["knockout"])
    write_json(folder / "fit_check.json", verdict)
    try:
        from .safeio import append_jsonl
        append_jsonl(Path(config.job_documents_dir).resolve().parent / "out" / "check_usage.jsonl",
                     {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "application_id": application_id, "by": verdict["by"],
                      "tokens": verdict["tokens"], "seconds": verdict["seconds"], "skip": verdict["skip"]})
    except Exception:  # noqa: BLE001 - the log never stops the check
        pass
    return verdict


def rerate(folder: Path, config, requirements: list[str], found: Mapping[str, Any] | None = None) -> dict[str, Any] | None:
    """When the app's own reader found fewer than three requirements, the chance is rated again with the check's
    five (added to the ad as a requirements list)."""
    from . import chance
    folder = Path(folder)
    manifest = json.loads((folder / "application.json").read_text(encoding="utf-8-sig"))
    current = manifest.get("chance") or {}
    if not requirements or (isinstance(current, Mapping) and current.get("confident")):
        return None
    ad = chance.package_ad(folder) + "\n\nIhr Profil:\n" + "\n".join(f"- {item}" for item in requirements)
    result = chance.for_job({**manifest, "full_text": ad}, found or chance.context(config))
    if result is None:
        return None
    result["requirements_from"] = "fit check"
    manifest["chance"] = result
    from .agentwriter import write_json
    write_json(folder / "application.json", manifest)
    return result
