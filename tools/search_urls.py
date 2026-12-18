"""Write the Arbeitsagentur searches of guide stage 11, step 5 into urls.txt (Setup for anyone, 2026-12-11).

One public Jobsuche URL per CV version and main title (at most three titles per version), with the person's town and
radius and the kinds of positions they want; Prepare reads urls.txt (config.yaml urls_enabled: true). No network:
the URLs are only written. The titles come from the families of stage 4 (workspace/families/role_families.json, else
the table of workspace/families/families.md), the place and the kinds from the intake (workspace/intake.yaml).

Usage: python3 tools/search_urls.py --intake workspace/intake.yaml --families workspace/families/families.md --out urls.txt
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from urllib.parse import quote

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
except (AttributeError, ValueError):
    pass

SEARCH = "https://www.arbeitsagentur.de/jobsuche/suche"
# The kinds of positions as the Jobsuche asks for them: angebotsart (1 work, 4 Ausbildung or duales Studium, 34
# Praktikum or Trainee) and arbeitszeit (vz full-time, tz part-time); werkstudent and hilfskraft search part-time work
# with the word in the title. A trainee position (a Volontariat too) is posted as work or as Praktikum/Trainee, so it is
# searched under both.
KINDS = {"vollzeit": (("1",), "vz", ""), "teilzeit": (("1",), "tz", ""), "werkstudent": (("1",), "tz", "Werkstudent"),
         "hilfskraft": (("1",), "tz", "Hilfskraft"), "praktikum": (("34",), "", "Praktikum"),
         "trainee": (("1", "34"), "", "Trainee"), "ausbildung": (("4",), "", ""), "promotion": (("1",), "vz", "")}
# Words that already name the kind in a title: the kind's word is then not added ("Wissenschaftliches Volontariat",
# not "Trainee Wissenschaftliches Volontariat").
NAMED = {"Werkstudent": ("werkstudent", "working student", "student employee"),
         "Hilfskraft": ("hilfskraft", "student assistant", "research assistant"),
         "Praktikum": ("praktikum", "praktikant", "intern"), "Trainee": ("trainee", "volontariat", "volontaer", "volontär")}
RADII = (10, 15, 20, 25, 50, 100, 200)   # the radii the Jobsuche offers
GENDER = re.compile(r"\s*\((?:m|w|d|f|x|div|gn|all)(?:\s*[/|,]\s*(?:m|w|d|f|x|div|gn))*\)\s*|\s*\*\s*$", re.IGNORECASE)
HEADER = ("# Arbeitsagentur searches, written by tools/search_urls.py (guide stage 11, step 5): one public search per CV\n"
          "# version and main title (and, when the person works remote, the same search Germany-wide in home office:\n"
          "# arbeitszeit=ho). Prepare reads every line (config.yaml urls_enabled: true); # starts a comment.\n")


def titles_of_families(path: Path) -> dict[str, list[str]]:
    """Family code -> its example titles, from role_families.json or the table of families.md."""
    sibling = path.with_name("role_families.json") if path.suffix == ".md" else path
    if sibling.is_file() and sibling.suffix == ".json":
        found = {}
        for item in json.loads(sibling.read_text(encoding="utf-8")):
            titles = [str(title) for title in item.get("representative_titles_de") or [] if str(title).strip()]
            if titles:
                found[str(item["family_id"])] = titles
        if found:
            return found
    found: dict[str, list[str]] = {}
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    header: list[str] = []
    for line in lines:
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")] if line.strip().startswith("|") else []
        if not cells:
            continue
        lowered = [cell.casefold() for cell in cells]
        if "code" in lowered and any("titel" in cell or "titles" in cell for cell in lowered):
            header = lowered
            continue
        if header and re.fullmatch(r"B\d{2}", cells[0]):
            column = next(index for index, cell in enumerate(header) if "titel" in cell or "titles" in cell)
            found[cells[0]] = [part.strip() for part in re.split(r",\s*(?![^()]*\))", cells[column]) if part.strip()]
    return found


def search_term(title: str) -> str:
    """The Jobsuche's "was": the title without the gender mark and without a second spelling after a slash."""
    text = GENDER.sub(" ", title)
    if " / " in text:  # "Sachbearbeiterin / Sachbearbeiter Einkauf": the spelling with the most words
        text = max(text.split(" / "), key=lambda part: len(part.split()))
    return " ".join(text.split())


def radius(value: object) -> int:
    km = int(re.search(r"\d+", str(value or "0")).group(0)) if re.search(r"\d+", str(value or "")) else 0
    return next((step for step in RADII if km <= step), RADII[-1]) if km else 0


def urls(intake: dict, families: dict[str, list[str]], *, per_family: int = 8) -> list[tuple[str, str]]:
    """(family, URL) for every family, main title and kind of position."""
    region = intake.get("region") or {}
    town = str((region.get("cities") or [""])[0] or "").strip()
    km = radius(region.get("radius_km"))
    remote = allows_remote(region)
    formats = [str(code).casefold() for code in intake.get("employment_formats") or [] if str(code).strip()] or ["vollzeit"]
    kinds: dict[tuple[str, str], list[str]] = {}
    for code in formats:
        offers, hours, word = KINDS.get(code, KINDS["vollzeit"])
        for offer in offers:
            key = (offer, word)
            kinds.setdefault(key, [])
            if hours and hours not in kinds[key]:
                kinds[key].append(hours)
    found: list[tuple[str, str]] = []
    seen: set[str] = set()
    from jobfilter.searchlist import TOWN_RADIUS, towns_near, variants, where_is
    point = where_is(town) if town else None
    # Her own number decides which larger towns are near (80 km), not the next step the Jobsuche offers (100 km):
    # with 100 the searches of a person in a mid-size city took in a city 114 km away (fix of 2026-12-17).
    said = re.search(r"\d+", str(region.get("radius_km") or ""))
    near = int(said.group(0)) if said else km or 50
    places = [(town, km)] + [(name, TOWN_RADIUS) for name in (towns_near(point, near, own=town) if point else [])]
    for family, titles in families.items():
        # Every title of the family and its common variants (HQ 14 Dec), at her town and the larger towns.
        terms = list(dict.fromkeys(item for title in titles if search_term(title)
                                   for item in variants(search_term(title))))[:per_family]
        for term in terms:
          for place, place_km in places:
            for (offer, word), hours in kinds.items():
                named = any(item in term.casefold() for item in NAMED.get(word, (word.casefold(),)))
                what = f"{word} {term}".strip() if word and not named else term
                query = [f"angebotsart={offer}", f"was={quote(what)}"]
                if place:
                    query.append(f"wo={quote(place)}")
                    if place_km:
                        query.append(f"umkreis={place_km}")
                if hours:
                    query.append("arbeitszeit=" + ";".join(sorted(hours, key=["vz", "tz"].index)))
                url = f"{SEARCH}?{'&'.join(query)}"
                if url not in seen:
                    seen.add(url)
                    found.append((family, url))
                if remote:  # Search fix (2026-12-12): the same search Germany-wide, home office only
                    url = f"{SEARCH}?{'&'.join([*query[:2], 'arbeitszeit=ho'])}"
                    if url not in seen:
                        seen.add(url)
                        found.append((family, url))
    return found


def allows_remote(region: dict) -> bool:
    """region.remote of the intake: true, or the person's yes ("ja", "yes"); empty or "nein" is no."""
    value = region.get("remote")
    if isinstance(value, bool):
        return value
    return str(value or "").strip().casefold() in {"ja", "yes", "true", "remote", "j", "y"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--intake", type=Path, required=True)
    parser.add_argument("--families", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    intake = yaml.safe_load(args.intake.read_text(encoding="utf-8")) if args.intake.is_file() else {}
    families = titles_of_families(args.families)
    if not families:
        print(f"Problem: no family with example titles in {args.families} (stage 4 writes them); nothing written")
        return 1
    found = urls(intake or {}, families)
    lines = [HEADER.rstrip("\n")]
    for family in families:
        lines.append(f"# {family}")
        lines += [url for code, url in found if code == family]
    args.out.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(f"Wrote {len(found)} search(es) for {len(families)} CV version(s) to {args.out}")
    from jobfilter.searchlist import MIN_PER_FAMILY
    for family in families:
        count = sum(1 for code, _ in found if code == family)
        if count < MIN_PER_FAMILY:
            print(f"WARNING: {family} has {count} search(es), fewer than {MIN_PER_FAMILY}: add titles")
    for family, url in found:
        print(f"  {family}: {url}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
