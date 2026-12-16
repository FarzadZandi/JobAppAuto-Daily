"""The CV for one job, built from CV data (setting ``cv_from_data``, on by default since CV Tailoring).

Input: ``Job App Docs/lebenslauf_daten.yaml`` (stations, education, skills, languages; ``jobfilter/cvdata.py``), the
profile (contact data) and one selection file per family (``Job App Docs/lebenslauf_auswahl/B01.yaml``, example
``lebenslauf_auswahl.example.yaml``): the profile text, the competence lines in their order, the stations and the
bullets per station, projects, the Grundkenntnisse line. ``cv_content`` turns them into the CV content format of
``templates/cv_content.schema.yaml``, the same format ``tools/build_cv_docx.py`` renders for the family CVs of guide
stage 6, so a selection that tailors nothing gives today's family CV line for line. ``render_docx`` is that renderer
(moved here from the tool, which now calls it). The evidence checker runs on the built CV text before a file is
written. The adaptation to one ad is ``jobfilter/tailoring.py`` (``tailored_selection``). A family without a
selection file, a missing CV data file or a missing python-docx keeps the family DOCX as it is (``job_cv_builder``).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import yaml
from .safeio import discard as _discard, move as _move

EXAMPLE_NAME = "lebenslauf_auswahl.example.yaml"
# Page use (HQ's CV review, 2026-12-13): the skills on page 1 directly after the profile; then the stations, so page 2
# holds the older stations, education, projects and languages.
HEADINGS = (
    ("profile", "Profil"), ("competencies", "Fachkompetenzen"), ("experience", "Berufserfahrung"),
    ("education", "Ausbildung"), ("projects", "Projekte"), ("publications", "Publikationen"),
    ("languages", "Sprachen"), ("career_breaks", "Studien- und Berufsunterbrechung"), ("interests", "Interessen"),
)
SELECTION_KEYS = ("family", "header", "profile", "stations", "education", "competencies", "projects", "publications",
                  "languages", "career_breaks", "interests", "basic_knowledge", "photo")
STATION_KEYS = ("id", "bullets", "dates", "location")
EDUCATION_KEYS = ("id", "degree", "dates", "location")
# The header of a CV keeps what the person's CV has (Farzad, 2026-12-11): a headline under the name and a work-permit
# line are header keys of the family CV (templates/cv_content.schema.yaml), kept as written; like the contact data
# they are the person's own lines and not checked as claims.
HEADER_LINES = ("headline", "work_permit")
# A station line (HQ review, 2026-12-11): the station on the left, its dates at the right margin (a right tab stop at
# the text width). A space before the tab keeps a separator between the two in the PDF text ("Hochschule X 10/2024",
# never "Hochschule X10/2024"). A station too long to share its first line with the dates wraps on the left: the
# renderer breaks it where that line ends (station_line), so the dates stay on the first line.
DATE_SEPARATOR = " \t"
TEXT_WIDTH_CM = 17.0      # A4 with 2 cm margins: the right tab stop of the dates
DATE_GAP_CM = 0.05        # room left for rounding: a station and its dates share a line whenever Word fits them
ENTRY_SIZE_PT = 10.5
# The photo sits top right beside the name, headline and contact lines, as tall as they are and never taller than
# 4.5 cm (at most 3.5 cm wide; the picture keeps its aspect ratio). Sizes of the header lines (render_docx).
PHOTO_MAX_CM = (3.5, 4.5)
PHOTO_GAP_CM = 0.4
HEADER_SIZES_PT = {"name": 16.0, "headline": 11.5, "contact": 10.5}
PARAGRAPH_AFTER_PT = 2.0
CURRENT = "seit {start}"  # a current station's dates, as in "seit 04/2025"


class CvBuildError(ValueError):
    """The selection file is missing or does not fit the CV data; the message names every problem."""


def _text(value: object) -> str:
    return " ".join(str(value if value is not None else "").split())


def dates(start: str, end: str, current: bool = False) -> str:
    """CV dates in the family CV style: "10/2023–03/2025", "seit 04/2025", "2015"."""
    if current or (start and not end):
        return CURRENT.format(start=start) if start else ""
    return f"{start}–{end}" if start and end and start != end else (start or end)


def header(profile: Mapping[str, Any]) -> dict[str, Any]:
    """CV header from the profile: name, address line, phone, e-mail, profile links."""
    name = " ".join(part for part in (_text(profile.get("first_name")), _text(profile.get("last_name"))) if part)
    address = _text(profile.get("address_line"))
    if not address:
        street = " ".join(part for part in (_text(profile.get("street")), _text(profile.get("house_number"))) if part)
        place = " ".join(part for part in (_text(profile.get("postal_code")), _text(profile.get("city"))) if part)
        address = ", ".join(part for part in (street, place) if part)
    links = [_text(profile.get(key)) for key in ("linkedin", "xing", "github", "website") if _text(profile.get(key))]
    # HQ Monday test, item 9: a link that ends in "-" is joined with the next line by PDF readers (pdftotext's
    # de-hyphenation: "erika-beispielArbeitserlaubnis:"); the URL with its trailing slash is the same address.
    links = [link + "/" if link.endswith("-") else link for link in links]
    return {"name": name, "address_line": address, "phone": _text(profile.get("phone")),
            "email": _text(profile.get("email")), "links": links}


# ------------------------------------------------------------------------------------------------- selection


def validate_selection(raw: object, cv_data: Mapping[str, Any]) -> dict[str, Any]:
    """Return the cleaned selection or raise CvBuildError with every problem found."""
    from .cvdata import stations
    problems: list[str] = []
    if not isinstance(raw, Mapping):
        raise CvBuildError("The selection must contain profile, stations, competencies and the other CV sections.")
    extra = sorted(set(map(str, raw)) - set(SELECTION_KEYS))
    if extra:
        problems.append(f"file: unknown keys {', '.join(extra)}")
    known = stations(cv_data)
    selection: dict[str, Any] = {"family": _text(raw.get("family")), "profile": _text(raw.get("profile")),
                                 "photo": raw.get("photo") or False}
    head = raw.get("header") or {}
    if not isinstance(head, Mapping):
        problems.append("header: must be name, address_line, phone, email and links (only what differs from the profile)")
        head = {}
    selection["header"] = dict(head)
    picked = []
    for index, item in enumerate(raw.get("stations") or [], 1):
        item = {"id": item} if isinstance(item, str) else item
        if not isinstance(item, Mapping):
            problems.append(f"station {index}: must be an id or id with bullets")
            continue
        unknown = sorted(set(map(str, item)) - set(STATION_KEYS))
        if unknown:
            problems.append(f"station {index}: unknown keys {', '.join(unknown)}")
        station_id = _text(item.get("id")).casefold()
        entry = known.get(station_id)
        if not entry or entry["section"] != "work":
            problems.append(f"station {index}: {station_id or '(no id)'} is not a work station in lebenslauf_daten.yaml")
            continue
        bullets = item.get("bullets")
        bullets = [bullets] if isinstance(bullets, str) else bullets
        picked.append({"id": station_id, "dates": _text(item.get("dates")), "location": _text(item.get("location")),
                       "bullets": None if bullets is None else [_text(text) for text in bullets if _text(text)]})
    selection["stations"] = picked
    schooling = []
    raw_education = raw.get("education")
    items = raw_education if raw_education is not None else [entry["id"] for entry in cv_data.get("education") or []]
    for index, item in enumerate(items or [], 1):
        item = {"id": item} if isinstance(item, str) else item
        if not isinstance(item, Mapping):
            problems.append(f"education {index}: must be an id or id with degree and dates")
            continue
        unknown = sorted(set(map(str, item)) - set(EDUCATION_KEYS))
        if unknown:
            problems.append(f"education {index}: unknown keys {', '.join(unknown)}")
        station_id = _text(item.get("id")).casefold()
        entry = known.get(station_id)
        if not entry or entry["section"] != "education":
            problems.append(f"education {index}: {station_id or '(no id)'} is not an education entry in lebenslauf_daten.yaml")
            continue
        schooling.append({"id": station_id, "degree": _text(item.get("degree")), "dates": _text(item.get("dates")),
                          "location": _text(item.get("location"))})
    selection["education"] = schooling
    competencies = []
    for index, item in enumerate(raw.get("competencies") or [], 1):
        if not isinstance(item, Mapping) or not _text(item.get("name")):
            problems.append(f"competence {index}: needs name and details")
            continue
        competencies.append({"name": _text(item.get("name")), "details": _text(item.get("details"))})
    selection["competencies"] = competencies
    languages = {_text(item.get("language")).casefold(): item for item in cv_data.get("languages") or []}
    wanted = raw.get("languages")
    if wanted is None:
        selection["languages"] = [str(item["language"]) for item in cv_data.get("languages") or []]
    else:
        selection["languages"] = []
        for name in wanted:
            if _text(name).casefold() not in languages:
                problems.append(f"languages: {name} is not a language in lebenslauf_daten.yaml")
            else:
                selection["languages"].append(str(languages[_text(name).casefold()]["language"]))
    for key in ("projects", "publications", "career_breaks", "interests", "basic_knowledge"):
        value = raw.get(key) or []
        if not isinstance(value, list):
            problems.append(f"{key}: must be a list")
            value = []
        selection[key] = list(value)
    if problems:
        raise CvBuildError("; ".join(problems))
    return selection


def load_selection(path: str | Path, cv_data: Mapping[str, Any]) -> dict[str, Any]:
    selection_path = Path(path)
    if not selection_path.is_file():
        raise CvBuildError(f"CV selection not found: {selection_path}. tools/cv_selection.py writes it from the family CV.")
    try:
        raw = yaml.safe_load(selection_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise CvBuildError(f"{selection_path} is not valid YAML: {error}") from error
    try:
        return validate_selection(raw, cv_data)
    except CvBuildError as error:
        raise CvBuildError(f"{selection_path}: {error}") from error


def cv_content(cv_data: Mapping[str, Any], selection: Mapping[str, Any], profile: Mapping[str, Any]) -> dict[str, Any]:
    """The CV in the content format of templates/cv_content.schema.yaml, from CV data and one family's selection."""
    from .cvdata import stations
    known = stations(cv_data)
    head = {**header(profile), **dict(selection.get("header") or {})}
    experience = []
    for item in selection.get("stations") or []:
        entry = known[item["id"]]
        bullets = item["bullets"] if item.get("bullets") is not None else list(entry.get("description") or [])
        experience.append({"employer": entry["employer"], "role": entry["title"],
                           "dates": item.get("dates") or dates(entry["start"], entry["end"], entry["current"]),
                           **({"location": item["location"]} if item.get("location") else {}), "bullets": list(bullets)})
    education = []
    for item in selection.get("education") or []:
        entry = known[item["id"]]
        degree = item.get("degree") or " ".join(part for part in (entry["degree"], entry.get("field", "")) if part)
        education.append({"institution": entry["school"], "degree": degree,
                          "dates": item.get("dates") or dates(entry["start"], entry["end"]),
                          **({"location": item["location"]} if item.get("location") else {})})
    levels = {str(item["language"]): str(item["level"]) for item in cv_data.get("languages") or []}
    return {
        "header": head, "profile": selection.get("profile") or "", "experience": experience, "education": education,
        "competencies": [dict(item) for item in selection.get("competencies") or []],
        "projects": list(selection.get("projects") or []), "publications": list(selection.get("publications") or []),
        "languages": [f"{name}: {levels[name]}" for name in selection.get("languages") or [] if name in levels],
        "career_breaks": list(selection.get("career_breaks") or []), "interests": list(selection.get("interests") or []),
        "basic_knowledge": list(selection.get("basic_knowledge") or []), "photo": selection.get("photo") or False,
    }


# ------------------------------------------------------------------------------------------------- rendering


def _blocks(data: Mapping[str, Any]) -> list[tuple[str, ...]]:
    """The CV as an ordered list of blocks; the DOCX and its text twin are both made from it."""
    blocks: list[tuple[str, ...]] = []
    head = data.get("header") or {}
    blocks.append(("name", str(head.get("name") or "")))
    if str(head.get("headline") or "").strip():
        blocks.append(("headline", str(head["headline"])))
    contact = [str(head.get(key)) for key in ("address_line", "phone", "email") if head.get(key)]
    contact += [str(link) for link in head.get("links") or []]
    if str(head.get("work_permit") or "").strip():
        contact.append(str(head["work_permit"]))
    blocks += [("contact", line) for line in contact]
    if data.get("photo"):
        blocks.append(("photo", str(data["photo"])))
    for key, heading in HEADINGS:
        value = data.get(key)
        if not value:
            continue
        blocks.append(("heading", heading))
        if isinstance(value, str):
            blocks.append(("paragraph", value))
            continue
        if key == "languages":
            blocks.append(("paragraph", ", ".join(map(str, value))))
            continue
        for item in value:
            if isinstance(item, str):
                blocks.append(("bullet", item))
                continue
            if key == "competencies":
                blocks.append(("competency", str(item.get("name", "")), str(item.get("details", ""))))
                continue
            first = item.get("role") or item.get("degree") or item.get("name") or item.get("title") or ""
            second = item.get("employer") or item.get("institution") or ""
            place = item.get("location") or ""
            parts = tuple(str(x) for x in (first, second, place) if x)
            blocks.append(("entry", ", ".join(parts), str(item.get("dates") or ""), parts))
            if item.get("grade"):
                blocks.append(("paragraph", str(item["grade"])))
            for bullet in item.get("bullets") or []:
                blocks.append(("bullet", str(bullet)))
            if item.get("description"):
                blocks.append(("paragraph", str(item["description"])))
        if key == "competencies" and data.get("basic_knowledge"):
            blocks.append(("paragraph", "Grundkenntnisse: " + ", ".join(map(str, data["basic_knowledge"]))))
    return blocks


def content_lines(data: Mapping[str, Any]) -> list[str]:
    """The plain-text twin of the CV, line by line (what the ATS reads and the evidence checker checks)."""
    lines = []
    for block in _blocks(data):
        kind = block[0]
        if kind == "photo":
            continue
        if kind == "competency":
            lines.append(f"{block[1]}: {block[2]}")
        elif kind == "entry":
            lines.append(f"{block[1]} {block[2]}".strip())
        else:
            lines.append(block[1])
    return lines


def body_text(data: Mapping[str, Any]) -> str:
    """The CV text without the header: contact data comes from the profile and is not checked as a claim."""
    return "\n".join(line for block, line in zip(
        [block for block in _blocks(data) if block[0] != "photo"], content_lines(data))
        if block[0] not in {"name", "headline", "contact"})


def render_docx(data: Mapping[str, Any], output: Path, base_dir: Path | None = None) -> list[str]:
    """ATS-safe German CV (DOCX) and its plain-text twin (output with .txt). Needs python-docx.

    Layout: A4, 2 cm margins, Calibri, one column, contact data in the body (not in header or footer), standard
    German headings, real list bullets (the Unicode bullet with a small indent), dates at the right margin with a
    right tab stop after a space; a station too long for the line beside its dates goes on from the left on the next
    line (station_line). No layout tables, text boxes or images; an optional photo is the only image, floating top
    right beside the name, headline and contact lines and as tall as they are (HQ review, 2026-12-11).
    """
    from docx import Document
    from docx.enum.text import WD_TAB_ALIGNMENT
    from docx.shared import Cm, Pt, RGBColor

    doc = Document()
    section = doc.sections[0]
    section.page_height, section.page_width = Cm(29.7), Cm(21)
    section.top_margin = section.bottom_margin = section.left_margin = section.right_margin = Cm(2)
    compact = bool(data.get("compact"))      # one page when it fits (fit_pages)
    normal = doc.styles["Normal"]
    normal.font.name, normal.font.size = "Calibri", Pt(10 if compact else 10.5)
    normal.paragraph_format.space_after = Pt(1 if compact else 2)
    if compact:
        normal.paragraph_format.line_spacing = 1.0
    _unicode_bullets(doc)
    name = ""
    blocks = _blocks(data)
    photo = next((Path(base_dir or ".") / block[1] for block in blocks if block[0] == "photo"), None)
    keeps = keep_with_next(blocks)
    for index, block in enumerate(blocks):
        kind = block[0]
        if kind == "name":
            name = block[1]
            title = doc.add_paragraph()
            if photo is not None and photo.is_file():
                _photo_beside_header(title, photo, header_height_cm(blocks, _line_spacing(doc)))
            run = title.add_run(name)
            run.bold, run.font.size = True, Pt(HEADER_SIZES_PT["name"])
        elif kind == "headline":
            paragraph = doc.add_paragraph()
            paragraph.add_run(block[1]).font.size = Pt(HEADER_SIZES_PT["headline"])
        elif kind == "contact":
            doc.add_paragraph(block[1])
        elif kind == "paragraph":
            paragraph = doc.add_paragraph(block[1])
            paragraph.paragraph_format.widow_control = True   # never one line of it alone on a page
            paragraph.paragraph_format.keep_with_next = keeps[index]
        elif kind == "photo":
            continue  # drawn beside the header lines, in the name's paragraph
        elif kind == "heading":
            paragraph = doc.add_paragraph()
            paragraph.paragraph_format.space_before = Pt(6 if compact else 10)
            paragraph.paragraph_format.space_after = Pt(2 if compact else 3)
            paragraph.paragraph_format.keep_with_next = True
            run = paragraph.add_run(block[1])
            run.bold = True
            run.font.size = Pt(12)
            run.font.color.rgb = RGBColor(0, 0, 0)
        elif kind == "bullet":
            paragraph = doc.add_paragraph(block[1], style="List Bullet")
            _bullet_indent(paragraph)
            paragraph.paragraph_format.keep_with_next = keeps[index]
        elif kind == "competency":
            paragraph = doc.add_paragraph(style="List Bullet")
            _bullet_indent(paragraph)
            paragraph.paragraph_format.keep_with_next = keeps[index]
            paragraph.add_run(f"{block[1]}: ").bold = True
            paragraph.add_run(block[2])
        elif kind == "entry":
            paragraph = doc.add_paragraph()
            # The right tab stop marks the renderer's entry line (applications.place_projects_in_cv finds project
            # names by it) and puts the dates at the right margin.
            paragraph.paragraph_format.tab_stops.add_tab_stop(Cm(TEXT_WIDTH_CM), WD_TAB_ALIGNMENT.RIGHT)
            paragraph.paragraph_format.keep_with_next = keeps[index]
            paragraph.paragraph_format.space_before = Pt(2 if compact else 4)
            first, rest = station_line(block[3] if len(block) > 3 else (block[1],), block[2])
            paragraph.add_run(first).bold = True
            if block[2]:
                paragraph.add_run(DATE_SEPARATOR + block[2])
            if rest:  # the rest of a long station, on the next line from the left
                paragraph.add_run().add_break()
                paragraph.add_run(rest).bold = True
    doc.core_properties.title = f"Lebenslauf {name}".strip()
    doc.core_properties.author = name
    output.parent.mkdir(parents=True, exist_ok=True)
    doc.save(output)
    lines = content_lines(data)
    output.with_suffix(".txt").write_text("\n".join(lines), encoding="utf-8")
    return lines


LINES_PER_PAGE = 50          # normal layout, A4 with 2 cm margins, Calibri 10.5 (measured on Word PDFs)
COMPACT_LINES_PER_PAGE = 58  # Calibri 10, single spacing, smaller gaps
CHARS_PER_LINE = 100


def estimated_lines(data: Mapping[str, Any]) -> float:
    """The CV's height in normal lines, without a converter (tests, a computer without Word)."""
    import math
    total = 0.0
    for block in _blocks(data):
        kind = block[0]
        if kind == "photo":
            continue
        if kind == "name":
            total += 1.6
        elif kind == "heading":
            total += 1.8
        elif kind == "entry":
            total += 1.3 + (1 if len(block[1]) + len(block[2]) > 85 else 0)
        elif kind == "competency":
            total += math.ceil((len(block[1]) + len(block[2]) + 2) / (CHARS_PER_LINE - 6))
        elif kind == "bullet":
            total += math.ceil(len(block[1]) / (CHARS_PER_LINE - 6))
        else:
            total += math.ceil(len(block[1]) / CHARS_PER_LINE)
    return total


def pdf_pages(pdf: Path) -> list[int]:
    """Lines of text per page of a PDF."""
    from pypdf import PdfReader
    return [len([line for line in (page.extract_text() or "").splitlines() if line.strip()])
            for page in PdfReader(str(pdf)).pages]


def fit_pages(data: Mapping[str, Any], output: Path, base_dir: Path | None = None,
              converter=None) -> dict[str, Any]:
    """Render the CV; when its second page would be less than half as full as the first, render it compact and keep that if it
    fits on one page (HQ's CV review, 2026-12-13: no page two-thirds empty). The pages are measured on the PDF of the
    same converter as the export (Word); without one, estimated. Returns how it was decided."""
    render_docx(data, output, base_dir)
    pages: list[int] = []
    measured = False
    if converter is not None:
        pdf = output.with_name(output.stem + ".fit.pdf")
        try:
            converter([(output, pdf)])
            pages, measured = pdf_pages(pdf), True
        except Exception:  # noqa: BLE001 - no converter here: estimate
            pages = []
        finally:
            try:
                pdf.unlink()
            except OSError:
                pass
    if not pages:
        estimate = estimated_lines(data)
        full, rest = divmod(estimate, LINES_PER_PAGE)
        pages = [LINES_PER_PAGE] * int(full) + ([int(rest)] if rest else [])
    result = {"pages": len(pages), "measured": measured, "compact": False, "lines": pages}
    if len(pages) == 2 and pages[1] < pages[0] / 2:   # 16 of 40 lines stayed two pages
        compact = {**dict(data), "compact": True}
        render_docx(compact, output, base_dir)
        fits = estimated_lines(compact) * LINES_PER_PAGE / COMPACT_LINES_PER_PAGE <= LINES_PER_PAGE
        if converter is not None and measured:
            pdf = output.with_name(output.stem + ".fit.pdf")
            try:
                converter([(output, pdf)])
                fits = len(pdf_pages(pdf)) == 1
            except Exception:  # noqa: BLE001
                pass
            finally:
                try:
                    pdf.unlink()
                except OSError:
                    pass
        if fits:
            result.update({"pages": 1, "compact": True})
        else:
            render_docx(data, output, base_dir)       # two pages as before
    return result


def keep_with_next(blocks: Sequence[tuple[str, ...]]) -> list[bool]:
    """Search fix (2026-12-12, from a real CV fixed by hand): which paragraphs stay on the page of the next one.

    A heading stays with at least two lines of its section: with the section's first item, and that item with the
    next one (a paragraph keeps two of its own lines anyway: widow control). A station stays with its own first line
    (a bullet, its grade). Nothing else is kept with the next paragraph, and never the
    last paragraph of a section, so holding a section's start together never drags the previous section along."""
    kinds = [block[0] for block in blocks]
    keeps = [False] * len(blocks)
    body = {"paragraph", "bullet", "competency", "entry"}
    for index, kind in enumerate(kinds):
        following = next((kinds[later] for later in range(index + 1, len(kinds)) if kinds[later] != "photo"), "")
        if kind == "heading":
            keeps[index] = following in body
            continue
        if kind not in body or following not in body:
            continue      # the last paragraph of a section, or a header line
        previous = next((kinds[earlier] for earlier in range(index - 1, -1, -1) if kinds[earlier] != "photo"), "")
        if kind == "entry" and following in {"bullet", "paragraph"}:
            keeps[index] = True   # a station with its own first line
        elif previous == "heading":
            keeps[index] = True   # the section's first item with its second line
    return keeps


def station_line(parts: Sequence[str], dates: str, *, size_pt: float = ENTRY_SIZE_PT) -> tuple[str, str]:
    """(first line, rest) of a station or degree beside its dates at the right margin (HQ review, 2026-12-11).

    The first line holds as much of the station as fits beside the dates, the rest wraps on the left: whole parts first
    ("role, employer" and then "place"), and only a first part too long for the line is broken between words. Widths
    are Calibri's (jobfilter/textwidth.py), so Word and LibreOffice break the line where the renderer does.
    """
    from .textwidth import width_cm
    parts = [str(part) for part in parts if str(part).strip()]
    text = ", ".join(parts)
    if not dates:
        return text, ""
    room = TEXT_WIDTH_CM - width_cm(" " + dates, size_pt) - DATE_GAP_CM
    if width_cm(text, size_pt, bold=True) <= room:
        return text, ""
    for cut in range(len(parts) - 1, 0, -1):
        head = ", ".join(parts[:cut])
        if width_cm(head, size_pt, bold=True) <= room:
            return head, ", ".join(parts[cut:])
    words = text.split(" ")
    for cut in range(len(words) - 1, 0, -1):
        head = " ".join(words[:cut])
        if width_cm(head, size_pt, bold=True) <= room:
            return head, " ".join(words[cut:])
    return words[0], " ".join(words[1:])  # one word wider than the room: the rest still wraps on the left


def header_height_cm(blocks: Sequence[tuple[str, ...]], line_spacing: float = 1.15) -> float:
    """The height of the name, headline and contact lines at the top of the CV, from the top of the name to the
    bottom of the last line, in cm: each line's height times the document's line spacing (1.15 in the renderer's
    template) and the space after each paragraph, the last line without them."""
    from .textwidth import CM_PER_PT, line_height_cm
    sizes = [HEADER_SIZES_PT["name" if block[0] == "name" else "headline" if block[0] == "headline" else "contact"]
             for block in blocks if block[0] in {"name", "headline", "contact"}]
    if not sizes:
        return 0.0
    above = sum(line_height_cm(size) * line_spacing + PARAGRAPH_AFTER_PT * CM_PER_PT for size in sizes[:-1])
    return above + line_height_cm(sizes[-1])


def _line_spacing(doc) -> float:
    """The document's line spacing for the Normal style: its own, else the template's default (Word's 1.15)."""
    from docx.oxml.ns import qn
    own = doc.styles["Normal"].paragraph_format.line_spacing
    if isinstance(own, float):
        return own
    spacing = doc.styles.element.find(f"{qn('w:docDefaults')}/{qn('w:pPrDefault')}/{qn('w:pPr')}/{qn('w:spacing')}")
    if spacing is not None and spacing.get(qn("w:line")) and spacing.get(qn("w:lineRule"), "auto") == "auto":
        return int(spacing.get(qn("w:line"))) / 240
    return 1.0


def photo_size_cm(photo: Path, header_cm: float) -> tuple[float, float]:
    """(width, height) of the photo beside the header: as tall as the header lines, at most 3.5 x 4.5 cm, the
    picture's own aspect ratio."""
    from docx.image.image import Image
    image = Image.from_file(str(photo))
    ratio = image.px_width / image.px_height if image.px_height else 0.78
    height = min(header_cm, PHOTO_MAX_CM[1])
    width = height * ratio
    if width > PHOTO_MAX_CM[0]:
        width, height = PHOTO_MAX_CM[0], PHOTO_MAX_CM[0] / ratio
    return round(width, 3), round(height, 3)


def _photo_beside_header(paragraph, photo: Path, header_cm: float) -> None:
    """The photo floats at the top right of the CV beside the name, headline and contact lines (HQ review,
    2026-12-11): anchored in the name's paragraph at the right margin, the header lines keep the space on its left.
    No table and no text box; the picture is the CV's only image."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm
    width, height = photo_size_cm(photo, header_cm)
    run = paragraph.add_run()
    run.add_picture(str(photo), width=Cm(width), height=Cm(height))
    drawing = run._r.find(qn("w:drawing"))
    inline = drawing.find(qn("wp:inline"))
    anchor = OxmlElement("wp:anchor")
    for key, value in (("distT", "0"), ("distB", "0"), ("distL", str(Cm(PHOTO_GAP_CM))), ("distR", "0"),
                       ("simplePos", "0"), ("relativeHeight", "251658240"), ("behindDoc", "0"), ("locked", "0"),
                       ("layoutInCell", "1"), ("allowOverlap", "0")):
        anchor.set(key, value)
    simple = OxmlElement("wp:simplePos")
    simple.set("x", "0")
    simple.set("y", "0")
    anchor.append(simple)
    horizontal = OxmlElement("wp:positionH")
    horizontal.set("relativeFrom", "margin")
    align = OxmlElement("wp:align")
    align.text = "right"
    horizontal.append(align)
    anchor.append(horizontal)
    vertical = OxmlElement("wp:positionV")
    vertical.set("relativeFrom", "paragraph")
    offset = OxmlElement("wp:posOffset")
    offset.text = "0"
    vertical.append(offset)
    anchor.append(vertical)
    anchor.append(inline.find(qn("wp:extent")))
    effect = inline.find(qn("wp:effectExtent"))
    if effect is None:
        effect = OxmlElement("wp:effectExtent")
        for key in ("l", "t", "r", "b"):
            effect.set(key, "0")
    anchor.append(effect)
    wrap = OxmlElement("wp:wrapSquare")
    wrap.set("wrapText", "left")
    anchor.append(wrap)
    for tag in ("wp:docPr", "wp:cNvGraphicFramePr", "a:graphic"):
        child = inline.find(qn(tag))
        if child is not None:
            anchor.append(child)
    drawing.replace(inline, anchor)


def _unicode_bullets(doc) -> None:
    """List bullets as the Unicode bullet in the body font (Setup for anyone, 2026-12-11). The template's bullet is a
    Symbol-font private character: PDF text extraction loses it or reads it apart from its line; "•" in Calibri stays
    with its text in pdftotext order. The bullets stay real list bullets (style List Bullet)."""
    from docx.oxml.ns import qn
    try:
        numbering = doc.part.numbering_part.element
    except (AttributeError, KeyError, NotImplementedError):
        return
    for level in numbering.iter(qn("w:lvl")):
        kind = level.find(qn("w:numFmt"))
        text = level.find(qn("w:lvlText"))
        if kind is None or kind.get(qn("w:val")) != "bullet" or text is None:
            continue
        text.set(qn("w:val"), "\u2022")
        properties = level.find(qn("w:rPr"))
        fonts = properties.find(qn("w:rFonts")) if properties is not None else None
        if fonts is not None:
            for key in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
                fonts.set(qn(key), "Calibri")
            fonts.attrib.pop(qn("w:hint"), None)


def _bullet_indent(paragraph) -> None:
    """A small hanging indent: the bullet sits close to its text, so text extraction keeps them on one line."""
    from docx.shared import Cm
    paragraph.paragraph_format.left_indent = Cm(0.5)
    paragraph.paragraph_format.first_line_indent = Cm(-0.35)


# ------------------------------------------------------------------------------------------------- one job's CV


def check_cv(content: Mapping[str, Any], *, ad: str = "", title: str = "", employer: str = "") -> list:
    """Evidence findings for the CV text (kind "cv"); the header is the profile's and is not checked."""
    from . import evidence
    from .suites import extra_lines
    # A suite whose parts the facts back ("MS Office" with Excel, PowerPoint and Word) is backed too (Setup for
    # anyone, 2026-12-11).
    facts = evidence.facts(ad=ad, title=title, employer=employer, extra=extra_lines())
    return evidence.check(body_text(content), facts, kind="cv")


def build_job_cv(
    cv_data: Mapping[str, Any], selection: Mapping[str, Any], profile: Mapping[str, Any], output: Path | None = None,
    *, ad: str = "", title: str = "", employer: str = "", base_dir: Path | None = None,
) -> dict[str, Any]:
    """Build one job's CV. The file is written only when the evidence checker finds nothing to block or confirm."""
    from . import evidence
    content = cv_content(cv_data, selection, profile)
    findings = check_cv(content, ad=ad, title=title, employer=employer)
    result: dict[str, Any] = {"content": content, "lines": content_lines(content), "findings": findings,
                              "ok": not findings, "path": None, "ledger": evidence.ready()}
    if output is not None and not findings:
        render_docx(content, Path(output), base_dir)
        result["path"] = Path(output)
    return result


def job_cv_builder(config) -> Any:
    """For prepare_application_packages: build the family's CV for one job into the package folder."""
    from .cvdata import CvDataError, load_cv_data

    def bank_tier2() -> list[str]:
        try:
            bank = yaml.safe_load(Path(config.answer_bank_path).read_text(encoding="utf-8")) or {}
        except (OSError, ValueError):
            bank = {}
        return [str(item) for item in (bank.get("tier2_skills") or []) if str(item).strip()] if isinstance(bank, dict) else []

    def build(family: str, target: Path, job: Any) -> dict[str, Any]:
        # Not set up for this family: the family DOCX is copied as it is (the CV the person approved in stage 6).
        reason = fallback_reason(config, family)
        if reason:
            return {"ok": True, "fallback": reason, "findings": [], "tailoring": None, "cv_version": family}
        try:
            profile = yaml.safe_load(Path(config.applicant_profile_path).read_text(encoding="utf-8")) or {}
        except (OSError, ValueError):
            profile = {}
        try:
            cv_data = load_cv_data(config.cv_data_path, tier2_skills=bank_tier2(), profile=profile)
            selection = load_selection(Path(config.cv_selection_dir) / f"{family}.yaml", cv_data)
        except (CvDataError, CvBuildError) as error:
            return {"ok": False, "reason": str(error), "findings": []}
        ad = str(getattr(job, "full_text", "") or "")
        title, employer = str(getattr(job, "title", "") or ""), str(getattr(job, "employer", "") or "")
        record = None
        if getattr(config, "cv_tailoring", True):
            selection, record = tailored_selection(config, family, selection, cv_data, profile, ad=ad, title=title,
                                                   employer=employer, tier2=bank_tier2())
        result = build_job_cv(cv_data, selection, profile, target, ad=ad, title=title, employer=employer,
                              base_dir=Path(config.cv_selection_dir))
        ats = None
        if getattr(config, "ats_match", False) and ad.strip():
            # ATS Match: the ad's keywords and the estimate, kept with the package (local, no tokens).
            try:
                from .atswriter import analyse, hidden_keywords
                ats = analyse(ad=ad, title=title, employer=employer, cv_data=cv_data, selection=selection,
                              hidden=hidden_keywords(config))
            except Exception:  # noqa: BLE001 - the package goes on without the estimate; the app makes it later
                ats = None
        from .cvmessages import explain_all
        # Setup for anyone (2026-12-11): what is wrong, where, and the one thing to do.
        messages = explain_all(result["findings"], result["content"], family=family)
        return {"ok": result["ok"], "reason": " ".join(messages)[:900], "messages": messages, "findings": result["findings"],
                "tailoring": record, "cv_version": (record or {}).get("cv_version") or family, "ats": ats}

    return build


def fallback_reason(config, family: str) -> str:
    """Why a job of this family gets the family DOCX as it is instead of a CV built from data ("" = built from data).

    A selection file that exists but is broken, or broken CV data next to it, is no reason: the person set the
    family up for CVs from data, so the problem is reported (the job is skipped with it) instead of hidden.
    """
    if not (Path(config.cv_selection_dir) / f"{family}.yaml").is_file():
        return f"no selection file {family}.yaml in {Path(config.cv_selection_dir).name}"
    if not Path(config.cv_data_path).is_file():
        return f"no {Path(config.cv_data_path).name}"
    try:
        import docx  # noqa: F401
    except ImportError:
        return "python-docx is not installed"
    return ""


def other_profiles(directory: str | Path, family: str) -> dict[str, str]:
    """The profile texts of the person's other families (candidates for the profile of one job)."""
    found = {}
    for path in iter_families(directory):
        if path.stem == family:
            continue
        try:
            raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            continue
        if isinstance(raw, Mapping) and _text(raw.get("profile")):
            found[path.stem] = _text(raw.get("profile"))
    return found


def tailored_selection(
    config, family: str, selection: Mapping[str, Any], cv_data: Mapping[str, Any], profile: Mapping[str, Any], *,
    ad: str, title: str, employer: str, tier2: Iterable[str] = (),
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """The family's selection tailored to one ad (jobfilter/tailoring.py), and the record for the package.

    Tailoring needs the evidence ledger (only confirmed T1 entries may become CV lines): without a valid ledger, or
    without an ad text, the family's selection is used as it is and no record is written.
    """
    from . import evidence, requirements, tailoring
    facts = evidence.configured()
    if not evidence.ready() or not ad.strip():
        return dict(selection), None
    tier2 = list(tier2)
    selection = {**selection, "family": family}  # the file's family (B02.yaml is B02), whatever its family line says
    matrix = requirements.build(ad, title, employer, tools=[*tier2, *(str(skill) for skill in cv_data.get("skills") or [])])
    result = tailoring.tailor(cv_data, selection, profile, matrix, ledger=facts["ledger"], tier2=tier2,
                              other_profiles=other_profiles(getattr(config, "cv_selection_dir", "."), family),
                              ad=ad, title=title, employer=employer)
    content, family_content = cv_content(cv_data, result.selection, profile), cv_content(cv_data, result.base, profile)
    return result.selection, tailoring.record(result, content, family_content)


def package_context(folder: str | Path, config) -> dict[str, Any]:
    """What rebuilding a package's CV needs: its record, manifest, ad, the person's CV data and profile."""
    import json
    from .cvdata import load_cv_data
    from .tailoring import RECORD_NAME
    folder = Path(folder)
    record = json.loads((folder / RECORD_NAME).read_text(encoding="utf-8"))
    manifest = json.loads((folder / "application.json").read_text(encoding="utf-8-sig"))
    try:
        brief = json.loads((folder / "letter_brief.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        brief = {}
    profile = yaml.safe_load(Path(config.applicant_profile_path).read_text(encoding="utf-8")) or {}
    try:
        bank = yaml.safe_load(Path(config.answer_bank_path).read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        bank = {}
    tier2 = [str(item) for item in (bank.get("tier2_skills") or []) if str(item).strip()] if isinstance(bank, Mapping) else []
    cv_data = load_cv_data(config.cv_data_path, tier2_skills=tier2, profile=profile)
    return {"folder": folder, "record": record, "manifest": manifest, "profile": profile, "cv_data": cv_data,
            "ad": str(brief.get("ad_text_full") or brief.get("ad_text") or ""), "title": str(manifest.get("title") or ""),
            "employer": str(manifest.get("employer") or ""),
            # The folder of the selection files: the photo a selection names lies there (Setup for anyone, D).
            "selection_dir": Path(config.cv_selection_dir)}


def rebuild_package_cv(context: Mapping[str, Any], record: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Build the package's CV from its record (the family selection with the active changes) and save the record.

    The CV file is replaced only when the evidence checker finds nothing; the manifest then gets the new CV version
    and the number of active changes. Returns {"ok", "reason", "cv_version", "changes"}.
    """
    from . import tailoring
    from .safeio import atomic_write_json
    folder = Path(context["folder"])
    record = dict(record if record is not None else context["record"])
    manifest = dict(context["manifest"])
    cv_data, profile = context["cv_data"], context["profile"]
    changes = tailoring.changes_of(record)
    selection = validate_selection(tailoring.apply(record["base"], record["plan"], changes), cv_data)
    target = folder / str(record.get("cv_file") or manifest.get("selected_cv") or "")
    built = build_job_cv(cv_data, selection, profile, target if target.name else None, ad=context["ad"],
                         title=context["title"], employer=context["employer"], base_dir=context.get("selection_dir"))
    if not built["ok"]:
        from .cvmessages import explain_all
        return {"ok": False, "reason": " ".join(explain_all(built["findings"], built["content"],
                                                             family=str(record.get("family") or "")))[:900]}
    _discard(target.with_suffix(".txt"))
    if target.name:
        manifest["cv_github_projects"] = place_recorded_projects(target, manifest.get("cv_github_projects") or [])
    content, family = built["content"], cv_content(cv_data, record["base"], profile)
    version = record["family"] if body_text(content) == body_text(family) else tailoring.cv_version(record["family"], content)
    record["cv_version"] = version
    record["changes"] = [change.as_dict() for change in changes]
    active = sum(1 for change in changes if change.active)
    manifest.update({"cv_version": version, "cv_changes": active})
    if record.get("approved"):
        manifest["cv_approved_at"] = record["approved"]
    atomic_write_json(folder / tailoring.RECORD_NAME, record)
    atomic_write_json(folder / "application.json", manifest)
    return {"ok": True, "reason": "", "cv_version": version, "changes": active}


def place_recorded_projects(cv_path: Path, recorded: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Put the package's GitHub project lines (manifest ``cv_github_projects``) back into a CV rebuilt from data.

    A rebuilt CV has the selection's own projects again; the lines prepare placed are written into the same slots
    (``applications.place_projects_in_cv``). Returns the records of the projects the CV shows now; records
    without a CV line (packages prepared before 2026-11-29) are kept as they are and place nothing.
    """
    records = [dict(item) for item in recorded if isinstance(item, Mapping)]
    lines = [item for item in records if _text(item.get("cv_line")) and _text(item.get("title"))]
    if not lines or not Path(cv_path).is_file():
        return records
    from .applications import place_projects_in_cv
    from .github_projects import Project
    shown = {title.casefold() for title in place_projects_in_cv(cv_path, [
        Project(repo=_text(item.get("repo")) or _text(item.get("title")), title=_text(item.get("title")),
                cv_line=_text(item.get("cv_line")), url=_text(item.get("url")), use=True) for item in lines])}
    return [item for item in records if not _text(item.get("cv_line")) or _text(item.get("title")).casefold() in shown]


# ------------------------------------------------------------------------------------------------- from a family CV


def _fold(value: object) -> str:
    from .germantext import fold
    return " ".join(fold(value).split())


def selection_from_family(
    family_cv: Mapping[str, Any], cv_data: Mapping[str, Any], profile: Mapping[str, Any], *, family: str = "",
) -> tuple[dict[str, Any], list[str], list[str]]:
    """Derive a selection file from today's family CV (stage 6 content YAML).

    Returns (selection, notes, problems). Problems are differences the CV data must settle first (a role or a level
    that differs, a station missing from lebenslauf_daten.yaml); notes say what the selection keeps as written
    (dates, degree wording, header lines that differ from the profile).
    """
    from .cvdata import stations
    known = stations(cv_data)
    notes: list[str] = []
    problems: list[str] = []
    selection: dict[str, Any] = {"family": family, "profile": _text(family_cv.get("profile"))}
    head = header(profile)
    given = family_cv.get("header") or {}
    override = {key: value for key, value in given.items() if value != head.get(key)}
    if override:
        selection["header"] = override
        notes.append("header: " + ", ".join(sorted(override)) + " differ from the profile and stay as in the family CV")
    picked = []
    for index, item in enumerate(family_cv.get("experience") or [], 1):
        employer, role = _fold(item.get("employer")), _fold(item.get("role"))
        matches = [key for key, entry in known.items() if entry["section"] == "work" and _fold(entry["employer"]) == employer]
        exact = [key for key in matches if _fold(known[key]["title"]) == role]
        if not exact:
            titles = ", ".join(known[key]["title"] for key in matches) or "no station"
            problems.append(f"experience {index}: {item.get('role')} at {item.get('employer')} is not a station of "
                            f"lebenslauf_daten.yaml (found: {titles})")
            continue
        entry = known[exact[0]]
        station: dict[str, Any] = {"id": exact[0]}
        written = _text(item.get("dates"))
        if written != dates(entry["start"], entry["end"], entry["current"]):
            station["dates"] = written
            notes.append(f"experience {index}: dates '{written}' kept as written")
        bullets = [_text(text) for text in item.get("bullets") or []]
        if bullets != list(entry.get("description") or []):
            station["bullets"] = bullets
        if _text(item.get("location")):
            station["location"] = _text(item.get("location"))  # the person's CV shows the place: it stays
        picked.append(station)
    selection["stations"] = picked
    schooling = []
    for index, item in enumerate(family_cv.get("education") or [], 1):
        school = _fold(item.get("institution"))
        matches = [key for key, entry in known.items() if entry["section"] == "education" and _fold(entry["school"]) == school]
        degree = _text(item.get("degree"))
        exact = [key for key in matches if _fold(degree).startswith(_fold(known[key]["degree"]))] or matches[:1]
        if not exact:
            problems.append(f"education {index}: {item.get('institution')} is not a school in lebenslauf_daten.yaml")
            continue
        entry = known[exact[0]]
        record: dict[str, Any] = {"id": exact[0]}
        if degree != " ".join(part for part in (entry["degree"], entry.get("field", "")) if part):
            record["degree"] = degree
            notes.append(f"education {index}: degree '{degree}' kept as written")
        written = _text(item.get("dates"))
        if written != dates(entry["start"], entry["end"]):
            record["dates"] = written
            notes.append(f"education {index}: dates '{written}' kept as written")
        if _text(item.get("location")):
            record["location"] = _text(item.get("location"))
        schooling.append(record if len(record) > 1 else exact[0])
    selection["education"] = schooling
    selection["competencies"] = [{"name": _text(item.get("name")), "details": _text(item.get("details"))}
                                 for item in family_cv.get("competencies") or [] if isinstance(item, Mapping)]
    levels = {_fold(item["language"]): (item["language"], item["level"]) for item in cv_data.get("languages") or []}
    chosen = []
    for text in family_cv.get("languages") or []:
        name, _, level = str(text).partition(":")
        found = levels.get(_fold(name))
        if not found:
            problems.append(f"languages: {name.strip()} is not in lebenslauf_daten.yaml")
        elif _fold(level) != _fold(found[1]):
            problems.append(f"languages: {name.strip()} is {level.strip()} in the family CV but {found[1]} in lebenslauf_daten.yaml")
        else:
            chosen.append(found[0])
    if chosen != [item["language"] for item in cv_data.get("languages") or []]:
        selection["languages"] = chosen
    for key in ("projects", "publications", "career_breaks", "interests", "basic_knowledge"):
        selection[key] = list(family_cv.get(key) or [])
    selection["photo"] = family_cv.get("photo") or False
    return selection, notes, problems


def same_cv(left: Mapping[str, Any], right: Mapping[str, Any]) -> list[str]:
    """Lines that differ between two CVs' text twins (empty: the same CV)."""
    import difflib
    a, b = content_lines(left), content_lines(right)
    return [] if a == b else [line for line in difflib.unified_diff(a, b, "family CV", "from data", lineterm="", n=0)]


def selection_yaml(selection: Mapping[str, Any]) -> str:
    return yaml.safe_dump(dict(selection), allow_unicode=True, sort_keys=False, width=110)


def iter_families(directory: str | Path) -> Iterable[Path]:
    return sorted(Path(directory).glob("B[0-9][0-9].yaml"))
