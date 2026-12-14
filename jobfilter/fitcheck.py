"""The cheap check before any letter (Track B, HQ 2026-12-12): one Claude Haiku request per job.

In: the ad (cleaned, at most about 6,000 characters) and a profile summary of at most 200 words, built from her files
without a model. Out: {"fit": true|false, "reason": one line, "requirements": the 5 main requirements, "knockout":
"" or what she clearly fails}. A job that does not fit, or has a knock-out (a language level above hers, travel she
excluded, a required degree or licence she lacks, a required field she has never worked in), gets no letter; it is
listed under "Not for you today" with the reason and "Apply anyway". Tokens: out/check_usage.jsonl.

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
from typing import Any, Callable, Mapping

import yaml

SCHEMA = {
    "type": "object",
    "properties": {
        "fit": {"type": "boolean"},
        "reason": {"type": "string"},
        "requirements": {"type": "array", "items": {"type": "string"}, "maxItems": 5},
        "knockout": {"type": "string"},
        "reason_en": {"type": "string"},
        "knockout_en": {"type": "string"},
    },
    "required": ["fit", "reason", "requirements", "knockout", "reason_en", "knockout_en"],
}
SYSTEM = ("Du prüfst für eine Bewerberin, ob sich eine Bewerbung lohnt. Antworte nur mit dem verlangten JSON, kurz und "
          "sachlich, auf Deutsch.")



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


def _demanded(text: str, match: re.Match) -> bool:
    """A requirement, not a plus: the sentence it stands in does not call it an advantage."""
    from .fitgate import NICE
    marks = ".;\n\u2022|"
    start = max([text.rfind(mark, 0, match.start()) for mark in marks] + [match.start() - 80, 0])
    ends = [index for index in (text.find(mark, match.end()) for mark in marks) if index >= 0]
    end = min(ends + [match.end() + 80, len(text)])
    return not NICE.search(text[start:end])


def knockout_rule(config, ad: str) -> str:
    """A knock-out the ad states and her profile answers, without a model; "" when none applies: travel she excluded,
    a German or English level above hers."""
    from .fitgate import NO_TRAVEL_AT_ALL, OFFICE_SIGNALS, says_no_travel
    from .keywords import fold
    profile = _yaml(Path(config.applicant_profile_path))
    text = fold(ad)
    travel = str(getattr(config, "travel", "") or "")
    no_travel = travel == "none" or (travel not in {"some", "any"} and says_no_travel(profile.get("travel_willingness")))
    if no_travel and not NO_TRAVEL_AT_ALL.search(text) and not OFFICE_SIGNALS.search(text):
        for match in TRAVEL_DEMAND.finditer(text):
            if _demanded(text, match):
                return f"knock-out: the ad asks for travel (\u201e{match.group(0)}\u201c); her profile excludes travel"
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
    return hashlib.sha256(json.dumps([ad, title, employer, summary], ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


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
        stations.append(f"{item.get('title')} ({years})")
    if stations:
        parts.append("Stationen: " + "; ".join(stations) + ".")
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
        if len(words) + len(statement.split()) > 195:
            break
        words += statement.split()
    return " ".join(words[:200])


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


def distance_rule(config, location: str) -> str:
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
        km = enrich_location(str(location), home).distance_from_home_km
    except Exception:  # noqa: BLE001 - no rule without the place list
        return ""
    if km is None or km <= reach + 10:
        return ""
    if str(getattr(config, "remote", "") or "") == "yes" or urls.get("remote"):
        return ""
    return f"{int(km)} km from {town}, farther than your searches reach ({int(reach)} km)"


def prompt(ad: str, title: str, employer: str, summary: str) -> str:
    return (f"Stelle: {title} bei {employer}\n\nAnzeige (Aufgaben und Anforderungen):\n{fit_ad(ad)}\n\nBewerberin (nur diese Angaben zählen):\n{summary}\n\n"
            "Aufgabe: fit = true, wenn ihre Stationen und Kenntnisse zur Stelle passen; false, wenn die Stelle ein "
            "anderes Fachgebiet ist (z. B. eine technische Produktlinie, Banken), deutlich höhere Erfahrung verlangt "
            "(Senior, Experte, Leitung) oder nichts von ihrem Werdegang trifft. knockout: nur wenn die Anzeige etwas "
            "ausdrücklich VERLANGT, das sie klar nicht hat: ein höheres Sprachniveau als ihres, Reisen, die sie "
            "ausschließt, einen verlangten Abschluss oder Führerschein, den sie nicht hat, ein verlangtes Fachgebiet, in "
            "dem sie nie gearbeitet hat; sonst \"\". Beispiele für Knock-outs: \"verhandlungssichere\", "
            "\"muttersprachliche\" oder C1-Deutschkenntnisse bei Deutsch B2; \"Reisebereitschaft\", \"Willingness to "
            "travel\" oder regelmäßige Reisen, wenn sie Reisen ausschließt; \"mehrjährige Berufserfahrung im Bereich X\", "
            "wenn keine ihrer Stationen in X war. \"Wünschenswert\" oder \"von Vorteil\" ist nie ein Knock-out. "
            "requirements: die 5 wichtigsten Anforderungen der Anzeige in Stichworten. reason: ein Satz. reason_en und "
            "knockout_en: dasselbe auf Englisch (für ihre App).")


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
    reason = rule_skip(config, title, employer, text, str(manifest.get("primary_cv_family") or ""), cv) \
        or knockout_rule(config, text) or distance_rule(config, str(manifest.get("location") or ""))
    earlier = _json_file(folder / "fit_check.json")
    same = earlier.get("key") == key or (not earlier.get("key") and earlier.get("settings") == settings)
    if reason:
        verdict = {"fit": False, "reason": reason, "requirements": [], "knockout": reason if reason.startswith("knock-out")
                   else "", "by": "rule", "tokens": 0}
        if reason.startswith("knock-out"):
            verdict["reason"] = reason
    elif earlier.get("by") in {"haiku", "writer"} and same:
        verdict = {**earlier, "tokens": 0, "reused": True}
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
                data = json.loads(match.group(0)) if match else {"fit": True, "reason": "no verdict", "requirements": [], "knockout": ""}
            tokens = sum(int(record.get(key) or 0) for key in ("input_tokens", "output_tokens", "cache_creation_input_tokens"))
            verdict = {"fit": bool(data.get("fit")), "reason": str(data.get("reason") or "")[:300],
                       "requirements": [str(item)[:120] for item in data.get("requirements") or []][:5],
                       "knockout": str(data.get("knockout") or "")[:300], "by": "haiku", "tokens": tokens,
                       "cache_reads": int(record.get("cache_read_input_tokens") or 0)}
    verdict["settings"] = settings
    verdict["key"] = key
    verdict["seconds"] = round(time.perf_counter() - started, 1)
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
