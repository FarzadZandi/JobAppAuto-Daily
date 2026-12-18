"""How to apply for a job without the Arbeitsagentur CAPTCHA (HQ, 13 Dec late, item 1). No model is used.

Order of use, for every job before it is classed:
1. the employer's or partner's own form: the ad's "Externe Seite öffnen" link (external_url), a career or apply link
   in the ad's text, or the job found on the employer's own career pages (from the homepage the Arbeitsagentur page
   shows publicly, never from its contact block behind the CAPTCHA);
2. an e-mail draft to the application address the ad (or the employer's career page) gives;
3. the Arbeitsagentur page itself, last: a CAPTCHA is expected there, so the job waits for her.

``python -m jobfilter apply-routes`` runs this over the open packages and stores what it finds in application.json
(external_url with external_source, or apply_email with apply_email_source)."""
from __future__ import annotations

import json
import re
from html import unescape
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping
from urllib.parse import urljoin, urlsplit

JOB_BOARD = re.compile(r"(^|\.)(arbeitsagentur|empfehlungsbund|stepstone|indeed|xing|linkedin|monster|kimeta|jobware|"
                       r"stellenanzeigen|meinestadt|jobrapido|glassdoor|kununu)\.", re.I)
CAREER = re.compile(r"karriere|career|jobs?\b|jobs\.|bewerb|apply|stellen|recruit|personio|softgarden|join\.com|"
                    r"successfactors|workday|smartrecruiters|greenhouse|lever\.co|onlyfy|d\.vinci|dvinci", re.I)
# A page of one job (not a list of all jobs): an id or the job's words in the path, or an ATS job link.
JOB_PAGE = re.compile(r"/(?:job|jobs|stelle|stellen|stellenangebot|position|vacanc|offer|ausschreibung)[s]?/[^/?#]*[\w-]{6,}|"
                      r"\d{4,}|personio\.\w+/job/|softgarden\.io/job/|join\.com/companies/[^/]+/\d+|"
                      r"/apply|/bewerb", re.I)
_ANY_ADDRESS = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_APPLY_WORDS = re.compile(r"bewerb|unterlagen|lebenslauf|anschreiben|apply|application|cv\b|e-?mail an|per (?:e-?)?mail",
                          re.I)
# A contact block of the ad ("Lea Probe | Recruiting | lea.probe@beispiel.de", "Ihr Ansprechpartner"): its address
# takes applications too when the ad names no other.
_CONTACT_WORDS = re.compile(r"ansprechpart|kontakt|recruit|personal|human resources|\bhr\b|talent|fragen|melde dich|"
                            r"meld dich|wende dich|wenden sie sich|ihr weg zu uns|interesse", re.I)
_NOT_APPLY = re.compile(r"^(?:datenschutz|privacy|dsb|noreply|no-reply|presse|press|newsletter|support|webmaster|info@?"
                        r"(?=.*datenschutz))", re.I)
_HELP_NEAR = re.compile(r"bei fragen|fragen zum|r(?:ü|ue)ckfragen|hilft (?:dir|ihnen)|erreichst (?:du )?uns|"
                        r"erreichen sie uns", re.I)
_PRIVACY_NEAR = re.compile(r"datenschutz|privacy|dsgvo|betroffenenrecht|"
                           # the disability representative or works council takes no applications (an employer,
                           # 2026-12-18: "Die Schwerbehindertenvertretung ( sbv@beispiel.example ) unterstützt Dich")
                           r"schwerbehindertenvertret|\bsbv\b|betriebsrat|gleichstellungsbeauftragt", re.I)


def clean_address(value: object) -> str:
    address = str(value or "").strip().removeprefix("mailto:").split("?")[0].strip().strip("<>.,;:")
    if not re.fullmatch(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", address) or address.lower().endswith("arbeitsagentur.de"):
        return ""
    return address


def email_in_text(text: object) -> tuple[str, str]:
    """(address, how): an address with a word about applying near it, else one in a contact block. Privacy, press
    and no-reply addresses never count; ("", "") when there is none."""
    value = " ".join(str(text or "").split())
    contact = near = ""
    for match in _ANY_ADDRESS.finditer(value):
        address = clean_address(match.group(0))
        if not address or _NOT_APPLY.match(address):
            continue
        before, after = value[max(0, match.start() - 120):match.start()], value[match.end():match.end() + 40]
        if _PRIVACY_NEAR.search(before[-40:]):
            continue
        # A help line for questions is no application address (an employer, 2026-12-18: "HR Services hilft Dir bei
        # Fragen zum Bewerbungsprozess ... per E-Mail über hr-hilfe@..."), nor a word cut in two before it ("ü ber").
        if _HELP_NEAR.search(before[-120:]) or re.search(r"(?:^|\s)\w$", before):
            continue
        # An address after the words about applying wins over one that only stands before them (an employer,
        # 2026-12-18: "Kontakt Erika Beispiel e.beispiel@... Bewirb dich gerne unter: bewerbung@...").
        if _APPLY_WORDS.search(before[-80:]):
            return address, "application address in the ad"
        if not near and _APPLY_WORDS.search(before + " " + after):
            near = address
        if not contact and _CONTACT_WORDS.search(value[max(0, match.start() - 160):match.start()] + " " + after):
            contact = address
    if near:
        return near, "application address in the ad"
    return (contact, "contact in the ad") if contact else ("", "")


def links_in_text(text: object) -> list[str]:
    """Career and apply links in the ad's text, never a job board's page."""
    found = []
    for link in re.findall(r"(?:https?://|www\.)[^\s<>\"')\]]+", str(text or "")):
        link = link.rstrip(".,;:")
        link = link if link.startswith("http") else "https://" + link
        host = urlsplit(link).netloc
        if host and CAREER.search(link) and not JOB_BOARD.search(host) and link not in found:
            found.append(link)
    return found


def aa_public(html: str) -> dict[str, str]:
    """What the public Arbeitsagentur job page says about the employer (its page state, no CAPTCHA): the partner's
    or employer's own job link (externeUrl) and the employer's homepage."""
    start = html.find('id="ng-state"')
    if start < 0:
        return {}
    start = html.find(">", start) + 1
    end = html.find("</script>", start)
    try:
        detail = json.loads(html[start:end]).get("jobdetail") or {}
    except ValueError:
        return {}
    homepage = _site(detail.get("allianzpartnerUrl"))
    for item in ((detail.get("arbeitgeberdarstellung") or {}).get("links") or []) if isinstance(
            detail.get("arbeitgeberdarstellung"), dict) else []:
        if not homepage and str(item.get("art") or "").casefold() == "homepage":
            homepage = _site(item.get("url"))
    return {"external": str(detail.get("externeUrl") or ""), "homepage": homepage}


def _site(value: object) -> str:
    """An employer's homepage as a full address ("www.dis-ag.com" -> "https://www.dis-ag.com"); never the
    Arbeitsagentur's own site (its ads without an employer page name it as the homepage)."""
    text = str(value or "").strip()
    if not text:
        return ""
    if not re.match(r"https?://", text, re.I):
        text = "https://" + text.lstrip("/")
    return "" if urlsplit(text).netloc.lower().endswith("arbeitsagentur.de") else text


def _anchors(html: str, base: str) -> list[tuple[str, str]]:
    found = []
    for match in re.finditer(r"<a\b[^>]*href\s*=\s*[\"']([^\"'#]+)[\"'][^>]*>(.*?)</a>", html, re.I | re.S):
        href, label = match.group(1).strip(), re.sub(r"<[^>]+>", " ", match.group(2))
        label = " ".join(unescape(label).split())
        found.append((urljoin(base, unescape(href)), label))
    return found


def _same_site(link: str, homepage: str) -> bool:
    def root(url: str) -> str:
        parts = urlsplit(url).netloc.lower().removeprefix("www.").split(".")
        return ".".join(parts[-2:])
    return root(link) == root(homepage)


ATS_HOST = re.compile(r"personio|softgarden|join\.com|successfactors|workday|smartrecruiters|greenhouse|lever\.co|"
                      r"onlyfy|dvinci|d-vinci|rexx|recruitee|bite\.|concludis|umantis|haufe|zvoove|jobs\.", re.I)


def find_on_site(homepage: str, title: str, fetch: Callable[[str], str], *, pages: int = 3) -> dict[str, str]:
    """The job on the employer's own site, model-free: the homepage's career link, then on up to ``pages`` career
    pages a link whose text names the ad's title. Also an application address shown there (a mailto with a word
    about applying). Returns {"form": url, "email": address, "how": ...} with what was found."""
    from .manual_links import title_match_ratio
    if not homepage.startswith("http"):
        return {}
    try:
        html = fetch(homepage)
    except Exception:  # noqa: BLE001 - an employer site that does not answer: nothing found
        return {}
    queue = [link for link, label in _anchors(html, homepage)
             if (CAREER.search(link) or CAREER.search(label)) and (_same_site(link, homepage) or ATS_HOST.search(link))]
    seen, email = set(), ""
    best = ("", 0.0)
    for page in list(dict.fromkeys(queue))[:pages]:
        if page in seen:
            continue
        seen.add(page)
        try:
            body = fetch(page)
        except Exception:  # noqa: BLE001
            continue
        for link, label in _anchors(body, page):
            if link.lower().startswith("mailto:") and not email:
                around = label + " " + link
                address = clean_address(link)
                if address and (_APPLY_WORDS.search(around) or re.match(r"(?:bewerbung|jobs?|karriere|career|hr|personal)",
                                                                       address, re.I)):
                    email = address
                continue
            ratio = title_match_ratio(title, label) if label else 0.0
            if ratio > best[1] and link.startswith("http"):
                best = (link, ratio)
    result: dict[str, str] = {}
    if best[1] >= 0.75:
        result.update(form=best[0], how="the job on the employer's career page")
    if email:
        result["email"] = email
    return result


def classify(manifest: Mapping[str, Any], ad_text: object = "") -> tuple[str, str, str]:
    """(route, target, why) in the order of use: ("form", link, why), ("email", address, why) or
    ("aa", url, why). Nothing is fetched here."""
    external = str(manifest.get("external_url") or "").strip()
    stored = clean_address(manifest.get("apply_email"))
    if stored:
        # Kept only when no form was found to go on to (the extension on the employer's page, or the employer's
        # career page here): then the draft, never both.
        return "email", stored, str(manifest.get("apply_email_source") or "the address found for this job")
    if external and JOB_BOARD.search(urlsplit(external).netloc.lower()):
        # The partner link is only a job board (XING) and the ad names its own application address (real run
        # 2026-12-18, an employer: "senden Sie Ihre Bewerbungsunterlagen an karriere@..."; the form session ended in the
        # company's contact form): the employer's address wins.
        address, how = email_in_text(ad_text)
        if address:
            return "email", address, how
    if external:
        return "form", external, str(manifest.get("external_source") or "the ad's own link (Externe Seite öffnen)")
    for link in links_in_text(ad_text):
        return "form", link, "a career or apply link in the ad"
    url = str(manifest.get("application_url") or manifest.get("url") or "")
    host = urlsplit(url).netloc.lower()
    if host and not JOB_BOARD.search(host):
        return "form", url, "the employer's own job page"
    address, how = email_in_text(ad_text)
    if address:
        return "email", address, how
    if host.endswith("arbeitsagentur.de"):
        return "aa", url, "only an Arbeitsagentur link: CAPTCHA expected"
    return "form", url, "the job board's page"


def ad_of(folder: Path) -> str:
    for name in ("stellenanzeige.txt",):
        try:
            return (folder / name).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
    return ""


def discover(packages: Iterable[Path], fetch: Callable[[str], str] | None = None, *,
             write: bool = True) -> list[dict[str, Any]]:
    """Every open package's route; with ``fetch``, the public Arbeitsagentur page and the employer's site are read
    for a job that has only the Arbeitsagentur page so far, and what is found is stored in application.json."""
    from .safeio import atomic_write_json
    rows = []
    for folder in packages:
        path = folder / "application.json"
        try:
            manifest = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if manifest.get("submission_status") in {"submitted", "skipped", "expired"}:
            continue
        ad = ad_of(folder)
        before = classify(manifest, ad)
        found: dict[str, str] = {}
        if before[0] == "aa" and fetch is not None:
            try:
                public = aa_public(fetch(before[1]))
            except Exception:  # noqa: BLE001 - the page did not answer: stays as it is
                public = {}
            if public.get("external") and not JOB_BOARD.search(urlsplit(public["external"]).netloc):
                found = {"form": public["external"], "how": "the partner link on the Arbeitsagentur page"}
            elif public.get("homepage"):
                found = find_on_site(public["homepage"], str(manifest.get("title") or ""), fetch)
                found.setdefault("homepage", public["homepage"])
            changed = False
            if found.get("form"):
                manifest["external_url"], manifest["external_source"] = found["form"], found.get("how", "")
                changed = True
            elif found.get("email"):
                manifest["apply_email"], manifest["apply_email_source"] = found["email"], "the employer's career page"
                changed = True
            if "arbeitsagentur.de" in str(manifest.get("employer_homepage") or ""):
                manifest.pop("employer_homepage", None)
                changed = True
            if found.get("homepage") and manifest.get("employer_homepage") != found["homepage"]:
                manifest["employer_homepage"] = found["homepage"]
                changed = True
            if changed and write:
                atomic_write_json(path, manifest)
        after = classify(manifest, ad)
        rows.append({"id": str(manifest.get("application_id") or folder.name[:12]), "before": before[0],
                     "after": after[0], "target": after[1], "why": after[2],
                     "homepage": str(manifest.get("employer_homepage") or "")})
    return rows


def summary(rows: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    rows = [row for row in rows if row.get("before") == "aa"]
    return {"captcha_before": len(rows), "now_form": sum(row["after"] == "form" for row in rows),
            "now_email": sum(row["after"] == "email" for row in rows), "stay": sum(row["after"] == "aa" for row in rows)}


BOARDS = {"arbeitsagentur.de": "Bundesagentur für Arbeit (Jobbörse)", "yourfirm.de": "yourfirm.de",
          "stellenanzeigen.de": "stellenanzeigen.de", "stepstone.de": "StepStone", "indeed.com": "Indeed",
          "indeed.de": "Indeed", "linkedin.com": "LinkedIn", "xing.com": "XING", "empfehlungsbund.de": "Empfehlungsbund",
          "jobexport.de": "jobexport.de", "finest-jobs.com": "finest-jobs.com", "meinestadt.de": "meinestadt.de",
          "kimeta.de": "kimeta.de", "jobware.de": "Jobware", "monster.de": "Monster"}


def ad_source(manifest: Mapping[str, Any]) -> str:
    """Where she found the job, for "Wie sind Sie auf uns aufmerksam geworden?" (HQ 13 Dec night, 4a): the partner
    board that carries the form, else the board of the ad, else the employer's own career page."""
    def board(url: object) -> str:
        host = urlsplit(str(url or "")).netloc.lower().removeprefix("www.")
        return next((name for domain, name in BOARDS.items() if host == domain or host.endswith("." + domain)), "")
    external = str(manifest.get("external_url") or "")
    if board(external):
        return board(external)
    for key in ("url", "manual_original_url", "application_url"):
        if board(manifest.get(key)):
            return board(manifest.get(key))
    return "Karriereseite des Unternehmens"
