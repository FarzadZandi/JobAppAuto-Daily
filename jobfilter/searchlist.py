"""The person's Arbeitsagentur searches, built from her CV families (HQ, 14 Dec): every title and its common variants,
her town with her radius and the larger towns within reach, each with 25 km. Used by setup (tools/search_urls.py)
and by My search. No network: the URLs are only written.

Her first setup wrote 9 searches; the same scraper found 458 kept ads with 54. A family with fewer than
MIN_PER_FAMILY searches is named by Check setup."""
from __future__ import annotations

import math
import re
from typing import Iterable, Mapping, Sequence

MIN_PER_FAMILY = 5
MAX_TITLES_PER_FAMILY = 8
MAX_EXTRA_TOWNS = 3
TOWN_RADIUS = 25

# Larger German towns (about 100,000 people or more; name, latitude, longitude, thousands of people).
TOWNS: tuple[tuple[str, float, float, int], ...] = (
    ("Berlin", 52.520, 13.405, 3700), ("Hamburg", 53.551, 9.994, 1850), ("München", 48.137, 11.575, 1500),
    ("Köln", 50.938, 6.960, 1080), ("Frankfurt am Main", 50.110, 8.682, 770), ("Stuttgart", 48.776, 9.183, 630),
    ("Düsseldorf", 51.227, 6.774, 620), ("Leipzig", 51.340, 12.375, 610), ("Dortmund", 51.514, 7.468, 590),
    ("Essen", 51.456, 7.012, 580), ("Bremen", 53.079, 8.802, 570), ("Dresden", 51.050, 13.738, 560),
    ("Hannover", 52.376, 9.732, 540), ("Nürnberg", 49.452, 11.077, 520), ("Duisburg", 51.435, 6.763, 500),
    ("Bochum", 51.482, 7.216, 360), ("Wuppertal", 51.256, 7.150, 355), ("Bielefeld", 52.030, 8.532, 335),
    ("Bonn", 50.737, 7.098, 330), ("Münster", 51.961, 7.626, 320), ("Mannheim", 49.487, 8.466, 315),
    ("Karlsruhe", 49.007, 8.404, 305), ("Augsburg", 48.371, 10.898, 300), ("Wiesbaden", 50.078, 8.240, 280),
    ("Mönchengladbach", 51.180, 6.443, 260), ("Gelsenkirchen", 51.518, 7.086, 260), ("Aachen", 50.776, 6.084, 250),
    ("Braunschweig", 52.269, 10.521, 250), ("Kiel", 54.323, 10.123, 245), ("Chemnitz", 50.828, 12.921, 245),
    ("Halle (Saale)", 51.483, 11.970, 240), ("Magdeburg", 52.120, 11.628, 240), ("Freiburg im Breisgau", 47.999, 7.842, 235),
    ("Krefeld", 51.339, 6.585, 225), ("Mainz", 49.993, 8.247, 220), ("Lübeck", 53.866, 10.687, 215),
    ("Erfurt", 50.978, 11.029, 215), ("Oberhausen", 51.470, 6.852, 210), ("Rostock", 54.092, 12.099, 210),
    ("Kassel", 51.312, 9.479, 200), ("Hagen", 51.367, 7.463, 190), ("Potsdam", 52.391, 13.065, 185),
    ("Saarbrücken", 49.240, 6.997, 180), ("Hamm", 51.681, 7.817, 180), ("Ludwigshafen am Rhein", 49.477, 8.445, 175),
    ("Oldenburg", 53.144, 8.214, 170), ("Mülheim an der Ruhr", 51.430, 6.883, 170), ("Osnabrück", 52.279, 8.047, 165),
    ("Leverkusen", 51.046, 7.003, 165), ("Darmstadt", 49.873, 8.651, 160), ("Heidelberg", 49.399, 8.672, 160),
    ("Solingen", 51.165, 7.067, 160), ("Herne", 51.538, 7.219, 155), ("Neuss", 51.204, 6.687, 155),
    ("Regensburg", 49.013, 12.102, 155), ("Paderborn", 51.718, 8.757, 150), ("Ingolstadt", 48.766, 11.425, 140),
    ("Offenbach am Main", 50.096, 8.776, 130), ("Fürth", 49.477, 10.989, 130), ("Würzburg", 49.792, 9.954, 128),
    ("Ulm", 48.401, 9.988, 127), ("Heilbronn", 49.142, 9.219, 127), ("Pforzheim", 48.892, 8.694, 126),
    ("Wolfsburg", 52.423, 10.787, 125), ("Göttingen", 51.541, 9.916, 118), ("Bottrop", 51.524, 6.929, 117),
    ("Reutlingen", 48.491, 9.204, 116), ("Koblenz", 50.356, 7.594, 114), ("Bremerhaven", 53.540, 8.581, 113),
    ("Recklinghausen", 51.614, 7.197, 110), ("Erlangen", 49.590, 11.004, 113), ("Bergisch Gladbach", 50.992, 7.136, 112),
    ("Jena", 50.927, 11.589, 110), ("Remscheid", 51.179, 7.189, 111), ("Trier", 49.750, 6.637, 111),
    ("Salzgitter", 52.150, 10.333, 104), ("Moers", 51.451, 6.626, 104), ("Siegen", 50.875, 8.024, 101),
    ("Hildesheim", 52.151, 9.951, 101), ("Gütersloh", 51.906, 8.378, 101), ("Kaiserslautern", 49.444, 7.769, 100),
    ("Cottbus", 51.757, 14.329, 98), ("Esslingen am Neckar", 48.739, 9.307, 95), ("Ludwigsburg", 48.897, 9.192, 94),
)

# Common variants of the words in her titles (German and English as German ads use them).
VARIANTS: dict[str, tuple[str, ...]] = {
    "vertriebsinnendienst": ("Vertriebsinnendienst", "Innendienst Vertrieb", "Inside Sales"),
    "kundenbetreu": ("Kundenbetreuung", "Kundenbetreuer"),
    "kundenservice": ("Kundenservice", "Customer Service"),
    "customer service": ("Customer Service", "Kundenservice"),
    "customer success": ("Customer Success Manager",),
    "auftragsbearbeitung": ("Auftragsbearbeitung", "Auftragsabwicklung"),
    "auftragsabwicklung": ("Auftragsabwicklung", "Auftragsbearbeitung"),
    "sales support": ("Sales Support", "Vertriebsassistenz"),
    "account manag": ("Account Manager", "Account Management"),
    "key account": ("Key Account Manager",),
    "business development": ("Business Development Manager",),
    "online-marketing": ("Online-Marketing", "Online Marketing Manager"),
    "online marketing": ("Online Marketing Manager", "Online-Marketing"),
    "marketing manager": ("Marketing Manager",),
    "content": ("Content Manager",),
    "e-commerce": ("E-Commerce Manager",),
    "seo": ("SEO Manager",),
}
_PREFIX = re.compile(r"^(?:mitarbeiter(?:in)?|sachbearbeiter(?:in)?|referent(?:in)?)\s+(?:im\s+|in\s+der\s+)?", re.I)


def fold(text: object) -> str:
    return " ".join(str(text or "").casefold().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue")
                    .replace("ß", "ss").split())


def variants(title: str) -> list[str]:
    """The title and its common variants ("Mitarbeiter Vertriebsinnendienst": also "Vertriebsinnendienst",
    "Innendienst Vertrieb", "Inside Sales")."""
    found = [" ".join(str(title).split())]
    core = _PREFIX.sub("", found[0])
    if core and core != found[0]:
        found.append(core)
    folded = fold(title).replace("ae", "a")
    for key, names in VARIANTS.items():
        if key in fold(title) or key in folded:
            found += list(names)
    seen, out = set(), []
    for item in found:
        if item and fold(item) not in seen:
            seen.add(fold(item))
            out.append(item)
    return out


def distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def where_is(town: str) -> tuple[float, float] | None:
    wanted = fold(town)
    for name, lat, lon, _ in TOWNS:
        if fold(name) == wanted or fold(name).startswith(wanted + " "):
            return lat, lon
    try:  # a smaller town: the German city list the location check already uses
        from .geography import _resolve_city
        point = _resolve_city(str(town or ""))
    except Exception:  # noqa: BLE001 - without the list she keeps her own town only
        return None
    return (point.latitude, point.longitude) if point else None


def towns_near(home: tuple[float, float], radius: int, *, own: str = "") -> list[str]:
    """Up to MAX_EXTRA_TOWNS larger towns within her radius (fix of 2026-12-17: not beyond it; Frankfurt, 114 km away,
    was searched for a person in a mid-size city with 80 km), the largest first, each at least
    TOWN_RADIUS km from her town and from each other (Stuttgart takes in Ludwigsburg, Mannheim takes in Heidelberg)."""
    chosen: list[tuple[str, tuple[float, float]]] = []
    for name, lat, lon, _ in sorted(TOWNS, key=lambda item: -item[3]):
        point = (lat, lon)
        if fold(name) == fold(own) or distance(home, point) > radius:
            continue
        if distance(home, point) < TOWN_RADIUS or any(distance(point, other) < TOWN_RADIUS for _, other in chosen):
            continue
        chosen.append((name, point))
        if len(chosen) >= MAX_EXTRA_TOWNS:
            break
    return [name for name, _ in chosen]


def build(families: Mapping[str, Sequence[str]], town: str, radius: int, *, home: tuple[float, float] | None = None,
          removed: Iterable[str] = ()) -> dict[str, list[tuple[str, str, int]]]:
    """Per CV family: (title, place, radius) for every title and variant, at her town and the larger towns."""
    gone = {fold(item) for item in removed}
    point = home or where_is(town)
    places = [(town, int(radius))] + [(name, TOWN_RADIUS) for name in (towns_near(point, int(radius), own=town)
                                                                        if point else [])]
    out: dict[str, list[tuple[str, str, int]]] = {}
    for family, titles in families.items():
        names: list[str] = []
        for title in titles:
            for item in variants(title):
                if fold(item) not in {fold(name) for name in names} and fold(item) not in gone:
                    names.append(item)
        out[family] = [(name, place, place_radius) for name in names[:MAX_TITLES_PER_FAMILY]
                       for place, place_radius in places]
    return out


def thin_families(searches: Mapping[str, Sequence]) -> list[str]:
    """The families with fewer than MIN_PER_FAMILY searches (Check setup names them)."""
    return [family for family, items in searches.items() if len(items) < MIN_PER_FAMILY]
