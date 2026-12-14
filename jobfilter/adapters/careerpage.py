"""An employer's own career page (HQ 14 Dec): the person pastes the address of a search-results page in My search
("Employer career pages"). The page's job links and each job page are read without a model, through the same
Fetcher as every source (robots.txt respected, polite delays, no login, no bot check), and the jobs go through the
same checks.

Only server-rendered pages can be read: a page that fills its results with JavaScript yields no job links, and the
run says so (``last_note``); nothing is done to get around it.

A job page with schema.org JobPosting data (JSON-LD) is read from that; otherwise its title is the page's <h1> and
its text the main content.
"""
from __future__ import annotations

import json
import re
from typing import Any, Iterator
from urllib.parse import urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup

from .base import Adapter, JobAd, JobStub

SCHEME = "career-page:"
JOB_PATH = re.compile(r"stelle|job|karriere|career|position|vacanc|offene|ausschreibung|opening", re.I)
NOT_JOB = re.compile(r"\.(?:pdf|jpe?g|png|gif|svg|zip|docx?)$|/(?:impressum|datenschutz|privacy|kontakt|contact|"
                     r"login|anmelden|registr|newsletter|presse|news)(?:/|$)", re.I)
NEXT_WORDS = re.compile(r"^(?:weiter|n(?:ä|ae)chste(?: seite)?|next(?: page)?|›|»|>)$", re.I)
MAX_PAGES = 5
HOURS = re.compile(r"\b(\d{2})(?:[,.]\d)?\s*(?:Std\.?|Stunden)\s*(?:/|pro|je|in der)\s*Woche", re.I)
FORMAT_WORDS = re.compile(r"\b(Vollzeit|Teilzeit|Werkstudent\w*|Praktikum|Ausbildung|Trainee|befristet|unbefristet)\b", re.I)
SCHEMA_TYPES = {"FULL_TIME": "Vollzeit", "PART_TIME": "Teilzeit", "INTERN": "Praktikum", "TEMPORARY": "befristet",
                "CONTRACTOR": "freie Mitarbeit", "PER_DIEM": "Aushilfe", "VOLUNTEER": "Ehrenamt", "OTHER": ""}
PLACE_LABEL = re.compile(r"\b(?:Standort|Arbeitsort|Einsatzort|Location)e?\s*:?\s*([A-ZÄÖÜ][\wäöüß.\- ]{2,40})")


def source_url(address: str) -> str:
    return SCHEME + str(address or "").strip()


def page_address(url: str) -> str:
    return url[len(SCHEME):] if url.startswith(SCHEME) else url


def _clean(text: object) -> str:
    return " ".join(str(text or "").split())


def _same_site(a: str, b: str) -> bool:
    host = lambda url: (urlsplit(url).hostname or "").lower().removeprefix("www.")  # noqa: E731
    return host(a) == host(b)


def _no_fragment(url: str) -> str:
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, ""))


def job_links(html: str, base: str) -> list[tuple[str, str]]:
    """(address, title) of the job links on a results page: same site, a job-like path below the results page's
    own, link text of a title's length; each address once."""
    soup = BeautifulSoup(html or "", "lxml")
    listing = urlsplit(base)
    found: dict[str, str] = {}
    for anchor in soup.find_all("a", href=True):
        href = str(anchor["href"]).strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        url = _no_fragment(urljoin(base, href))
        parts = urlsplit(url)
        if not _same_site(url, base) or NOT_JOB.search(parts.path) or not JOB_PATH.search(parts.path):
            continue
        if parts.path.rstrip("/") == listing.path.rstrip("/"):
            continue                       # the results page itself, or another page of it
        if len([part for part in parts.path.split("/") if part]) < 2:
            continue
        title = _clean(anchor.get_text(" "))
        if not 8 <= len(title) <= 160:
            continue
        found.setdefault(url, title)
    return list(found.items())


def next_page(html: str, base: str) -> str:
    """The address of the next results page (rel=next or a "Weiter" link on the same path), or ""."""
    soup = BeautifulSoup(html or "", "lxml")
    path = urlsplit(base).path.rstrip("/")
    for anchor in soup.find_all(["a", "link"], href=True):
        rel = " ".join(anchor.get("rel") or []).casefold()
        text = _clean(anchor.get_text(" ") if anchor.name == "a" else "")
        if "next" in rel or NEXT_WORDS.match(text) or NEXT_WORDS.match(_clean(anchor.get("aria-label"))):
            url = _no_fragment(urljoin(base, str(anchor["href"])))
            if _same_site(url, base) and urlsplit(url).path.rstrip("/") == path and url != base:
                return url
    return ""


def script_only(html: str) -> bool:
    """A results page whose results come from JavaScript: scripts and almost no text of its own."""
    soup = BeautifulSoup(html or "", "lxml")
    scripts = len(soup.find_all("script"))
    for tag in soup(["script", "style", "noscript", "template"]):
        tag.decompose()
    return scripts >= 3 and len(_clean(soup.get_text(" "))) < 1500


def employment_words(kind: object, text: str) -> str:
    """The employment type in German words: schema.org's type, else the words of the page, else the weekly hours
    (35 hours or more a week is full time, fewer part time); "" when the page says nothing about it."""
    kinds = kind if isinstance(kind, list) else [kind] if kind else []
    words = [SCHEMA_TYPES.get(str(item).upper(), _clean(item)) for item in kinds]
    words = [word for word in words if word]
    if not words:
        words = list(dict.fromkeys(match.group(1).capitalize() for match in FORMAT_WORDS.finditer(text or "")))
    if not any(word.casefold() in {"vollzeit", "teilzeit"} for word in words):
        hours = [int(match.group(1)) for match in HOURS.finditer(text or "")]
        if hours:
            words.append("Vollzeit" if max(hours) >= 35 else "Teilzeit")
    return ", ".join(words)


def place_of(url: str, text: str) -> str:
    """The job's town: a "Standort:" line of the page, else a part of its address that names a German town."""
    found = PLACE_LABEL.search(text or "")
    if found:
        return _clean(found.group(1)).split("  ")[0]
    from jobfilter.searchlist import TOWNS, fold
    try:
        from jobfilter.geography import _resolve_city
    except Exception:  # noqa: BLE001 - the larger towns only
        _resolve_city = None
    for part in [part for part in urlsplit(url).path.split("/") if part][:-1]:
        words = fold(part.replace("-", " "))
        town = next((name for name, *_ in TOWNS if fold(name) == words or fold(name).startswith(words + " ")), "")
        if town:
            return town
        point = _resolve_city(part.replace("-", " ")) if _resolve_city and len(words) > 3 else None
        if point:
            return point.name
    return ""


def site_name(soup: BeautifulSoup, url: str) -> str:
    meta = soup.find("meta", attrs={"property": "og:site_name"})
    if meta and _clean(meta.get("content")):
        return _clean(meta.get("content"))
    host = (urlsplit(url).hostname or "").removeprefix("www.")
    return host


def _postings(soup: BeautifulSoup) -> list[dict[str, Any]]:
    found = []
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        try:
            data = json.loads(script.string or script.get_text() or "")
        except ValueError:
            continue
        items = data if isinstance(data, list) else data.get("@graph", [data]) if isinstance(data, dict) else []
        for item in items:
            kind = item.get("@type") if isinstance(item, dict) else None
            if kind == "JobPosting" or (isinstance(kind, list) and "JobPosting" in kind):
                found.append(item)
    return found


def _place(posting: dict[str, Any]) -> str:
    places = posting.get("jobLocation") or []
    places = places if isinstance(places, list) else [places]
    names = []
    for place in places:
        address = (place or {}).get("address") if isinstance(place, dict) else None
        if isinstance(address, dict) and address.get("addressLocality"):
            names.append(_clean(address["addressLocality"]))
    return ", ".join(dict.fromkeys(names))


class CareerPageAdapter(Adapter):
    name = "career page"
    host_patterns: list[str] = []
    requires_position_delay = True

    def __init__(self, url: str = "") -> None:
        self.source = url
        self.last_note = ""
        self.pages_walked = 0
        self.last_total_results = None

    def iter_listing(self, url: str, fetch, max_pages: int | None) -> Iterator[JobStub]:
        address = page_address(url)
        seen: set[str] = set()
        pages = min(MAX_PAGES, max_pages or MAX_PAGES)
        for _ in range(pages):
            page = fetch.get(address)
            self.pages_walked += 1
            links = job_links(page.text, getattr(page, "url", "") or address)
            if not links and not seen:
                self.last_note = ("the page loads its results with JavaScript; it cannot be read without a browser"
                                  if script_only(page.text) else "the page shows no job links")
            for link, title in links:
                if link in seen:
                    continue
                seen.add(link)
                yield JobStub(url=link, title=title)
            address = next_page(page.text, getattr(page, "url", "") or address)
            if not address:
                break
        self.last_total_results = len(seen)

    def parse_detail(self, html_or_json: str, url: str) -> JobAd:
        soup = BeautifulSoup(html_or_json or "", "lxml")
        postings = _postings(soup)
        employer = site_name(soup, url)
        if postings:
            posting = postings[0]
            organisation = posting.get("hiringOrganization") or {}
            if isinstance(organisation, dict) and _clean(organisation.get("name")):
                employer = _clean(organisation.get("name"))
            text = BeautifulSoup(str(posting.get("description") or ""), "lxml").get_text("\n", strip=True)
            text = text or self._text(soup)
            return JobAd(url=url, title=_clean(posting.get("title")) or self._heading(soup), employer=employer,
                         location=_place(posting) or place_of(url, text), posted_date=_clean(posting.get("datePosted"))[:10],
                         deadline=_clean(posting.get("validThrough"))[:10], full_text=text,
                         employment_type=employment_words(posting.get("employmentType"), text),
                         raw_meta={"source": "career page", "structured": True})
        title = self._heading(soup)
        text = self._text(soup)
        return JobAd(url=url, title=title, employer=employer, full_text=text, location=place_of(url, text),
                     employment_type=employment_words(None, text), raw_meta={"source": "career page", "structured": False})

    @staticmethod
    def _heading(soup: BeautifulSoup) -> str:
        heading = soup.find("h1")
        if heading and _clean(heading.get_text(" ")):
            return _clean(heading.get_text(" "))
        return _clean(soup.title.get_text(" ") if soup.title else "")

    @staticmethod
    def _text(soup: BeautifulSoup) -> str:
        for tag in soup(["script", "style", "noscript", "template", "nav", "header", "footer", "form"]):
            tag.decompose()
        main = soup.find("main") or soup.find("article") or soup.body or soup
        return main.get_text("\n", strip=True)
