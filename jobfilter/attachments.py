"""Attachments: what each file and page range in ``Job App Docs/Attachements`` is.

The person puts every attachment into one folder (guide stage 1). ``classify_folder`` reads each file page by page
and proposes one entry per document: file, page range, category, kind, title, issuer, date and language. Rules come
first (German and English titles and phrases, page markers); a page they cannot decide, and every scanned page without
text, stays ``unclear`` and the guide chat decides it with the person (``set_document``). The person confirms the list
(``confirm_documents``); only confirmed entries are ever sent.

The categories are the same for everyone (Farzad, 2026-12-02):

  certificates  Zeugnisse und Zertifikate: degree, transcript, school, language and other certificates, enrolment
  references    Arbeitszeugnisse: work and internship references, letters of recommendation
  other         Weitere Unterlagen: anything else the person wants employers to get
  id            Ausweis und Aufenthaltstitel (restricted): ID card, passport, residence card or visa
  cv, letter    a CV or a cover letter in the folder: never sent as an attachment (the app makes its own per job)
  skip          pages the person decided not to send (a blank back page, a duplicate)
  unclear       not decided yet

Restricted documents (``id``) keep no text, issuer, date or language in the index, are never read for facts, never
part of a combined file, and go only into a form field that explicitly asks for that document, after the person
allowed it for that document (``upload: true``).

Nothing here uses the network or a model.
"""
from __future__ import annotations

import hashlib
import io
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Iterable, Mapping, Sequence

import yaml
from .safeio import discard as _discard, move as _move

INDEX_VERSION = 1
INDEX_NAME = "anlagen.yaml"
FOLDER_NAME = "Attachements"
SUPPORTED = {".pdf": "pdf", ".jpg": "image", ".jpeg": "image", ".png": "image"}
IGNORED = {"thumbs.db", "desktop.ini", ".ds_store"}

# Categories in the order of the combined attachments file: education first, always (Farzad, 2026-12-02).
UPLOAD_CATEGORIES = ("certificates", "references", "other")
RESTRICTED = "id"
PERSON_CATEGORIES = (*UPLOAD_CATEGORIES, RESTRICTED, "cv", "letter", "skip")
CATEGORIES = (*PERSON_CATEGORIES, "unclear")
CATEGORY_LABELS = {
    "certificates": "Zeugnisse und Zertifikate", "references": "Arbeitszeugnisse", "other": "Weitere Unterlagen",
    "id": "Ausweis und Aufenthaltstitel", "cv": "Lebenslauf", "letter": "Anschreiben", "skip": "nicht senden",
    "unclear": "unklar",
}
# Kinds: the finer type of a document, for its title, the order inside its category and, for restricted documents,
# the form fields that may get it. German labels are what employers see in file names.
KINDS: dict[str, tuple[str, str]] = {
    "degree": ("certificates", "Abschlusszeugnis"),
    "transcript": ("certificates", "Notenspiegel"),
    "school": ("certificates", "Schulzeugnis"),
    "language": ("certificates", "Sprachzertifikat"),
    "certificate": ("certificates", "Zertifikat"),
    "enrolment": ("certificates", "Immatrikulationsbescheinigung"),
    "reference": ("references", "Arbeitszeugnis"),
    "passport": ("id", "Reisepass"),
    "id_card": ("id", "Personalausweis"),
    "residence": ("id", "Aufenthaltstitel"),
    "cv": ("cv", "Lebenslauf"),
    "letter": ("letter", "Anschreiben"),
}
KIND_ORDER = ("degree", "transcript", "school", "language", "certificate", "enrolment", "reference")
RESTRICTED_KINDS = ("passport", "id_card", "residence")
# The enrolment certificate is sent only while the person studies (as enrolment_attachment_names before).
ENROLMENT_STATUSES = frozenset({"enrolled", "graduating", "exams_done"})

INDEX_HEADER = """\
# Attachment index (Anlagen): what each file in Job App Docs/Attachements holds, page by page.
# Written by: python3 tools/attachments.py classify "Job App Docs"; the person's decisions with set and confirm.
# files:      every file of the folder with its number of pages and a fingerprint (a changed file is read again)
# documents:  one entry per document
#   pages       page range in the file ("1-2", "3")
#   category    certificates = Zeugnisse und Zertifikate, references = Arbeitszeugnisse, other = Weitere Unterlagen,
#               id = Ausweis und Aufenthaltstitel (restricted), cv, letter (never sent as attachments),
#               skip (not sent), unclear (not decided yet)
#   kind        degree, transcript, school, language, certificate, enrolment, reference, passport, id_card,
#               residence, cv, letter (empty when unknown)
#   title, issuer, date (YYYY-MM-DD), language: as read by the rules or told by the person; empty for id documents
#   text        false = scanned pages without text
#   decided_by  rules or person
#   confirmed   date the person confirmed the entry; only confirmed entries are ever sent
#   upload      id documents only: true = the person allowed it for a form field that explicitly asks for it
"""


class AttachmentError(ValueError):
    pass


# ------------------------------------------------------------------------------------------------ text helpers

def fold(text: str) -> str:
    """Lower case without umlauts and accents ("Prüfung" -> "pruefung"), one space between words."""
    text = str(text or "")
    for source, target in (("ß", "ss"), ("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("Ä", "Ae"), ("Ö", "Oe"), ("Ü", "Ue")):
        text = text.replace(source, target)
    text = "".join(char for char in unicodedata.normalize("NFKD", text) if not unicodedata.combining(char))
    return re.sub(r"\s+", " ", text).strip().lower()


def _lines(text: str) -> list[str]:
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", str(text or ""))  # a word broken at the line end
    return [line for line in (re.sub(r"\s+", " ", raw).strip() for raw in text.splitlines()) if line]


@dataclass
class PageView:
    number: int
    raw: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.folded = [fold(line) for line in self.raw]
        self.body = " ".join(self.folded)
        self.has_text = len(re.findall(r"[^\W\d_]", self.body)) >= 25

    @property
    def head(self) -> list[tuple[str, str]]:
        """Short lines at the top of the page, where titles stand (raw, folded)."""
        return [(raw, folded) for raw, folded in zip(self.raw[:15], self.folded[:15]) if len(folded) <= 80]


def file_pages(path: str | Path) -> list[PageView]:
    """The text of every page. Images are one page without text; a protected PDF raises AttachmentError."""
    path = Path(path)
    kind = SUPPORTED.get(path.suffix.casefold())
    if kind == "image":
        return [PageView(1, [])]
    if kind != "pdf":
        raise AttachmentError(f"{path.name}: not a PDF, JPG or PNG; save it as PDF")
    from pypdf import PdfReader
    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted and not reader.decrypt(""):
            raise AttachmentError(f"{path.name}: protected PDF; save an unprotected copy")
        pages = list(reader.pages)
    except AttachmentError:
        raise
    except Exception as error:  # a broken file is reported, never fatal for the others
        raise AttachmentError(f"{path.name}: cannot be read as PDF ({str(error)[:80]})") from error
    views = []
    for number, page in enumerate(pages, 1):
        try:
            text = page.extract_text() or ""
        except Exception:
            text = ""
        views.append(PageView(number, _lines(text)))
    return views


def sha256(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


# ------------------------------------------------------------------------------------------------ rules
# Patterns work on folded text. Title patterns count on the short lines at the top of a page (10 = names the kind,
# 4 = a general word such as "Zertifikat"); body patterns anywhere on the page (3 each, 2 for letter phrases).

TITLE_RULES: dict[str, list[tuple[str, int]]] = {
    "passport": [(r"\breisepass\b", 10), (r"\bpassport\b", 10), (r"\bpasseport\b", 10), (r"\bpasaporte\b", 10),
                 (r"\bpassaporto\b", 10)],
    "id_card": [(r"\bpersonalausweis\b", 10), (r"\bidentity card\b", 10), (r"\bidentitaetskarte\b", 10),
                (r"\bcarte (?:nationale )?d.?identite\b", 10), (r"\bnational id(?:entity)? card\b", 10),
                (r"\bid[ -]card\b", 10)],
    "residence": [(r"\baufenthaltstitel\b", 10), (r"\baufenthaltserlaubnis\b", 10), (r"\bniederlassungserlaubnis\b", 10),
                  (r"\berlaubnis zum daueraufenthalt\b", 10), (r"\bblaue karte\b", 10), (r"\bblue card\b", 10),
                  (r"\bfiktionsbescheinigung\b", 10), (r"\baufenthaltsgestattung\b", 10), (r"\bduldung\b", 10),
                  (r"\bresidence (?:permit|card|title)\b", 10), (r"\bvisum\b", 10), (r"\bvisa\b", 10),
                  (r"\bwork permit\b", 10), (r"\barbeitserlaubnis\b", 10), (r"\bbeschaeftigungserlaubnis\b", 10),
                  (r"\bzusatzblatt\b", 10)],
    "reference": [(r"\barbeitszeugnis", 10), (r"\bzwischenzeugnis", 10), (r"\bendzeugnis\b", 10),
                  (r"\bpraktikumszeugnis", 10), (r"\bpraktikumsbescheinigung", 10), (r"\bdienstzeugnis", 10),
                  (r"\bausbildungszeugnis", 10), (r"\b(?:qualifiziertes|einfaches) (?:arbeits)?zeugnis\b", 10),
                  (r"\bempfehlungsschreiben\b", 10), (r"\breferenzschreiben\b", 10), (r"\bletter of recommendation\b", 10),
                  (r"\brecommendation letter\b", 10), (r"\breference letter\b", 10), (r"\bletter of reference\b", 10),
                  (r"\bcertificate of (?:employment|service)\b", 10), (r"\bemployment certificate\b", 10),
                  (r"\bexperience certificate\b", 10), (r"\bwork(?:ing)? certificate\b", 10),
                  (r"\bto whom it may concern\b", 10), (r"\barbeitsbescheinigung\b", 10), (r"\btaetigkeitsnachweis\b", 10),
                  (r"\bbeschaeftigungsnachweis\b", 10), (r"\btaetigkeitsbescheinigung\b", 10)],
    "degree": [(r"\b(?:bachelor|master|diplom|magister|staatsexamens?)(?:zeugnis|urkunde)\b", 10),
               (r"\babschlusszeugnis\b", 10), (r"\bpromotionsurkunde\b", 10), (r"\bpruefungszeugnis\b", 10),
               (r"\b(?:gesellen|facharbeiter|meister|kaufmannsgehilfen)brief\b", 10),
               (r"\bzeugnis ueber (?:die|den|das) (?:bachelor|master|diplom|magister|abschluss|staats|erwerb)", 10),
               (r"\b(?:degree|graduation) certificate\b", 10), (r"\bcertificate of (?:graduation|degree)\b", 10),
               (r"\bdiploma supplement\b", 10), (r"\b(?:bachelor|master) of (?:science|arts|engineering|laws|education|business)", 10),
               (r"\bdiploma\b", 4), (r"\burkunde\b", 4)],
    "transcript": [(r"\bnotenspiegel\b", 10), (r"\bnotenuebersicht\b", 10), (r"\bleistungsuebersicht\b", 10),
                   (r"\bleistungsnachweis\b", 10), (r"\btranscript of records\b", 10), (r"\btranscript\b", 10),
                   (r"\bdatenabschrift\b", 10), (r"\bnotenauszug\b", 10), (r"\bacademic record\b", 10),
                   (r"\bgrade report\b", 10), (r"\bleistungsspiegel\b", 10), (r"\bnotenbescheinigung\b", 10),
                   (r"\bleistungsbescheinigung\b", 10), (r"\bpruefungsuebersicht\b", 10),
                   (r"\bbescheinigung ueber (?:die )?(?:bisher )?(?:erbrachten )?(?:pruefungs|studien)?leistungen\b", 10)],
    "school": [(r"\babiturzeugnis\b", 10), (r"\bzeugnis der (?:allgemeinen |fachgebundenen )?hochschulreife\b", 10),
               (r"\b(?:allgemeine|fachgebundene) hochschulreife\b", 10), (r"\bfachhochschulreife\b", 10),
               (r"\bmittlere[nr]? (?:schulabschluss|reife)\b", 10), (r"\b(?:real|haupt)schulabschluss\b", 10),
               (r"\b(?:reife|matura|schul|jahres|halbjahres)zeugnis\b", 10), (r"\bschool leaving certificate\b", 10),
               (r"\bhigh school diploma\b", 10), (r"\bsecondary school (?:certificate|diploma)\b", 10)],
    "language": [(r"\bsprachzertifikat\b", 10), (r"\bsprachnachweis\b", 10), (r"\bgoethe[- ]zertifikat\b", 10),
                 (r"\btestdaf\b", 10), (r"\btelc\b", 10), (r"\bdsh\b", 10), (r"\bdeutsche sprachpruefung\b", 10),
                 (r"\bielts\b", 10), (r"\btoefl\b", 10), (r"\bcambridge (?:english|certificate|assessment)\b", 10),
                 (r"\bunicert\b", 10), (r"\bdelf\b", 10), (r"\bdalf\b", 10), (r"\bdele\b", 10),
                 (r"\blanguage certificate\b", 10), (r"\btest report form\b", 10), (r"\bzertifikat deutsch\b", 10),
                 (r"\boesd\b", 10), (r"\bdeutsches sprachdiplom\b", 10), (r"\bsprachpruefung\b", 10),
                 (r"\blanguage test\b", 10)],
    "enrolment": [(r"\bimmatrikulationsbescheinigung\b", 10), (r"\bstudienbescheinigung\b", 10),
                  (r"\beinschreibe?bescheinigung\b", 10), (r"\bstudierendenbescheinigung\b", 10),
                  (r"\bsemesterbescheinigung\b", 10), (r"\bimmatrikulationsnachweis\b", 10),
                  (r"\bcertificate of enrol?lment\b", 10), (r"\benrol?lment (?:certificate|verification)\b", 10),
                  (r"\bproof of enrol?lment\b", 10), (r"\bstudent status certificate\b", 10)],
    "certificate": [(r"\bteilnahme(?:bescheinigung|zertifikat|bestaetigung)\b", 10), (r"\bschulungsnachweis\b", 10),
                    (r"\bkursbescheinigung\b", 10), (r"\bweiterbildungszertifikat\b", 10),
                    (r"\bcertificate of (?:completion|participation|achievement|attendance|accomplishment)\b", 10),
                    (r"\bstatement of accomplishment\b", 10), (r"\bweiterbildung\b", 6), (r"\bfortbildung\b", 6),
                    (r"\bcertification\b", 6), (r"\bzertifikat\b", 4), (r"\bcertificate\b", 4), (r"\bnachweis\b", 4)],
    "cv": [(r"\blebenslauf\b", 10), (r"\bcurriculum vitae\b", 10), (r"\bresume\b", 10), (r"^cv$", 10)],
    "letter": [(r"\banschreiben\b", 10), (r"\bmotivationsschreiben\b", 10), (r"\bcover letter\b", 10),
               (r"\bbewerbung (?:als|um|auf|fuer)\b", 10), (r"\bmotivation letter\b", 10), (r"\bletter of motivation\b", 10),
               (r"\bapplication for (?:the )?(?:position|role|job)\b", 10)],
}
# "Zeugnis" alone and "Bescheinigung" alone name more than one kind: the body decides.
SHARED_TITLES: list[tuple[str, tuple[str, ...], int]] = [
    (r"^(?:\w+ )?zeugnis(?:se)?$|^zeugnis\b", ("reference", "degree", "school"), 4),
    (r"^bescheinigung\b|^bestaetigung\b", ("enrolment", "certificate", "reference"), 3),
]
BODY_RULES: dict[str, list[tuple[str, int]]] = {
    "reference": [(r"\b(?:war|ist) (?:vom|seit dem|seit) .{0,60}\b(?:in unserem|in unserer|bei uns|in der|bei der)\b", 3),
                  (r"\btrat (?:am|zum) .{0,40}\b(?:in unser|in die|bei uns)", 3),
                  (r"\bzu (?:ihren|seinen) (?:wesentlichen )?(?:aufgaben|taetigkeiten|hauptaufgaben|aufgabengebieten)\b", 3),
                  (r"\b(?:zu unserer|zur) (?:vollsten |vollen |vollkommenen |groessten )?zufriedenheit\b", 3),
                  (r"\bbedauern (?:ihr|sein|ihren|seinen) ausscheiden\b", 3), (r"\bverlaesst unser (?:unternehmen|haus)\b", 3),
                  (r"\bauf (?:eigenen|ihren|seinen) wunsch\b", 3), (r"\b(?:ihrem|seinem) weiteren (?:beruflichen )?(?:lebens)?weg\b", 3),
                  (r"\bwuenschen (?:ihr|ihm) .{0,60}\b(?:alles gute|viel erfolg|erfolg)\b", 3),
                  (r"\bverhalten gegenueber (?:vorgesetzten|kollegen)", 3),
                  (r"\b(?:has|had) been (?:employed|working) (?:with|at|for|in|by)\b", 3), (r"\bworked (?:for|with|at) (?:us|our)\b", 3),
                  (r"\bwe wish (?:him|her|them)\b", 3), (r"\b(?:his|her|their) (?:duties|responsibilities|tasks) (?:included|were|comprised)\b", 3),
                  (r"\bi (?:highly |strongly |warmly )?recommend\b", 3), (r"\brecommend (?:him|her|them)\b", 3)],
    "degree": [(r"\bakademischen grad\b", 3), (r"\bverleiht\b.{0,80}\bgrad\b", 3), (r"\bgesamtnote\b", 3),
               (r"\boverall grade\b", 3), (r"\bconfer(?:s|red)\b", 3), (r"\bawarded the degree\b", 3),
               (r"\b(?:pruefung|abschlusspruefung)\b.{0,60}\bbestanden\b", 3), (r"\bwith (?:distinction|honou?rs)\b", 3),
               (r"\bmit auszeichnung\b", 3), (r"\b(?:master|bachelor)arbeit\b|\babschlussarbeit\b|\bthesis\b", 2)],
    "transcript": [(r"\bects\b", 3), (r"\bleistungspunkte\b", 3), (r"\bcredit points\b", 3), (r"\bcredits\b", 3),
                   (r"\bmodulnote\b|\bmodule\b", 2), (r"\bpruefungsleistung", 3), (r"\bdurchschnittsnote\b|\bnotendurchschnitt\b", 3),
                   (r"\bgrade point average\b|\bgpa\b", 3)],
    "school": [(r"\bgymnasium\b", 3), (r"\bschuljahr\b", 3), (r"\boberstufe\b", 3), (r"\bqualifikationsphase\b", 3),
               (r"\bleistungskurs", 3), (r"\babiturpruefung\b", 3), (r"\bschulleiter(?:in)?\b", 3)],
    "language": [(r"\beuropaeischen referenzrahmen", 3), (r"\bcommon european framework\b", 3), (r"\bcefr\b", 3),
                 (r"\b(?:niveau|niveaustufe|level|stufe) [abc][12]\b", 3), (r"\bhoerverstehen\b|\bleseverstehen\b", 3),
                 (r"\b(?:schriftlicher|muendlicher) ausdruck\b", 3), (r"\bband score\b", 3),
                 (r"\blistening\b.{0,80}\breading\b", 3)],
    "enrolment": [(r"\b(?:ist|wird|war) .{0,80}\b(?:immatrikuliert|eingeschrieben)\b", 3), (r"\bis (?:currently )?enrol?led\b", 3),
                  (r"\bals ordentliche[rs]? studierende", 3), (r"\b(?:fach|hochschul)semester\b", 3)],
    "certificate": [(r"\b(?:hat|has)\b.{0,80}\berfolgreich\b.{0,60}\bteilgenommen\b", 3), (r"\bsuccessfully completed\b", 3),
                    (r"\berfolgreich absolviert\b", 3), (r"\bcoursera\b|\budemy\b|\bedx\b|\blinkedin learning\b|\bdatacamp\b", 3),
                    (r"\bunterrichtseinheiten\b|\bkursdauer\b|\bstunden umfang\b", 3), (r"\b(?:online-?)?kurs(?:es)?\b|\bcourse\b", 2),
                    (r"\bschulung\b|\bworkshop\b|\bseminar\b", 2)],
    "cv": [(r"\bberufserfahrung\b|\bwork experience\b|\bberuflicher werdegang\b", 3), (r"\bpersoenliche daten\b", 3),
           (r"\b(?:it-?|edv-?|sprach)?kenntnisse\b|\bskills\b", 2)],
    "letter": [(r"\bsehr geehrte\b", 2), (r"\bmit freundlichen gruessen\b", 2), (r"\bdear (?:hiring|sir|madam|recruiting)\b", 2),
               (r"\b(?:kind|best) regards\b", 2), (r"\bbewerbe mich\b", 3), (r"\bi am (?:writing|applying)\b", 3),
               (r"\bfreue mich (?:auf|ueber)\b", 2)],
}
ID_WORDS = re.compile(r"aufenthaltstitel|aufenthaltserlaubnis|reisepass|personalausweis|passport|residence permit|\bvisum\b|\bvisa\b")
TRANSLATION = re.compile(r"\buebersetzung\b|\btranslation\b|\btraduction\b|\btraduccion\b|\btraduzione\b")
MRZ = re.compile(r"^[A-Z0-9<]{28,44}$")
PAGE_OF = re.compile(r"\b(?:seite|page|blatt)\s*(\d{1,2})\s*(?:von|of|/|aus)\s*(\d{1,2})\b")
PAGE_ALONE = re.compile(r"^-\s*(\d{1,2})\s*-$|^(?:seite|page)\s+(\d{1,2})$")
_COMPILED_TITLES = {kind: [(re.compile(pattern), weight) for pattern, weight in rules] for kind, rules in TITLE_RULES.items()}
_COMPILED_BODY = {kind: [(re.compile(pattern), weight) for pattern, weight in rules] for kind, rules in BODY_RULES.items()}
_COMPILED_SHARED = [(re.compile(pattern), kinds, weight) for pattern, kinds, weight in SHARED_TITLES]


@dataclass
class Verdict:
    scores: dict[str, int]       # title weight plus body points per kind
    titles: dict[str, str]       # kind -> the title line that named it (raw)
    title_weights: dict[str, int]
    title_lines: list[tuple[str, str]] = field(default_factory=list)   # (raw line, kind) of every title hit, top first
    restricted: str = ""         # a restricted kind named in the page's title lines or shown by a MRZ
    marker: int | None = None    # page number printed on the page ("Seite 2 von 3")
    mentions_id: bool = False
    translation: bool = False

    def strong_title(self) -> str:
        """The kind a specific title names (weight 10), the highest score first."""
        named = [kind for kind, weight in self.title_weights.items() if weight >= 10]
        return max(named, key=lambda kind: (self.scores[kind], -KIND_PRIORITY.index(kind))) if named else ""

    def body_kind(self) -> str:
        """The kind the page's text points to without a title (at least one phrase)."""
        body = {kind: self.scores[kind] - self.title_weights.get(kind, 0) for kind in self.scores}
        best = max(body, key=lambda kind: (body[kind], -KIND_PRIORITY.index(kind)))
        return best if body[best] >= 3 else ""


KIND_PRIORITY = ("passport", "id_card", "residence", "reference", "enrolment", "language", "school", "transcript", "degree",
                 "certificate", "cv", "letter")


def page_verdict(view: PageView) -> Verdict:
    scores = {kind: 0 for kind in KINDS}
    titles: dict[str, str] = {}
    weights: dict[str, int] = {}
    head = view.head
    title_lines: list[tuple[str, str]] = []
    for raw, line in head:
        for kind, rules in _COMPILED_TITLES.items():
            weight = max((value for pattern, value in rules if pattern.search(line)), default=0)
            if weight:
                title_lines.append((raw, kind))
            if weight > weights.get(kind, 0):
                weights[kind], titles[kind] = weight, raw
    for pattern, kinds, weight in _COMPILED_SHARED:
        line = next((raw for raw, folded in head if pattern.search(folded)), None)
        if line is None:
            continue
        for kind in kinds:
            if weight > weights.get(kind, 0):
                weights[kind], titles[kind] = weight, line
    for kind in KINDS:
        scores[kind] = weights.get(kind, 0) + sum(value for pattern, value in _COMPILED_BODY.get(kind, ()) if pattern.search(view.body))
    restricted = ""
    named = [kind for kind in RESTRICTED_KINDS if weights.get(kind, 0) >= 10]
    if named:
        restricted = max(named, key=lambda kind: scores[kind])
    mrz = [line.replace(" ", "") for line in view.raw if MRZ.match(line.replace(" ", "")) and line.count("<") >= 4]
    if mrz and not restricted:
        restricted = "passport" if mrz[0].startswith("P") else ("residence" if mrz[0].startswith("A") else "id_card")
    marker = None
    for line in view.folded[:3] + view.folded[-3:]:
        found = PAGE_OF.search(line)
        alone = PAGE_ALONE.match(line)
        if found or alone:
            marker = int(found.group(1)) if found else int(alone.group(1) or alone.group(2))
            break
    return Verdict(scores=scores, titles=titles, title_weights=weights, title_lines=title_lines, restricted=restricted,
                   marker=marker,
                   mentions_id=bool(ID_WORDS.search(view.body)) and not restricted,
                   translation=any(TRANSLATION.search(line) for _, line in head))


# ------------------------------------------------------------------------------------------------ segments

@dataclass
class Segment:
    pages: list[PageView]
    verdicts: list[Verdict]
    scanned: bool = False

    @property
    def first(self) -> Verdict:
        return self.verdicts[0]

    def scores(self) -> dict[str, int]:
        total = {kind: 0 for kind in KINDS}
        for verdict in self.verdicts:
            for kind, value in verdict.scores.items():
                total[kind] += value
        return total

    def decision(self) -> tuple[str, str, str]:
        """(category, kind, reason) for the whole segment; reason is set when it stays unclear."""
        if self.scanned:
            return "unclear", "", "scanned page without text: look at the page and ask the person"
        restricted = next((verdict.restricted for verdict in self.verdicts if verdict.restricted), "")
        if restricted:
            return RESTRICTED, restricted, ""
        scores = self.scores()
        ranked = sorted((kind for kind in KINDS if kind not in RESTRICTED_KINDS),
                        key=lambda kind: (scores[kind], -KIND_PRIORITY.index(kind)), reverse=True)
        best = ranked[0]
        if scores[best] < 6:
            return "unclear", "", "no rule fits: ask the person"
        category = KINDS[best][0]
        rival = next((kind for kind in ranked[1:] if KINDS[kind][0] != category), "")
        if rival and scores[best] - scores[rival] < 3:
            return "unclear", "", (f"could be {CATEGORY_LABELS[category]} or {CATEGORY_LABELS[KINDS[rival][0]]}: "
                                   "ask the person")
        return category, best, ""


# Kinds that often run over several pages: a following page without any sign belongs to them.
MULTI_PAGE = frozenset({"reference", "transcript", "degree", "school", "enrolment", "cv", "letter"})


def _continues(segment: Segment, verdict: Verdict) -> bool:
    """Whether a page with text belongs to the document before it."""
    if segment.scanned:
        return False
    current_restricted = next((item.restricted for item in segment.verdicts if item.restricted), "")
    if verdict.restricted or current_restricted:
        # Restricted pages never join another document, and no other page joins them without "Seite 2".
        return verdict.restricted == current_restricted and verdict.marker is not None and verdict.marker >= 2
    if verdict.marker == 1:
        return False
    if verdict.marker is not None and verdict.marker >= 2:
        return True
    category, kind, _ = segment.decision()
    strong = verdict.strong_title()
    if strong:
        # A repeated header on every page of a transcript continues it; any other title starts a document.
        return strong == kind == "transcript"
    if any(0 < weight < 10 for weight in verdict.title_weights.values()) and kind not in ("cv", "letter"):
        return False  # a general title ("Zertifikat", "Zeugnis") at the top of a page starts a document
    body = verdict.body_kind()
    if body:
        return category in ("unclear", KINDS[body][0])
    return kind in MULTI_PAGE or category == "unclear"


def segments(views: Sequence[PageView]) -> list[Segment]:
    result: list[Segment] = []
    for view in views:
        current = result[-1] if result else None
        if not view.has_text:
            if current is not None and current.scanned:
                current.pages.append(view)
                current.verdicts.append(page_verdict(view))
            else:
                result.append(Segment([view], [page_verdict(view)], scanned=True))
            continue
        verdict = page_verdict(view)
        if current is not None and _continues(current, verdict):
            current.pages.append(view)
            current.verdicts.append(verdict)
        else:
            result.append(Segment([view], [verdict]))
    return result


# ------------------------------------------------------------------------------------------------ entry details

INSTITUTION = re.compile(r"universit(?:ä|ae)t|universit(?:y|é|à|ad)|hochschule|akademie|academy|institut|gymnasium|"
                         r"schule\b|school\b|college|kolleg\b|zentrum|centre|center\b|kammer|\bihk\b|verband|"
                         r"lehrstuhl|fakult(?:ä|ae)t|faculty|platform|plattform", re.IGNORECASE)
COMPANY = re.compile(r"\b(?:GmbH & Co\. KG|gGmbH|GmbH|AG|SE|KGaA|KG|UG|OHG|e\. ?V\.|Ltd\.?|Limited|Inc\.?|LLC|plc|S\.A\.|B\.V\.|"
                     r"Pvt\.? Ltd\.?)(?=\W|$)")
COMPANY_IN_TEXT = re.compile(r"((?:[A-ZÄÖÜ][\w&.\-]*\s){1,5}(?:GmbH & Co\. KG|gGmbH|GmbH|AG|SE|KGaA|KG|UG|Ltd\.?|Inc\.?|LLC|plc))(?=\W|$)")
_SEPARATORS = re.compile(r"\s+[·•|]\s+|\s{2,}|\s+[-–]\s+|,\s+")


def _issuer(segment: Segment, category: str) -> str:
    """The institution or employer named at the top of the first page (letterhead), else in its text. Title lines
    are left out ("High school diploma" is no issuer)."""
    if category not in ("certificates", "references", "other"):
        return ""
    view = segment.pages[0]
    titled = set(segment.first.titles.values())
    patterns = (COMPANY, INSTITUTION) if category == "references" else (INSTITUTION, COMPANY)
    for pattern in patterns:
        for raw, _ in view.head:
            if raw in titled or not pattern.search(raw):
                continue
            part = next((piece for piece in _SEPARATORS.split(raw) if pattern.search(piece)), raw)
            return part.strip(" ,;:")[:80]
    if category == "references":
        found = COMPANY_IN_TEXT.search(" ".join(view.raw))
        if found:
            return re.sub(r"^(?:Der|Die|Das|Bei|Firma|Unternehmen|For|At)\s+", "", found.group(1)).strip()[:80]
    return ""


MONTHS = {
    "januar": 1, "jaenner": 1, "februar": 2, "maerz": 3, "april": 4, "mai": 5, "juni": 6, "juli": 7, "august": 8,
    "september": 9, "oktober": 10, "november": 11, "dezember": 12, "january": 1, "february": 2, "march": 3, "may": 5,
    "june": 6, "july": 7, "october": 10, "december": 12,
}
_MONTH = "|".join(sorted(MONTHS, key=len, reverse=True))
DATE_PATTERNS = (
    (re.compile(r"\b(\d{1,2})\.\s?(\d{1,2})\.\s?((?:19|20)\d{2})\b"), "dmy"),
    (re.compile(rf"\b(\d{{1,2}})\.?\s+({_MONTH})\s+((?:19|20)\d{{2}})\b"), "dMy"),
    (re.compile(rf"\b({_MONTH})\s+(\d{{1,2}}),?\s+((?:19|20)\d{{2}})\b"), "Mdy"),
    (re.compile(r"\b((?:19|20)\d{2})-(\d{2})-(\d{2})\b"), "ymd"),
    (re.compile(r"\b(\d{1,2})/(\d{1,2})/((?:19|20)\d{2})\b"), "dmy"),
)
ISSUE_LINE = re.compile(r"\bdatum\b|\bausgestellt\b|\bausstellungsdatum\b|\bdate of issue\b|\bissued\b|\bissue date\b|\bstand\b|\bdate\b")
SIGNATURE_LINE = re.compile(r"^[a-z][a-z .()/-]{1,40},\s*(?:den\s+|am\s+)?\d")
NOT_ISSUE = re.compile(r"geboren|\bborn\b|birth|geburt|gueltig|valid|expir|ablauf|\bbis\b|\buntil\b|\bvom\b|\bfrom\b|\bsince\b|\bseit\b")


def _dates(line: str) -> list[date]:
    found = []
    for pattern, order in DATE_PATTERNS:
        for match in pattern.finditer(line):
            a, b, c = match.groups()
            try:
                if order == "dmy":
                    value = date(int(c), int(b), int(a))
                elif order == "dMy":
                    value = date(int(c), MONTHS[b], int(a))
                elif order == "Mdy":
                    value = date(int(c), MONTHS[a], int(b))
                else:
                    value = date(int(a), int(b), int(c))
            except (ValueError, KeyError):
                continue
            found.append(value)
    return found


def _issue_date(views: Sequence[PageView]) -> str:
    """The date a document was issued: on a "Datum"/"issued" line or a "Musterstadt, 15.04.2025" line, else the
    latest date that is not a birth, validity or employment period date."""
    preferred: list[date] = []
    others: list[date] = []
    for view in views:
        for line in view.folded:
            values = _dates(line)
            if not values:
                continue
            if (ISSUE_LINE.search(line) or SIGNATURE_LINE.match(line)) and not NOT_ISSUE.search(line):
                preferred.extend(values)
            elif not NOT_ISSUE.search(line):
                others.extend(values)
    chosen = preferred or others
    return max(chosen).isoformat() if chosen else ""


STOPWORDS = {
    "de": "der die das und ist nicht mit von fuer wir sie den dem des ein eine zu auf im als auch hat wurde bei sich".split(),
    "en": "the and of to in is for with has was that this on as by from we his her are be".split(),
    "fr": "le la les et des du est pour dans une que qui sur avec au".split(),
    "es": "el los las y que en un una por con para es del se".split(),
    "it": "il le di che un una per con del della sono gli nel".split(),
    "nl": "het een en van ik is dat op te voor met zijn niet".split(),
    "tr": "ve bir bu ile icin olarak olan gibi daha".split(),
}


def _language(views: Sequence[PageView]) -> str:
    text = " ".join(" ".join(view.raw) for view in views)
    letters = re.findall(r"[^\W\d_]", text)
    if not letters:
        return ""
    if sum(1 for char in letters if ord(char) > 0x24F) > len(letters) / 2:
        return "other"  # mostly another script (Arabic, Cyrillic, Persian, CJK, ...)
    words = re.findall(r"[a-z]+", fold(text))
    counts = {code: sum(1 for word in words if word in set(stop)) for code, stop in STOPWORDS.items()}
    best = max(counts, key=lambda code: counts[code])
    return best if counts[best] >= 3 else ""


def _title(segment: Segment, kind: str) -> str:
    """The first title line at the top of the document that names its category, else the kind's German name."""
    if kind in RESTRICTED_KINDS or not kind:
        return KINDS[kind][1] if kind else ""
    category = KINDS[kind][0]
    first = next((raw for raw, named in segment.first.title_lines if KINDS[named][0] == category), "")
    return first.strip(" :")[:90] if first else KINDS[kind][1]


def segment_entry(file_name: str, segment: Segment) -> dict[str, object]:
    category, kind, reason = segment.decision()
    numbers = [view.number for view in segment.pages]
    entry: dict[str, object] = {"file": file_name, "pages": format_pages(numbers), "category": category, "kind": kind}
    notes = [reason] if reason else []
    if category == RESTRICTED or category == "unclear":
        entry.update({"title": KINDS[kind][1] if kind else "", "issuer": "", "date": "", "language": ""})
    else:
        entry.update({"title": _title(segment, kind), "issuer": _issuer(segment, category),
                      "date": _issue_date(segment.pages), "language": _language(segment.pages)})
        if any(verdict.mentions_id for verdict in segment.verdicts):
            notes.append("mentions an ID or residence document: check the pages with the person")
        if any(verdict.translation for verdict in segment.verdicts):
            notes.append("translation")
    entry.update({"text": not segment.scanned, "decided_by": "rules", "confirmed": ""})
    if category == RESTRICTED:
        entry["upload"] = False
    if notes:
        entry["note"] = "; ".join(notes)
    return entry


def classify_file(path: str | Path, name: str | None = None) -> list[dict[str, object]]:
    path = Path(path)
    return [segment_entry(name or path.name, segment) for segment in segments(file_pages(path))]


# ------------------------------------------------------------------------------------------------ page ranges

def format_pages(numbers: Iterable[int]) -> str:
    values = sorted(set(int(number) for number in numbers))
    if not values:
        return ""
    if values != list(range(values[0], values[-1] + 1)):
        raise AttachmentError(f"pages {values} are not one range")
    return str(values[0]) if len(values) == 1 else f"{values[0]}-{values[-1]}"


def parse_pages(text: object) -> list[int]:
    value = str(text or "").strip().replace("–", "-").replace(" ", "")
    found = re.fullmatch(r"(\d+)(?:-(\d+))?", value)
    if not found:
        raise AttachmentError(f"page range {text!r}: write 3 or 3-4")
    start, end = int(found.group(1)), int(found.group(2) or found.group(1))
    if start < 1 or end < start:
        raise AttachmentError(f"page range {text!r}: write 3 or 3-4")
    return list(range(start, end + 1))


def pages_label(entry: Mapping[str, object]) -> str:
    """"S. 3–4" for the person and for sources in the ledger."""
    pages = parse_pages(entry.get("pages"))
    return f"S. {pages[0]}" if len(pages) == 1 else f"S. {pages[0]}–{pages[-1]}"


# ------------------------------------------------------------------------------------------------ the index file

def index_path(docs_dir: str | Path) -> Path:
    return Path(docs_dir) / INDEX_NAME


def folder_files(folder: str | Path) -> tuple[list[Path], list[str]]:
    """Files to index, and names of files of another type (to be saved as PDF)."""
    folder = Path(folder)
    usable: list[Path] = []
    other: list[str] = []
    if not folder.is_dir():
        return usable, other
    from .osutil import nfc_path
    # macOS (2026-12-11): names with umlauts may come back decomposed (NFD); the index, the settings and the person's
    # words use the composed form, so every name is taken in NFC when the file opens under it.
    for path in sorted((nfc_path(item) for item in folder.iterdir()), key=lambda item: item.name.casefold()):
        if not path.is_file() or path.name.casefold() in IGNORED or path.name.startswith(("~$", ".")):
            continue
        if path.suffix.casefold() in SUPPORTED:
            usable.append(path)
        else:
            other.append(path.name)
    return usable, other


def empty_index() -> dict[str, object]:
    return {"version": INDEX_VERSION, "files": [], "documents": []}


def load_index(path: str | Path) -> dict[str, object]:
    path = Path(path)
    if not path.is_file():
        raise AttachmentError(f"{path.name} does not exist yet: run python3 tools/attachments.py classify")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as error:
        raise AttachmentError(f"{path.name} is not valid YAML: {error}") from error
    if not isinstance(data, dict) or not isinstance(data.get("files"), list) or not isinstance(data.get("documents"), list):
        raise AttachmentError(f"{path.name} needs the lists files and documents")
    if data.get("version") != INDEX_VERSION:
        raise AttachmentError(f"{path.name}: unknown version {data.get('version')!r}")
    for entry in data["documents"]:
        if not isinstance(entry, dict):
            raise AttachmentError(f"{path.name}: every document must be key: value pairs")
    for entry in [*data["files"], *data["documents"]]:
        if isinstance(entry, dict) and isinstance(entry.get("file"), str):
            entry["file"] = unicodedata.normalize("NFC", entry["file"])  # an index written with decomposed names
    return data


def save_index(path: str | Path, index: Mapping[str, object]) -> Path:
    from .safeio import write_text_checked
    ordered = {"version": INDEX_VERSION, "files": list(index.get("files") or []), "documents": list(index.get("documents") or [])}
    if index.get("types"):
        ordered["types"] = list(index.get("types") or [])   # the person's named files (jobfilter/attachtypes.py)
    text = INDEX_HEADER + yaml.safe_dump(ordered, allow_unicode=True, sort_keys=False, width=120)
    try:
        write_text_checked(Path(path), text)   # her decisions: saved and read back, or a clear error
    except OSError as error:
        raise AttachmentError(str(error)) from error
    return Path(path)


@dataclass
class ClassifyReport:
    kept: list[str] = field(default_factory=list)       # files read before and unchanged: their entries stay
    read: list[str] = field(default_factory=list)       # files read now
    removed: list[str] = field(default_factory=list)    # files no longer in the folder
    problems: list[str] = field(default_factory=list)   # files that cannot be read or indexed


def classify_folder(docs_dir: str | Path, previous: Mapping[str, object] | None = None
                    ) -> tuple[dict[str, object], ClassifyReport]:
    """Index every file of docs_dir/Attachements. Entries of files that did not change (same fingerprint, also under a
    new name) are kept as they are, with the person's decisions; changed and new files are read again."""
    folder = Path(docs_dir) / FOLDER_NAME
    report = ClassifyReport()
    if not folder.is_dir():
        raise AttachmentError(f"{folder} does not exist: create it and put the attachments in (guide stage 1)")
    old_files = {str(item.get("sha256")): item for item in (previous or {}).get("files") or [] if isinstance(item, dict)}
    old_documents = [entry for entry in (previous or {}).get("documents") or [] if isinstance(entry, dict)]
    index = empty_index()
    usable, other = folder_files(folder)
    for name in other:
        report.problems.append(f"{name}: not a PDF, JPG or PNG; save it as PDF")
    seen_names = set()
    for path in usable:
        fingerprint = sha256(path)
        earlier = old_files.get(fingerprint)
        if earlier is not None:
            entries = [dict(entry, file=path.name) for entry in old_documents if entry.get("file") == earlier.get("file")]
            if entries:
                index["files"].append({"file": path.name, "pages": int(earlier.get("pages") or 0), "sha256": fingerprint})
                index["documents"].extend(entries)
                report.kept.append(path.name)
                seen_names.add(str(earlier.get("file")))
                continue
        try:
            views = file_pages(path)
        except AttachmentError as error:
            report.problems.append(str(error))
            continue
        index["files"].append({"file": path.name, "pages": len(views), "sha256": fingerprint})
        index["documents"].extend(segment_entry(path.name, segment) for segment in segments(views))
        report.read.append(path.name)
    current = {item["file"] for item in index["files"]}
    report.removed = sorted({str(item.get("file")) for item in old_files.values()} - current - seen_names)
    return index, report


# ------------------------------------------------------------------------------------------------ decisions

def _file_entry(index: Mapping[str, object], file_name: str) -> Mapping[str, object]:
    file_name = unicodedata.normalize("NFC", file_name)
    for item in index.get("files") or []:
        if item.get("file") == file_name:
            return item
    raise AttachmentError(f"{file_name} is not in the index: run classify first")


def set_document(index: dict[str, object], file_name: str, pages: str, *, category: str, kind: str = "",
                 title: str | None = None, issuer: str | None = None, date_text: str | None = None,
                 language: str | None = None, upload: bool | None = None, today: str | None = None) -> dict[str, object]:
    """Record the person's decision for exactly these pages of one file. Entries that overlap the range keep their
    pages outside it; the new entry is decided by the person and confirmed today."""
    file_name = unicodedata.normalize("NFC", file_name)
    if category not in PERSON_CATEGORIES:
        raise AttachmentError(f"category {category!r}: use one of {', '.join(PERSON_CATEGORIES)}")
    if kind and (kind not in KINDS or KINDS[kind][0] != category):
        allowed = [name for name, (owner, _) in KINDS.items() if owner == category]
        raise AttachmentError(f"kind {kind!r} does not belong to {category}: use {', '.join(allowed) or 'no kind'}")
    if upload is not None and category != RESTRICTED:
        raise AttachmentError("upload is only for ID and residence documents (category id)")
    if upload and kind not in RESTRICTED_KINDS:
        raise AttachmentError("an ID or residence document needs its kind (passport, id_card or residence) to be offered")
    total = int(_file_entry(index, file_name).get("pages") or 0)
    wanted = parse_pages(pages)
    if wanted[-1] > total:
        raise AttachmentError(f"{file_name} has {total} page(s), not {wanted[-1]}")
    documents = list(index.get("documents") or [])
    kept: list[dict[str, object]] = []
    overlapped: list[dict[str, object]] = []
    for entry in documents:
        if entry.get("file") != file_name:
            kept.append(entry)
            continue
        own = parse_pages(entry.get("pages"))
        if not set(own) & set(wanted):
            kept.append(entry)
            continue
        overlapped.append(entry)
        for part in (sorted(page for page in own if page < wanted[0]), sorted(page for page in own if page > wanted[-1])):
            if part:
                kept.append(dict(entry, pages=format_pages(part)))
    same = overlapped[0] if len(overlapped) == 1 and parse_pages(overlapped[0].get("pages")) == wanted else {}
    keep_details = bool(same) and same.get("category") == category and category != RESTRICTED
    entry: dict[str, object] = {
        "file": file_name, "pages": format_pages(wanted), "category": category,
        "kind": kind or (str(same.get("kind") or "") if same.get("category") == category else ""),
    }
    if category == RESTRICTED:
        entry.update({"title": KINDS[entry["kind"]][1] if entry["kind"] else "", "issuer": "", "date": "", "language": ""})
    else:
        def chosen(value: str | None, key: str) -> str:
            return str(value).strip() if value is not None else (str(same.get(key) or "") if keep_details else "")
        entry.update({"title": chosen(title, "title") or (KINDS[str(entry["kind"])][1] if entry["kind"] else ""),
                      "issuer": chosen(issuer, "issuer"), "date": chosen(date_text, "date"),
                      "language": chosen(language, "language")})
        if entry["date"] and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(entry["date"])):
            raise AttachmentError(f"date {entry['date']!r}: write YYYY-MM-DD")
    entry.update({"text": all(bool(item.get("text", True)) for item in overlapped) if overlapped else True,
                  "decided_by": "person", "confirmed": today or date.today().isoformat()})
    if category == RESTRICTED:
        entry["upload"] = bool(upload) if upload is not None else bool(same.get("upload")) if same.get("category") == RESTRICTED else False
    kept.append(entry)
    order = {item.get("file"): position for position, item in enumerate(index.get("files") or [])}
    kept.sort(key=lambda item: (order.get(item.get("file"), len(order)), parse_pages(item.get("pages"))[0]))
    index["documents"] = kept
    return entry


def confirm_documents(index: dict[str, object], file_name: str = "", pages: str = "", *, today: str | None = None) -> int:
    """The person confirmed the list (or these pages): every decided entry without a date gets today's. Unclear
    entries stay open."""
    file_name = unicodedata.normalize("NFC", file_name)
    wanted = set(parse_pages(pages)) if pages else set()
    count = 0
    for entry in index.get("documents") or []:
        if file_name and entry.get("file") != file_name:
            continue
        if wanted and not wanted & set(parse_pages(entry.get("pages"))):
            continue
        if entry.get("category") == "unclear" or entry.get("confirmed"):
            continue
        entry["confirmed"] = today or date.today().isoformat()
        count += 1
    return count


# ------------------------------------------------------------------------------------------------ checks

@dataclass
class IndexStatus:
    problems: list[str] = field(default_factory=list)      # the index cannot be used as it is
    unclear: list[str] = field(default_factory=list)       # pages not decided yet
    unconfirmed: list[str] = field(default_factory=list)   # decided by the rules, not yet confirmed by the person
    documents: int = 0
    restricted: int = 0
    restricted_allowed: int = 0

    @property
    def ok(self) -> bool:
        return not (self.problems or self.unclear or self.unconfirmed)

    def as_dict(self) -> dict[str, object]:
        return {"ok": self.ok, "problems": self.problems, "unclear": self.unclear, "unconfirmed": self.unconfirmed,
                "documents": self.documents, "restricted": self.restricted, "restricted_allowed": self.restricted_allowed}


def label(entry: Mapping[str, object]) -> str:
    return f"{entry.get('file')} {pages_label(entry)}"


def index_status(index: Mapping[str, object], docs_dir: str | Path, *, fingerprints: bool = True) -> IndexStatus:
    """What stands between the index and its use: files that changed or are missing, pages without an entry or with
    two, invalid values (problems); undecided and unconfirmed entries."""
    status = IndexStatus()
    from . import attachtypes
    if attachtypes.typed(index):
        # Typed index (Farzad, 2026-12-13): the named files of Job App Docs/Anlagen, confirmed once by the person.
        status.problems = attachtypes.problems(index, docs_dir)
        kinds = attachtypes.entries_by_kind(index)
        status.documents = sum(len(items) for key, items in kinds.items() if key != "ausweis")
        status.restricted = status.restricted_allowed = len(kinds.get("ausweis", []))
        return status
    folder = Path(docs_dir) / FOLDER_NAME
    usable, other = folder_files(folder)
    files = {str(item.get("file")): item for item in index.get("files") or [] if isinstance(item, dict)}
    for name in other:
        status.problems.append(f"{name}: not a PDF, JPG or PNG; save it as PDF and classify again")
    for path in usable:
        item = files.get(path.name)
        if item is None:
            status.problems.append(f"{path.name}: new in the folder; classify again")
        elif fingerprints and item.get("sha256") != sha256(path):
            status.problems.append(f"{path.name}: changed since it was read; classify again")
    present = {path.name for path in usable}
    for name in files:
        if name not in present:
            status.problems.append(f"{name}: no longer in the folder; classify again")
    covered: dict[str, list[int]] = {}
    for entry in index.get("documents") or []:
        name = str(entry.get("file"))
        try:
            pages = parse_pages(entry.get("pages"))
        except AttachmentError as error:
            status.problems.append(f"{name}: {error}")
            continue
        covered.setdefault(name, []).extend(pages)
        category = entry.get("category")
        kind = str(entry.get("kind") or "")
        where = f"{name} {pages_label(entry)}"
        if category not in CATEGORIES:
            status.problems.append(f"{where}: unknown category {category!r}")
            continue
        if kind and (kind not in KINDS or KINDS[kind][0] != category):
            status.problems.append(f"{where}: kind {kind!r} does not fit category {category}")
        if category == "unclear":
            status.unclear.append(where)
            continue
        status.documents += 1
        if not entry.get("confirmed"):
            status.unconfirmed.append(where)
        if category == RESTRICTED:
            status.restricted += 1
            if entry.get("issuer") or entry.get("date"):
                status.problems.append(f"{where}: an ID or residence document keeps no issuer or date")
            if entry.get("upload") is True:
                if kind not in RESTRICTED_KINDS:
                    status.problems.append(f"{where}: allowed for forms but its kind is unknown")
                elif entry.get("confirmed"):
                    status.restricted_allowed += 1
        elif "upload" in entry and entry.get("upload"):
            status.problems.append(f"{where}: upload is only for ID and residence documents")
        if entry.get("date") and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(entry.get("date"))):
            status.problems.append(f"{where}: date {entry.get('date')!r} is not YYYY-MM-DD")
    for name, item in files.items():
        total = int(item.get("pages") or 0)
        pages = covered.get(name, [])
        missing = sorted(set(range(1, total + 1)) - set(pages))
        twice = sorted({page for page in pages if pages.count(page) > 1})
        beyond = sorted(page for page in set(pages) if page > total)
        if missing:
            status.problems.append(f"{name}: page(s) {', '.join(map(str, missing))} have no entry")
        if twice:
            status.problems.append(f"{name}: page(s) {', '.join(map(str, twice))} have two entries")
        if beyond:
            status.problems.append(f"{name}: page(s) {', '.join(map(str, beyond))} do not exist")
    for name in covered:
        if name not in files:
            status.problems.append(f"{name}: documents of a file that is not in the files list")
    return status


def describe(entry: Mapping[str, object]) -> str:
    """One line for the guide chat."""
    category = str(entry.get("category"))
    parts = [f"{label(entry):<28}", f"{category:<12}", f"{str(entry.get('kind') or '-'):<11}"]
    if category == RESTRICTED:
        parts.append(f"{entry.get('title') or 'ID or residence document'} (restricted; "
                     f"{'allowed for explicit fields' if entry.get('upload') else 'not offered to forms'})")
    else:
        details = [f'"{entry.get("title")}"' if entry.get("title") else "", str(entry.get("issuer") or ""),
                   str(entry.get("date") or ""), str(entry.get("language") or "")]
        parts.append("  ".join(item for item in details if item))
    if not entry.get("text", True):
        parts.append("[scanned]")
    if entry.get("note"):
        parts.append(f"({entry.get('note')})")
    parts.append("confirmed " + str(entry.get("confirmed")) if entry.get("confirmed") else "not confirmed")
    return "  ".join(part for part in parts if part)


# ------------------------------------------------------------------------------------------------ evidence (stage 2)

NEVER_READ = (RESTRICTED, "skip", "unclear")


def evidence_entries(index: Mapping[str, object]) -> tuple[list[dict], list[str]]:
    """The documents the evidence ledger may read: decided, confirmed by the person, not an ID or residence document,
    not skipped. The second list says why each other document is left out."""
    usable: list[dict] = []
    left_out: list[str] = []
    for entry in index.get("documents") or []:
        where = label(entry)
        category = entry.get("category")
        if category == RESTRICTED:
            left_out.append(f"{where}: ID or residence document, never read for facts")
        elif category == "skip":
            left_out.append(f"{where}: not sent and not read (the person's decision)")
        elif category == "unclear":
            left_out.append(f"{where}: unclear; decide it with the person first")
        elif not entry.get("confirmed"):
            left_out.append(f"{where}: not confirmed by the person yet")
        else:
            usable.append(dict(entry))
    return usable, left_out


def document_text(docs_dir: str | Path, entry: Mapping[str, object]) -> list[tuple[int, str]]:
    """(page, text) of one document; "" for a scanned page. Refuses ID, residence, skipped and unclear documents."""
    if entry.get("category") in NEVER_READ or not entry.get("confirmed"):
        raise AttachmentError(f"{label(entry)} is never read for facts")
    views = file_pages(Path(docs_dir) / FOLDER_NAME / str(entry.get("file")))
    wanted = parse_pages(entry.get("pages"))
    return [(view.number, "\n".join(view.raw) if view.has_text else "") for view in views if view.number in wanted]


def write_evidence_texts(index: Mapping[str, object], docs_dir: str | Path, out_dir: str | Path) -> dict[str, list[str]]:
    """One Markdown file per readable document for guide stage 2, and _overview.md with what was left out and why."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    usable, left_out = evidence_entries(index)
    written: list[str] = []
    for entry in usable:
        pages = parse_pages(entry.get("pages"))
        stem = Path(str(entry["file"])).stem
        name = f"{stem}_S{pages[0]}" + (f"-{pages[-1]}" if len(pages) > 1 else "") + ".md"
        source = f"{entry['file']}, {pages_label(entry)}"
        lines = [
            f"# {entry.get('title') or CATEGORY_LABELS[str(entry['category'])]} ({CATEGORY_LABELS[str(entry['category'])]})", "",
            f"Source: {source} (cite it so in the ledger: source_file \"{entry['file']}\", "
            f"source_location \"{pages_label(entry)}\")",
            f"Issuer: {entry.get('issuer') or '-'}; date: {entry.get('date') or '-'}; language: {entry.get('language') or '-'}",
        ]
        if entry.get("note"):
            lines.append(f"Note: {entry.get('note')}")
        try:
            texts = document_text(docs_dir, entry)
        except AttachmentError as error:
            left_out.append(f"{label(entry)}: {error}")
            continue
        for number, text in texts:
            lines += ["", f"## Seite {number}", ""]
            lines.append(text or f"[scanned page without text: look at page {number} of {entry['file']} as an image]")
        (out / name).write_text("\n".join(lines) + "\n", encoding="utf-8")
        written.append(name)
    overview = ["# Attachments for the evidence ledger", "", "Written (read these):"]
    overview += [f"- {name}" for name in written] or ["- none"]
    overview += ["", "Left out:"] + ([f"- {reason}" for reason in left_out] or ["- none"])
    (out / "_overview.md").write_text("\n".join(overview) + "\n", encoding="utf-8")
    return {"written": written, "left_out": left_out}


SOURCE_PAGES = re.compile(r"\b(?:s|seite|seiten|p|page|pages|pp)\.?\s*(\d{1,3})(?:\s*[-–]\s*(\d{1,3}))?", re.IGNORECASE)
ID_SOURCE = re.compile(r"reisepass|personalausweis|\bausweis|aufenthaltstitel|aufenthaltserlaubnis|niederlassungserlaubnis|"
                       r"\bvisum\b|\bvisa\b|passport|residence (?:permit|card)|identity card|blaue karte|blue card|"
                       r"fiktionsbescheinigung|zusatzblatt")


def restricted_sources(entries: Iterable[Mapping[str, object]], index: Mapping[str, object] | None) -> list[str]:
    """Ledger entries whose source is an ID or residence document: such documents are never evidence. A source names
    one by its words (Reisepass, Aufenthaltstitel, ...) or by a file of the index and pages of a restricted entry; a file
    that holds a restricted entry needs its pages in the source."""
    restricted: dict[str, set[int]] = {}
    for entry in (index or {}).get("documents") or []:
        if entry.get("category") == RESTRICTED:
            restricted.setdefault(str(entry.get("file")), set()).update(parse_pages(entry.get("pages")))
    problems = []
    for item in entries:
        source = " ".join(str(item.get(key) or "") for key in ("source", "source_file", "source_location"))
        name = str(item.get("id") or item.get("evidence_id") or "?")
        if ID_SOURCE.search(fold(source)):
            problems.append(f"{name}: source {source.strip()!r} is an ID or residence document; such documents are never "
                            "evidence: ask the person instead")
            continue
        for file_name, pages in restricted.items():
            if file_name.casefold() not in source.casefold():
                continue
            cited: set[int] = set()
            for match in SOURCE_PAGES.finditer(source):
                start = int(match.group(1))
                cited.update(range(start, int(match.group(2) or start) + 1))
            if not cited:
                problems.append(f"{name}: source names {file_name}, which holds an ID or residence document; give the "
                                "pages of the document the fact comes from")
            elif cited & pages:
                problems.append(f"{name}: source {source.strip()!r} cites the pages of an ID or residence document; "
                                "such documents are never evidence")
    return problems


# ------------------------------------------------------------------------------------------------ upload files (forms)

FILE_STEMS = {"certificates": "Zeugnisse_und_Zertifikate", "references": "Arbeitszeugnisse", "other": "Weitere_Unterlagen"}
COMBINED_STEM = "Anlagen"


def set_key(categories: Iterable[str]) -> str:
    """"certificates+other": the categories of one file, in the order of the combined file."""
    wanted = set(categories)
    return "+".join(category for category in UPLOAD_CATEGORIES if category in wanted)


def set_file_name(categories: Sequence[str], stem: str) -> str:
    ordered = [category for category in UPLOAD_CATEGORIES if category in set(categories)]
    if len(ordered) == 1:
        return f"{FILE_STEMS[ordered[0]]}_{stem}.pdf"
    if len(ordered) == len(UPLOAD_CATEGORIES):
        return f"{COMBINED_STEM}_{stem}.pdf"
    return "_und_".join(FILE_STEMS[category] for category in ordered) + f"_{stem}.pdf"


def upload_entries(index: Mapping[str, object], applicant_status: str = "") -> tuple[list[dict], list[dict], list[str]]:
    """(documents to send, ID documents allowed for explicit fields, reasons for the others). Documents to send are
    confirmed entries of the upload categories in the order of the combined file: education first (certificates by
    kind: degree, transcript, school, language, certificate, enrolment), then references, then other; newest first
    inside a kind. The enrolment certificate only while the person studies (enrolled or graduating)."""
    send: list[dict] = []
    restricted: list[dict] = []
    left_out: list[str] = []
    for position, entry in enumerate(index.get("documents") or []):
        category, where = entry.get("category"), label(entry)
        if category == "unclear":
            left_out.append(f"{where}: unclear, not sent")
        elif not entry.get("confirmed"):
            left_out.append(f"{where}: not confirmed by the person, not sent")
        elif category == RESTRICTED:
            if entry.get("upload") is True and entry.get("kind") in RESTRICTED_KINDS:
                restricted.append(dict(entry, _position=position))
        elif category in UPLOAD_CATEGORIES:
            if entry.get("kind") == "enrolment" and applicant_status not in ENROLMENT_STATUSES:
                left_out.append(f"{where}: enrolment certificate, sent only while studying")
                continue
            send.append(dict(entry, _position=position))

    def order(entry: Mapping[str, object]) -> tuple:
        kind = str(entry.get("kind") or "")
        newest = -int(str(entry.get("date") or "0000-00-00").replace("-", "") or 0)
        return (UPLOAD_CATEGORIES.index(str(entry["category"])), KIND_ORDER.index(kind) if kind in KIND_ORDER else len(KIND_ORDER),
                0 if entry.get("date") else 1, newest, entry["_position"])

    send.sort(key=order)
    restricted.sort(key=lambda entry: (RESTRICTED_KINDS.index(str(entry["kind"])), entry["_position"]))
    return send, restricted, left_out


def _source_pages(docs_dir: Path, entry: Mapping[str, object], cache: dict) -> list:
    """The pypdf pages of one entry; a JPG or PNG becomes a PDF page first."""
    from pypdf import PdfReader
    name = str(entry.get("file"))
    if name not in cache:
        path = docs_dir / FOLDER_NAME / name
        if SUPPORTED.get(path.suffix.casefold()) == "image":
            from PIL import Image
            buffer = io.BytesIO()
            with Image.open(path) as picture:
                picture.convert("RGB").save(buffer, "PDF", resolution=150)
            buffer.seek(0)
            cache[name] = PdfReader(buffer)
        else:
            reader = PdfReader(str(path))
            if reader.is_encrypted:
                reader.decrypt("")
            cache[name] = reader
    reader = cache[name]
    return [reader.pages[number - 1] for number in parse_pages(entry.get("pages"))]


def _write_pdf(pages: list, target: Path) -> Path:
    from pypdf import PdfWriter
    from .pdfopt import UPLOAD_BYTES, UPLOAD_STEPS, optimise_pdf
    writer = PdfWriter()
    for page in pages:
        writer.add_page(page)
    for page in writer.pages:
        try:
            page.compress_content_streams()
        except Exception:  # noqa: BLE001 - an odd page stays as it is
            pass
    try:
        writer.compress_identical_objects(remove_identicals=True, remove_orphans=True)   # fonts shared by pages
    except Exception:  # noqa: BLE001 - older pypdf: the file is only a little larger
        pass
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.stem + ".tmp.pdf")
    with temporary.open("wb") as stream:
        writer.write(stream)
    # Under 2 MB if at all possible: scanned pages again at lower resolution, step by step (the source never changes).
    for dpi, quality in UPLOAD_STEPS:
        if temporary.stat().st_size <= UPLOAD_BYTES:
            break
        smaller = optimise_pdf(temporary, target=target.with_name(target.stem + ".small.pdf"), dpi=dpi,
                               quality=quality, force=True)
        if smaller.stat().st_size < temporary.stat().st_size:
            smaller.replace(temporary)
        else:
            _discard(smaller)
    temporary.replace(target)
    return target


@dataclass
class UploadSet:
    """Built files: one per category, one per pair of categories, the combined file of all, and the ID documents the
    person allowed, each with the categories (or the kind) it holds."""
    categories: dict[str, Path] = field(default_factory=dict)
    sets: dict[str, Path] = field(default_factory=dict)
    combined: Path | None = None
    restricted: list[tuple[str, Path]] = field(default_factory=list)
    left_out: list[str] = field(default_factory=list)
    built: bool = False
    # Typed index only: the separate files by type (zeugnisse, arbeitszeugnisse, zertifikate), for a form field that
    # asks for exactly one of them.
    types: dict[str, Path] = field(default_factory=dict)

    def files(self) -> list[Path]:
        return [*self.categories.values(), *self.sets.values(), *([self.combined] if self.combined else []),
                *(path for _, path in self.restricted)]


def build_uploads(index: Mapping[str, object], docs_dir: str | Path, target_dir: str | Path, stem: str,
                  applicant_status: str = "") -> UploadSet:
    """Write the upload files of the confirmed documents into target_dir; ID documents (only those the person allowed
    for explicit fields) into target_dir/_restricted. ID documents are never part of a category, pair or combined
    file. Files are written again only when the index, a source file, the name stem or the status changed."""
    import json
    docs = Path(docs_dir)
    target = Path(target_dir)
    from . import attachtypes
    if attachtypes.typed(index):
        return build_typed(index, docs, target, stem)
    send, restricted, left_out = upload_entries(index, applicant_status)
    result = UploadSet(left_out=left_out)
    by_category: dict[str, list[dict]] = {}
    for entry in send:
        by_category.setdefault(str(entry["category"]), []).append(entry)
    present = [category for category in UPLOAD_CATEGORIES if category in by_category]
    plan: dict[Path, list[dict]] = {}
    for category in present:
        result.categories[category] = target / set_file_name([category], stem)
        plan[result.categories[category]] = by_category[category]
    if len(present) >= 2:
        from itertools import combinations
        for size in range(2, len(present)):
            for pair in combinations(present, size):
                result.sets[set_key(pair)] = target / set_file_name(pair, stem)
                plan[result.sets[set_key(pair)]] = [entry for category in pair for entry in by_category[category]]
        result.combined = target / set_file_name(present, stem) if len(present) == len(UPLOAD_CATEGORIES) \
            else target / f"{COMBINED_STEM}_{stem}.pdf"
        plan[result.combined] = send
    elif present:
        result.combined = result.categories[present[0]]
    kinds: dict[str, list[dict]] = {}
    for entry in restricted:
        kinds.setdefault(str(entry["kind"]), []).append(entry)
    for kind, entries in kinds.items():
        path = target / "_restricted" / f"{KINDS[kind][1]}_{stem}.pdf"
        result.restricted.append((kind, path))
        plan[path] = entries
    fingerprints = {str(item.get("file")): str(item.get("sha256")) for item in index.get("files") or []}
    from .pdfopt import UPLOAD_BYTES
    stamp_data = {
        "stem": stem, "status": applicant_status, "upload_bytes": UPLOAD_BYTES,   # a new size rule builds again
        "plan": {path.relative_to(target).as_posix(): [(entry["file"], entry["pages"], fingerprints.get(str(entry["file"])))
                                                       for entry in entries] for path, entries in plan.items()},
    }
    stamp = target / ".stamp.json"
    try:
        unchanged = json.loads(stamp.read_text(encoding="utf-8")) == json.loads(json.dumps(stamp_data))
    except (OSError, ValueError):
        unchanged = False
    if unchanged and all(path.is_file() for path in plan):
        return result
    cache: dict = {}
    for path, entries in plan.items():
        pages = [page for entry in entries for page in _source_pages(docs, entry, cache)]
        _write_pdf(pages, path)
    target.mkdir(parents=True, exist_ok=True)
    stamp.write_text(json.dumps(stamp_data, ensure_ascii=False), encoding="utf-8")
    result.built = True
    return result


TYPED_STEMS = {"zeugnisse": "Zeugnisse", "arbeitszeugnisse": "Arbeitszeugnisse", "zertifikate": "Zertifikate"}


def build_typed(index: Mapping[str, object], docs: Path, target: Path, stem: str) -> UploadSet:
    """The upload files of a typed index (jobfilter/attachtypes.py): one file per category for the extension
    (Zeugnisse and Zertifikate are its "certificates", Arbeitszeugnisse its "references", Weitere its "other"), the
    pairs, the person's own Unterlagen_gesamt.pdf as the combined file, the separate types, and the restricted
    Aufenthaltstitel_Ausweis.pdf apart (never in a category, pair or combined file). Placeholders and files the
    person has not confirmed are never used. Files are written again only when a source or the stem changed."""
    import json
    import shutil
    from itertools import combinations
    from . import attachtypes
    root = attachtypes.folder(docs)
    kinds = attachtypes.entries_by_kind(index)
    result = UploadSet(left_out=[f"{line}, not sent" for line in attachtypes.missing(index)])
    sources = lambda key: [root / str(entry["file"]) for entry in kinds.get(key, [])]  # noqa: E731
    by_category = {
        "certificates": sources("zeugnisse") + sources("zertifikate"),
        "references": sources("arbeitszeugnisse"),
        "other": sources("weitere"),
    }
    present = [category for category in UPLOAD_CATEGORIES if by_category[category]]
    plan: dict[Path, list[Path]] = {}
    for key, name in TYPED_STEMS.items():
        if sources(key):
            result.types[key] = target / f"{name}_{stem}.pdf"
            plan[result.types[key]] = sources(key)
    for category in present:
        single = [key for key in ("zeugnisse", "zertifikate") if sources(key)] if category == "certificates" else []
        if category == "certificates" and len(single) == 1:
            result.categories[category] = result.types[single[0]]   # only one of the two: its own file
        elif category == "references":
            result.categories[category] = result.types["arbeitszeugnisse"]
        else:
            result.categories[category] = target / set_file_name([category], stem)
            plan[result.categories[category]] = by_category[category]
    for size in range(2, len(present)):
        for pair in combinations(present, size):
            result.sets[set_key(pair)] = target / set_file_name(pair, stem)
            plan[result.sets[set_key(pair)]] = [path for category in pair for path in by_category[category]]
    if kinds.get("gesamt"):
        result.combined = target / f"Unterlagen_{stem}.pdf"
        plan[result.combined] = sources("gesamt")
    elif len(present) >= 2:
        result.combined = target / f"{COMBINED_STEM}_{stem}.pdf"
        plan[result.combined] = [path for category in present for path in by_category[category]]
    elif present:
        result.combined = result.categories[present[0]]
    if kinds.get("ausweis"):
        path = target / "_restricted" / f"Aufenthaltstitel_Ausweis_{stem}.pdf"
        result.restricted.append(("residence", path))
        plan[path] = sources("ausweis")
    stamp_data = {"stem": stem, "typed": True,
                  "plan": {path.relative_to(target).as_posix(): [(source.name, _typed_print(index, source, root))
                                                                 for source in items] for path, items in plan.items()}}
    stamp = target / ".stamp.json"
    try:
        unchanged = json.loads(stamp.read_text(encoding="utf-8")) == json.loads(json.dumps(stamp_data))
    except (OSError, ValueError):
        unchanged = False
    if unchanged and all(path.is_file() for path in plan):
        return result
    for path, items in plan.items():
        if len(items) == 1:
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(items[0], path)       # the person's own file as it is
        else:
            cache: dict = {}
            pages = []
            for source in items:
                if source not in cache:
                    from pypdf import PdfReader
                    cache[source] = PdfReader(str(source))
                pages += list(cache[source].pages)
            _write_pdf(pages, path)
    target.mkdir(parents=True, exist_ok=True)
    stamp.write_text(json.dumps(stamp_data, ensure_ascii=False), encoding="utf-8")
    result.built = True
    return result


def _typed_print(index: Mapping[str, object], source: Path, root: Path) -> str:
    name = source.relative_to(root).as_posix()
    return next((str(entry.get("sha256")) for entry in index.get("types") or [] if entry.get("file") == name), "")
