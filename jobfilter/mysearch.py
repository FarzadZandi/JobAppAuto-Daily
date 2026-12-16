"""My search (Track B, HQ 2026-12-13): the settings the person changes herself, in plain words, and what every rule
reads. Nothing about a person is fixed in the code: the gates, the cheap check and its profile summary read her files
and these settings on every run.

Where each setting is kept:
- target jobs per CV version, the region and the radius: urls.txt (the search addresses the search reads; a version
  switched off keeps its lines as "# off: ...");
- German and English level, salary expectation: her profile (Job App Docs/bewerberprofil.yaml), the one source
  letters and forms use, so a level is never told above what she set;
- everything else: config.yaml (remote, travel, field_sales, staffing_agencies, staffing_agency_cap, seniority,
  daily_prepare, daily_auto, daily_min_chance, avoid_fields, skip_employers).
A change takes effect at the next run; the jobs left out before are judged again then.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import replace
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

import yaml

CONFIG_KEYS = ("remote", "travel", "field_sales", "staffing_agencies", "staffing_agency_cap", "seniority",
               "daily_prepare", "daily_auto", "daily_every_hours", "daily_min_chance", "avoid_fields", "skip_employers")
PROFILE_KEYS = ("german_level", "english_level", "salary")
LEVELS = ("entry", "professional", "senior", "lead")
LANGUAGE_LEVELS = ("", "A1", "A2", "B1", "B2", "C1", "C2", "Muttersprache")
TITLE_LEVEL = (("lead", re.compile(r"\b(head of|leiter\w*|leitung|lead|director|direktor\w*|teamleit\w*|abteilungsleit\w*)\b", re.I)),
               ("senior", re.compile(r"\b(senior|expert|experte|expertin|principal)\b", re.I)))
FAMILY = re.compile(r"^#\s*(B\d\d)\b")
OFF = "# off: "


def fold(text: object) -> str:
    value = str(text or "").casefold()
    for old, new in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        value = value.replace(old, new)
    return value


def _yaml(path: Path) -> dict:
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8-sig")) or {}
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


# ------------------------------------------------------------------------------------------------- urls.txt

def _urls_path(config) -> Path:
    path = Path(getattr(config, "urls_path", "") or "urls.txt")
    if not path.is_absolute():
        path = Path(getattr(config, "job_documents_dir", ".")).resolve().parent / path
    return path


def read_urls(path: Path) -> dict[str, Any]:
    """The CV versions with their search titles and on/off, the region and the radius of the Arbeitsagentur lines."""
    versions: dict[str, dict[str, Any]] = {}
    city, radius, current, remote = "", 0, "", False
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    for line in lines:
        found = FAMILY.match(line.strip())
        if found:
            current = found.group(1)
            versions.setdefault(current, {"on": False, "titles": []})
            continue
        text = line.strip()
        off = text.startswith(OFF)
        address = text[len(OFF):] if off else text
        if not address.startswith("http") or "arbeitsagentur.de" not in address:
            continue
        query = dict(parse_qsl(urlsplit(address).query))
        if query.get("arbeitszeit") == "ho":
            remote = True          # a home-office search, Germany-wide: the same title again
            continue
        entry = versions.setdefault(current or "B00", {"on": False, "titles": []})
        if query.get("was", "") not in entry["titles"]:
            entry["titles"].append(query.get("was", ""))   # one title, searched at her town and the larger towns
        entry["searches"] = int(entry.get("searches") or 0) + 1
        entry["on"] = entry["on"] or not off
        city = city or query.get("wo", "")
        radius = radius or int(query.get("umkreis", "0") or 0)
    return {"versions": versions, "city": city, "radius": radius, "remote": remote}


def write_urls(path: Path, versions: Mapping[str, Mapping[str, Any]], city: str, radius: int, remote: bool = False) -> None:
    """The Arbeitsagentur lines again: one per title and version, with her region and radius, and with remote a
    home-office search per title, Germany-wide (as tools/search_urls.py writes them); other lines stay."""
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    template = next((line.strip().removeprefix(OFF) for line in lines if "arbeitsagentur.de/jobsuche/suche" in line),
                    "https://www.arbeitsagentur.de/jobsuche/suche?angebotsart=1&was=x&wo=x&umkreis=50&arbeitszeit=vz")
    parts = urlsplit(template)
    base = dict(parse_qsl(parts.query))
    kept = [line for line in lines if "arbeitsagentur.de/jobsuche/suche" not in line and not FAMILY.match(line.strip())]
    out = kept[:]
    from .searchlist import TOWN_RADIUS, towns_near, where_is
    town = city or base.get("wo", "")
    km = int(radius or base.get("umkreis", 50))
    point = where_is(town)
    # Her town with her radius and the larger towns within reach with 25 km each (HQ 14 Dec: 54 searches found
    # 458 ads where 9 found none new).
    places = [(town, km)] + [(name, TOWN_RADIUS) for name in (towns_near(point, km, own=town) if point else [])]
    for code, version in versions.items():
        out.append(f"# {code}")
        for title in [str(item).strip() for item in version.get("titles") or [] if str(item).strip()]:
          for place, place_radius in places:
            query = {**base, "was": title, "wo": place, "umkreis": str(int(place_radius))}
            address = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query, quote_via=quote), ""))
            out.append(address if version.get("on", True) else OFF + address)
          if remote:
                home = {key: value for key, value in base.items() if key not in {"wo", "umkreis", "arbeitszeit"}}
                home.update({"was": title, "arbeitszeit": "ho"})
                address = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(home, quote_via=quote), ""))
                out.append(address if version.get("on", True) else OFF + address)
    Path(path).write_text("\n".join(out).rstrip("\n") + "\n", encoding="utf-8")


# ------------------------------------------------------------------------------------------------- yaml files

def _render(value: Any) -> str:
    if isinstance(value, (list, tuple)):
        return json.dumps([str(item) for item in value], ensure_ascii=False)
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    return json.dumps(str(value), ensure_ascii=False)


def set_keys(path: Path, values: Mapping[str, Any], heading: str = "# My search (set in the jobfilter window)") -> None:
    """Top-level keys changed in place, their comments kept; a key the file lacks is added under ``heading``."""
    path = Path(path)
    text = path.read_text(encoding="utf-8-sig") if path.is_file() else ""
    lines = text.splitlines()
    added = []
    for key, value in values.items():
        pattern = re.compile(rf"^{re.escape(key)}\s*:")
        found = [index for index, line in enumerate(lines) if pattern.match(line)]
        if found:
            index = found[-1]
            # a block value under the key (a YAML list on the following lines) goes with it
            end = index + 1
            while end < len(lines) and lines[end].startswith((" ", "-")) and lines[end].strip():
                end += 1
            lines[index:end] = [f"{key}: {_render(value)}"]
        else:
            added.append(f"{key}: {_render(value)}")
    if added:
        if heading not in lines:
            lines += ["", heading]
        lines += added
    path.write_text("\n".join(lines).rstrip("\n") + "\n", encoding="utf-8")


# ------------------------------------------------------------------------------------------------- the settings

def _profile_questions(config) -> dict[str, Any]:
    """Her open profile questions and her stations as the choices (HQ 14 Dec, profile enrichment)."""
    try:
        from . import enrichment
        docs = Path(config.job_documents_dir)
        return {"open": enrichment.open_questions(docs)[:40], "stations": enrichment.stations(docs)}
    except Exception:  # noqa: BLE001
        return {"open": [], "stations": []}


def _library(config) -> list[dict[str, Any]]:
    """The proposed items of her experience library, by station (HQ review P2.9)."""
    try:
        from .library import to_review
        return to_review(Path(config.job_documents_dir))
    except Exception:  # noqa: BLE001
        return []


def current(config) -> dict[str, Any]:
    """Everything the page shows, read from her files."""
    urls = read_urls(_urls_path(config))
    profile = _yaml(Path(config.applicant_profile_path))
    keywords = {}
    try:
        keywords = json.loads(Path(config.keywords_path).read_text(encoding="utf-8"))
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    labels = {str(family.get("label") or "")[:3]: str(family.get("label") or "")
              for family in (keywords.get("cv_families") or {}).values() if isinstance(family, Mapping)}
    versions = [{"code": code, "label": labels.get(code, code), **value} for code, value in urls["versions"].items()]
    return {
        "versions": versions, "searches": sum(int(version.get("searches") or 0) for version in versions), "city": urls["city"] or str(getattr(config, "home_city", "") or ""),
        "radius": urls["radius"] or 50,
        **{key: getattr(config, key, None) for key in CONFIG_KEYS},
        "daily_token_budget": getattr(config, "daily_token_budget", 300000),
        "career_pages": list(getattr(config, "career_pages", None) or []),
        "profile_questions": _profile_questions(config),
        "library": _library(config),
        **{key: str(profile.get(key) or "") for key in PROFILE_KEYS},
        "options": {"travel": ["", "none", "some", "any"], "remote": ["", "yes", "no"], "field_sales": ["", "yes", "no"],
                    "staffing_agencies": ["yes", "no"], "seniority": list(LEVELS), "language": list(LANGUAGE_LEVELS),
                    "other_kinds": ["weitere", "zeugnisse", "arbeitszeugnisse", "zertifikate"]},
        "attachments": attachments(config),
    }


def _index_path(config) -> Path:
    return Path(getattr(config, "attachment_index_path", "") or Path(config.job_documents_dir) / "anlagen.yaml")


def attachments(config) -> dict[str, Any]:
    """"Your attachments" (Farzad, 2026-12-13): the fixed types and what Job App Docs/Anlagen holds now."""
    from . import attachtypes
    from .attachments import AttachmentError, empty_index, load_index
    path = _index_path(config)
    try:
        index = load_index(path) if path.is_file() else empty_index()
    except AttachmentError:
        index = empty_index()
    entries = attachtypes.scan(config.job_documents_dir, index)
    return {"explain": attachtypes.explain(), "entries": entries, "lines": attachtypes.setup_lines(entries),
            "confirmed": all(entry.get("confirmed") for entry in entries) and bool(index.get("types")),
            "missing": attachtypes.missing({"types": entries})}


def save_attachments(config, values: Mapping[str, Any]) -> list[str]:
    """Her changes on the page: a type and label per Weitere file, and "Confirm this list"."""
    from . import attachtypes
    from .attachments import empty_index, load_index, save_index
    path = _index_path(config)
    index = load_index(path) if path.is_file() else empty_index()
    attachtypes.refresh(index, config.job_documents_dir)
    for item in values.get("attachments_other") or []:
        if isinstance(item, Mapping) and item.get("file"):
            attachtypes.set_other(index, str(item["file"]), kind=str(item.get("as") or ""), label=str(item.get("label") or ""))
    if values.get("attachments_confirm"):
        index["types"] = attachtypes.confirm(index["types"])
    save_index(path, index)
    return ["anlagen.yaml"]


def _words(value: Any) -> list[str]:
    items = value if isinstance(value, (list, tuple)) else re.split(r"[\n,;]", str(value or ""))
    return [str(item).strip() for item in items if str(item).strip()][:40]


def save(config, config_path: Path, values: Mapping[str, Any]) -> dict[str, Any]:
    """Saves the page. config.yaml is checked by loading it; a value it refuses puts the file back as it was."""
    from .config import Config
    config_path = Path(config_path)
    changes: dict[str, Any] = {}
    choice = lambda key, allowed: str(values.get(key) or "") if str(values.get(key) or "") in allowed else None  # noqa: E731
    for key, allowed in (("travel", {"", "none", "some", "any"}), ("remote", {"", "yes", "no"}),
                         ("field_sales", {"", "yes", "no"}), ("staffing_agencies", {"yes", "no"}), ("seniority", set(LEVELS))):
        if key in values and choice(key, allowed) is not None:
            changes[key] = choice(key, allowed)
    for key in ("staffing_agency_cap", "daily_prepare", "daily_auto", "daily_every_hours", "daily_min_chance",
                "daily_token_budget"):
        if key in values and str(values[key]).strip() != "":
            changes[key] = int(values[key])
    for key in ("avoid_fields", "skip_employers"):
        if key in values:
            changes[key] = _words(values[key])
    if "career_pages" in values:
        # One address per line, "#" in front switches one off (HQ 14 Dec: employers' own career pages).
        raw = values["career_pages"]
        lines = raw if isinstance(raw, list) else str(raw or "").splitlines()
        changes["career_pages"] = [" ".join(str(line).split()) for line in lines if str(line).strip()]
    saved_attachments = save_attachments(config, values) if ("attachments_other" in values
                                                              or values.get("attachments_confirm")) else []
    before = config_path.read_text(encoding="utf-8-sig")
    set_keys(config_path, changes)
    try:
        Config.load(config_path)
    except Exception as error:  # noqa: BLE001
        config_path.write_text(before, encoding="utf-8")
        raise ValueError(f"Not saved: {error}") from error
    profile = {key: str(values[key]).strip() for key in PROFILE_KEYS if key in values}
    profile = {key: value for key, value in profile.items()
               if key == "salary" or value in LANGUAGE_LEVELS}
    if profile:
        set_keys(Path(config.applicant_profile_path), profile, heading="# My search")
    if "versions" in values or "city" in values or "radius" in values:
        urls = read_urls(_urls_path(config))
        versions = {item["code"]: {"on": bool(item.get("on")), "titles": _words(item.get("titles"))}
                    for item in values.get("versions") or [] if isinstance(item, Mapping) and item.get("code")} \
            or urls["versions"]
        radius = int(values.get("radius") or urls["radius"] or 50)
        remote = str(values.get("remote", getattr(config, "remote", "")) or "") == "yes"
        write_urls(_urls_path(config), versions, str(values.get("city") or urls["city"]).strip(), max(0, min(radius, 200)),
                   remote)
    return {"saved": sorted([*changes, *profile, *saved_attachments,
                             *(["urls.txt"] if "versions" in values or "city" in values or "radius" in values else [])])}


# ------------------------------------------------------------------------------------------------- what the rules read

def adjust(background, config):
    """The gates' view of the person with her settings: travel, field sales and the target titles of urls.txt."""
    if background is None:
        return None
    travel = str(getattr(config, "travel", "") or "")
    field = str(getattr(config, "field_sales", "") or "")
    titles = [fold(title) for version in read_urls(_urls_path(config))["versions"].values() if version.get("on")
              for title in version.get("titles") or [] if title]
    excluded = list(background.excluded)
    targets = list(background.targets) + [title for title in titles if title not in background.targets]
    no_travel = background.no_travel
    if travel == "none":
        no_travel = True
    elif travel in {"some", "any"}:
        no_travel = False
    if field == "no":
        excluded += [term for term in ("aussendienst", "field sales") if term not in excluded]
    elif field == "yes":
        excluded = [term for term in excluded if not re.search(r"aussendienst|field sales", term)]
        targets += [term for term in ("aussendienst", "field sales") if term not in targets]
    return replace(background, excluded=tuple(excluded), targets=tuple(targets), no_travel=no_travel,
                   wanted=tuple(dict.fromkeys([*background.wanted, *titles])))


def off_versions(config) -> set[str]:
    return {code for code, version in read_urls(_urls_path(config))["versions"].items() if not version.get("on")}


def title_level(title: str) -> str:
    for level, pattern in TITLE_LEVEL:
        if pattern.search(str(title or "")):
            return level
    return ""


def rule(config, title: str, employer: str, ad: str, family: str, stations: str) -> str:
    """The settings that leave a job out without a model; "" when none does."""
    if str(family or "")[:3] in off_versions(config):
        return f"CV version {str(family)[:3]} is switched off in My search"
    folded_employer, folded_title = fold(employer), fold(title)
    for name in getattr(config, "skip_employers", None) or []:
        if fold(name) and fold(name) in folded_employer:
            return f"an employer you skip ({name})"
    for word in getattr(config, "avoid_fields", None) or []:
        if fold(word) and re.search(rf"\b{re.escape(fold(word))}", f"{folded_title} | {folded_employer}"):
            return f"a field you avoid ({word})"
    if str(getattr(config, "staffing_agencies", "yes") or "yes") == "no":
        from .fitgate import is_agency
        if is_agency(employer, ad, getattr(config, "staffing_agency_names", None) or ()):
            return "a staffing agency; you chose no staffing agencies"
    formats = [str(name) for name in getattr(config, "application_formats", ()) or ()]
    if formats and all(name.startswith("vollzeit") for name in formats):
        from .scoring import part_time_only
        hours = part_time_only(ad)
        if hours:   # D3 (Farzad, 14 Dec 23:20): part-time under 35 hours stays out
            return f"part-time only (\u201e{hours}\u201c); you look for full-time"
    own = str(getattr(config, "seniority", "") or "")
    level = title_level(title)
    if own in LEVELS and level and LEVELS.index(level) > LEVELS.index(own) and not re.search(
            TITLE_LEVEL[0][1].pattern if level == "lead" else TITLE_LEVEL[1][1].pattern, stations, re.I):
        return f"a {level} job; your level in My search is {own}"
    return ""


def summary_lines(config) -> list[str]:
    """Her settings in the words of the cheap check's profile summary (German, for the model)."""
    travel = {"none": "keine Reisen", "some": "gelegentliche Reisen", "any": "Reisen möglich"}.get(
        str(getattr(config, "travel", "") or ""), "")
    field = {"yes": "Außendienst möglich", "no": "kein Außendienst"}.get(str(getattr(config, "field_sales", "") or ""), "")
    remote = {"yes": "Remote möglich", "no": "kein reines Remote"}.get(str(getattr(config, "remote", "") or ""), "")
    lines = [part for part in (travel, field, remote) if part]
    if getattr(config, "seniority", ""):
        lines.append(f"Ebene: {getattr(config, 'seniority')}")
    if getattr(config, "avoid_fields", None):
        lines.append("Gemiedene Felder: " + ", ".join(getattr(config, "avoid_fields")))
    return [f"Einstellungen: {'; '.join(lines)}."] if lines else []


def fingerprint(config) -> str:
    """Changes when a setting the cheap check uses changes: its verdicts are then made again."""
    values = {key: getattr(config, key, None) for key in CONFIG_KEYS}
    values["urls"] = read_urls(_urls_path(config))
    try:
        values["profile"] = {key: _yaml(Path(config.applicant_profile_path)).get(key) for key in (*PROFILE_KEYS, "travel_willingness")}
    except AttributeError:
        pass
    return hashlib.sha256(json.dumps(values, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:12]


def check_lines(config) -> list[str]:
    """The active search settings in ten lines (Check setup)."""
    urls = read_urls(_urls_path(config))
    on = [f"{code}: {', '.join(version['titles'][:4])}" for code, version in urls["versions"].items() if version.get("on")]
    off = [code for code, version in urls["versions"].items() if not version.get("on")]
    profile = _yaml(Path(config.applicant_profile_path))
    agencies = str(getattr(config, "staffing_agencies", "yes") or "yes")
    cap = int(getattr(config, "staffing_agency_cap", 0) or 0)
    from .searchlist import MIN_PER_FAMILY
    counts = {code: int(version.get("searches") or 0) for code, version in urls["versions"].items() if version.get("on")}
    thin = [f"{code} ({count})" for code, count in counts.items() if count < MIN_PER_FAMILY]
    return [
        "Target jobs: " + ("; ".join(on) or "none") + (f" (switched off: {', '.join(off)})" if off else "")
        + f"; {sum(counts.values())} searches (" + ", ".join(f"{code} {count}" for code, count in counts.items()) + ")"
        + (f". WARNING: fewer than {MIN_PER_FAMILY} searches for {', '.join(thin)}; add titles in My search" if thin else ""),
        f"Region: {urls['city'] or getattr(config, 'home_city', '') or 'not set'}, radius {urls['radius'] or 'not set'} km",
        f"Remote: {getattr(config, 'remote', '') or 'not set'}; travel: {getattr(config, 'travel', '') or 'from your profile'}; "
        f"field sales: {getattr(config, 'field_sales', '') or 'from your setup'}",
        "Staffing agencies: " + ("no" if agencies == "no" else (f"at most {cap} of every 10 jobs" if cap else "yes")),
        f"Level: {getattr(config, 'seniority', '') or 'not set'}",
        f"Languages: German {profile.get('german_level') or '?'}, English {profile.get('english_level') or '?'}",
        f"Salary expectation: {profile.get('salary') or 'not given'}",
        f"Runs: every {getattr(config, 'daily_every_hours', '?')} hours, at most {getattr(config, 'daily_max_runs', 4)} a day; "
        f"each {getattr(config, 'daily_prepare', '?')} prepared, {getattr(config, 'daily_auto', '?')} automatic; "
        f"minimum chance {getattr(config, 'daily_min_chance', '?')}; token budget "
        f"{int(getattr(config, 'daily_token_budget', 0) or 0):,} a run",
        "Fields to avoid: " + (", ".join(getattr(config, "avoid_fields", None) or []) or "none")
        + "".join(f"; employer career pages: {count}" for count in [sum(
            1 for page in getattr(config, "career_pages", None) or [] if not str(page).strip().startswith("#"))] if count),
        "Employers to skip: " + (", ".join(getattr(config, "skip_employers", None) or []) or "none"),
    ]
