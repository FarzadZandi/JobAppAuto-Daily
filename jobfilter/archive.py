"""Application archive: one Excel tracker with the CV and letter text of every application.

The layout follows the configured tracker (sheets "Bewerbungen", "Nicht beworben", "Legende"; the
same first thirteen columns), so earlier entries carry over unchanged. The pipeline adds and updates
its own rows by application ID and never edits the columns the user owns (Ergebnis, Quelle, Notizen).
When an application is marked submitted, the documents that were sent are copied next to the tracker.
"""
from __future__ import annotations

import json
import re
import shutil
from io import BytesIO
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Mapping

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.hyperlink import Hyperlink
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.worksheet import Worksheet

from .applications import FULL_AD_MAX_CHARS, is_legacy_manifest
from .autofill import cv_text, docx_paragraphs, repair_mojibake
from .config import APPLICATION_FORMATS
from .store import canonicalize_url
from .safeio import discard as _discard, move as _move

TRACKER_NAME = "Bewerbungs_Tracker.xlsx"
SHEET = "Bewerbungen"
HEADERS = (
    "Datum", "Unternehmen", "Position", "Typ", "JD-Sprache", "Score", "Lebenslauf", "Entscheidung",
    "Ergebnis", "Quelle", "Notizen", "CV_Output", "Anschreiben_Output", "ID", "Ort", "Link", "Ordner", "CV_Version",
    "Stellenanzeige",
)
NOT_APPLIED_HEADERS = (
    "Datum", "Unternehmen", "Position", "JD-Sprache", "Score", "Grund", "Anschreiben_Output",
)
WIDTHS = {
    "Datum": 12, "Unternehmen": 28, "Position": 44, "Typ": 12, "JD-Sprache": 11, "Score": 20, "Lebenslauf": 11,
    "Entscheidung": 18, "Ergebnis": 28, "Quelle": 16, "Notizen": 60, "CV_Output": 40, "Anschreiben_Output": 40,
    "ID": 14, "Ort": 20, "Link": 30, "Ordner": 40, "CV_Version": 14, "Stellenanzeige": 60,
}
DECISIONS = ("Paket erstellt", "Beworben", "Nicht beworben")
RESULTS = ("Offen", "Abgelehnt (Formschreiben)", "Abgelehnt, Grund genannt", "Interview", "Angebot")
LEGEND = (
    ("Feld", "Zulässige Werte und Bedeutung"),
    ("Datum", "JJJJ-MM-TT. Bei 'Paket erstellt' das Datum des Anschreibens, bei 'Beworben' der Tag der Einreichung."),
    ("Typ", "Vollzeit | Teilzeit | WS | Praktikum | Hilfskraft | Trainee | Ausbildung | Festanstellung | unklar"),
    ("Score", "Punkte und Band aus der Pipeline (z. B. '12 Punkte (PRIORITY)'). Ältere Zeilen: X/10 aus dem Fit-Read."),
    ("Lebenslauf", "configured CV families. Welche der zehn Fassungen verwendet wurde."),
    ("Entscheidung", "Paket erstellt | Beworben | Nicht beworben. Die Pipeline setzt 'Beworben' erst, wenn die Einreichung bestätigt ist."),
    ("Ergebnis", "Offen | Abgelehnt (Formschreiben) | Abgelehnt, Grund genannt | Interview | Angebot. Wird von Hand gepflegt."),
    ("Quelle", "Woher die Information stammt: Pipeline | E-Mail | Portal."),
    ("CV_Output", "Ganzer Text des Lebenslaufs, der für diese Bewerbung angehängt wurde (die Fassung steht in Lebenslauf)."),
    ("Anschreiben_Output", "Text des Anschreibens, das für diese Bewerbung angehängt wurde."),
    ("ID", "Kennung des Bewerbungspakets. Zeilen ohne ID wurden von Hand eingetragen."),
    ("Ordner", "Bei 'Beworben': Ordner mit den eingereichten PDFs. Sonst der Paketordner."),
    ("Regel", "Die Pipeline ändert nie die Spalten Ergebnis, Quelle und Notizen einer vorhandenen Zeile."),
    ("Regel", "Ein Eintrag wird nie gelöscht. Korrekturen kommen in die Spalte Notizen."),
    ("Stellenanzeige", "Ganzer Text der Stellenanzeige, auf die sich die Bewerbung bezieht."),
    ("CV_Version", "Fassung des Lebenslaufs, die angehängt wurde: die Familie (B01) oder die an die Stelle angepasste Fassung "
                   "(B01-3fa9c2). Jede Änderung mit ihrem Grund steht in cv_tailoring.json im Paketordner."),
)
EXTRA_LEGEND = (*LEGEND[8:13], LEGEND[-1])
CHANCE_LEGEND = ("Chance", "Chance auf eine Einladung (0 bis 100) beim Klick auf 'Ich bewerbe mich', nur für Sie: "
                           "Muss-Anforderungen mit Nachweis, Jahre, Sprachen, Abschluss, Nähe zu Ihren Zielfeldern. "
                           "tools/chance_report.py vergleicht sie später mit der Spalte Ergebnis.")
# The sheet "Texte" (setting tracker_texts, Tracker and Answers chat): one row per sent application with the full text
# of the job ad, the CV and the cover letter that were sent. Excel holds at most 32,767 characters in one cell, so a
# longer text goes on in the columns "<Name>_Teil2", "<Name>_Teil3" of the same row; the "Zeichen_" columns give the
# full length, and the parts read in order give the text back exactly.
TEXT_SHEET = "Texte"
TEXT_HEADERS = (
    "ID", "Unternehmen", "Position", "Datum", "CV_Version", "Quelle_Stellenanzeige", "Zeichen_Stellenanzeige",
    "Zeichen_Lebenslauf", "Zeichen_Anschreiben", "Stellenanzeige", "Lebenslauf", "Anschreiben",
)
TEXT_WIDTHS = {"ID": 14, "Unternehmen": 28, "Position": 40, "Datum": 12, "CV_Version": 14, "Quelle_Stellenanzeige": 18,
               "Zeichen_Stellenanzeige": 12, "Zeichen_Lebenslauf": 12, "Zeichen_Anschreiben": 12,
               "Stellenanzeige": 60, "Lebenslauf": 60, "Anschreiben": 60}
CELL_LIMIT = 32000
# The sheet "Schlüsselwörter" (setting ats_match, ATS Match chat): one row per prepared job, on the person's own
# computer only (nothing is uploaded): the ad's text, its keywords, those the CV and the letter carry, those no
# confirmed fact backs, and the match estimate before and after writing. Updated as the job moves on; never deleted.
ATS_SHEET = "Schlüsselwörter"
ATS_HEADERS = (
    "ID", "Unternehmen", "Position", "Datum", "Sprache_Anzeige", "Schlüsselwörter", "Muss", "Im_Lebenslauf",
    "Im_Anschreiben", "Ohne_Beleg", "Nur_Grundkenntnisse", "Schätzung_vorher_Prozent", "Muss_belegt",
    "Lebenslauf_Prozent", "Anschreiben_Prozent", "Beide_Prozent", "Muss_im_Lebenslauf_Prozent", "Knock-out",
    "Abgelehnte_Zeilen", "Zeichen_Stellenanzeige", "Stellenanzeige",
)
ATS_LEGEND = (
    ("Blatt Schlüsselwörter", "Eine Zeile je vorbereiteter Stelle (ATS Match): die Stellenanzeige, ihre Schlüsselwörter, welche "
                              "davon im Lebenslauf und im Anschreiben stehen, welche kein bestätigter Fakt belegt, und die "
                              "Übereinstimmung vorher (Schätzung) und nachher. Nur auf diesem Computer, nichts wird hochgeladen."),
    ("Übereinstimmung", "Eine Schätzung der Übereinstimmung, kein ATS-Score: keine öffentliche Quelle zeigt eine Formel für alle "
                        "Bewerbermanagementsysteme. Knock-out-Bedingungen (Sprache, Jahre, ausdrücklich verlangte Punkte) stehen getrennt."),
)
AD_FILE = "stellenanzeige.txt"
TEXT_LEGEND = (
    ("Texte", "Link zur Zeile dieser Bewerbung im Blatt 'Texte' (nur bei eingereichten Bewerbungen)."),
    ("Blatt Texte", "Eine Zeile je eingereichter Bewerbung: der vollständige Text der Stellenanzeige, des gesendeten "
                    "Lebenslaufs (die angepasste Fassung, siehe CV_Version) und des gesendeten Anschreibens. Ein Text "
                    "über 32.000 Zeichen geht in den Spalten '<Name>_Teil2', '<Name>_Teil3' weiter; die Spalten "
                    "'Zeichen_...' nennen die volle Länge. Quelle_Stellenanzeige: vollständig, gekürzt (die ersten "
                    "15.000 Zeichen) oder Auszug."),
)
# Tracker "Typ" for each format of the setting application_formats, keyed by its employment_format label.
TRACKER_TYPES = {APPLICATION_FORMATS[name]: typ for name, typ in (
    ("vollzeit", "Vollzeit"), ("teilzeit", "Teilzeit"), ("werkstudent", "WS"),
    ("praktikum", "Praktikum"), ("hilfskraft", "Hilfskraft"), ("trainee", "Trainee"),
    ("ausbildung", "Ausbildung"),
)}
HEADER_FILL = PatternFill("solid", fgColor="1F3864")
HEADER_FONT = Font(bold=True, color="FFFFFF")
DATE_LINE = re.compile(r"^\d{1,2}\.\d{1,2}\.\d{4}$")
SUBJECT_LINE = re.compile(r"^(?:Bewerbung\s+(?:als|um)\b|Application\s+for\b)", re.IGNORECASE)
GERMAN_WORDS = re.compile(r"\b(?:und|der|die|das|mit|für|wir|sie|ist|von)\b", re.IGNORECASE)
ENGLISH_WORDS = re.compile(r"\b(?:and|the|with|for|you|our|are|of|to|will)\b", re.IGNORECASE)


class ArchiveBusy(RuntimeError):
    """The tracker is open in Excel, so it cannot be written."""


def tracker_type(employment_format: object) -> str:
    """Typ for a tracker row. Packages without a stored format come from the full-time queue."""
    label = str(employment_format or "").strip().upper()
    return TRACKER_TYPES.get(label, "unklar") if label else "Vollzeit"


def letter_document_text(path: str | Path) -> str:
    """The attached letter from its subject line through the signature."""
    paragraphs = docx_paragraphs(path)
    salutation = next((i for i, text in enumerate(paragraphs) if text.startswith(("Sehr geehrte", "Guten Tag", "Dear"))), 0)
    start = next((i for i, text in enumerate(paragraphs[:salutation + 1]) if SUBJECT_LINE.match(text)), salutation)
    end = len(paragraphs)
    for index in range(salutation, len(paragraphs)):
        if paragraphs[index].startswith(("Mit freundlichen Grüßen", "Kind regards", "Best regards")):
            end = next((j for j in range(index + 1, len(paragraphs)) if paragraphs[j]), index) + 1
            break
    text = "\n".join(paragraphs[start:end]).strip()
    return re.sub(r"\n{3,}", "\n\n", text)


def _clean_letter_cell(text: object) -> str:
    """Remove an old address/date prefix while preserving the stored sent text."""
    value = str(text or "").strip()
    lines = value.splitlines()
    start = next((i for i, line in enumerate(lines) if SUBJECT_LINE.match(line.strip())), None)
    if start is None:
        return value
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines[start:]).strip())


def _language(text: str) -> str:
    german, english = len(GERMAN_WORDS.findall(text)), len(ENGLISH_WORDS.findall(text))
    if not german and not english:
        return ""
    return "DE" if german >= english else "EN"


def _style(sheet: Worksheet) -> None:
    headers = [cell.value for cell in sheet[1]]
    for index, name in enumerate(headers, 1):
        cell = sheet.cell(row=1, column=index)
        cell.font, cell.fill = HEADER_FONT, HEADER_FILL
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        letter = get_column_letter(index)
        width = WIDTHS.get(str(name))
        if width:
            sheet.column_dimensions[letter].width = width
        elif (sheet.column_dimensions[letter].width or 0) > 80:
            sheet.column_dimensions[letter].width = 60
    sheet.freeze_panes = "A2"
    if sheet.max_row >= 1 and headers:
        sheet.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{max(sheet.max_row, 2)}"
    # Long texts stay on one line, so every application is one compact row.
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=False)
        sheet.row_dimensions[row[0].row].height = 15


def _validations(sheet: Worksheet) -> None:
    headers = [cell.value for cell in sheet[1]]
    sheet.data_validations.dataValidation = []
    for name, values in (("Entscheidung", DECISIONS), ("Ergebnis", RESULTS)):
        if name not in headers:
            continue
        letter = get_column_letter(headers.index(name) + 1)
        # Suggestions only: values typed by hand stay allowed.
        rule = DataValidation(type="list", formula1='"' + ",".join(values) + '"', allow_blank=True, showErrorMessage=False)
        rule.add(f"{letter}2:{letter}2000")
        sheet.add_data_validation(rule)


def _ensure_headers(sheet: Worksheet, wanted: tuple[str, ...]) -> dict[str, int]:
    headers = [str(cell.value) if cell.value is not None else "" for cell in sheet[1]] if sheet.max_row else []
    headers = headers if any(headers) else []
    for name in wanted:
        if name not in headers:
            headers.append(name)
            sheet.cell(row=1, column=len(headers), value=name)
    return {name: index for index, name in enumerate(headers, 1) if name}


def open_archive(path: str | Path, *, import_from: str | Path | None = None, texts: bool = False,
                 ats: bool = False, chance: bool = False) -> Workbook:
    """Load the tracker, or create it (optionally from an existing tracker workbook).

    With ``texts`` (setting tracker_texts) an older tracker is upgraded in place: the sheet "Texte", the column
    "Texte" and their legend lines are added; no row, column or value of the existing sheets changes.
    """
    archive_path = Path(path)
    if archive_path.exists():
        # Load from memory so Windows does not retain a ZIP handle on the live
        # tracker and block the later atomic replacement.
        workbook = load_workbook(BytesIO(archive_path.read_bytes()))
    elif import_from is not None:
        workbook = load_workbook(BytesIO(Path(import_from).read_bytes()))
    else:
        workbook = Workbook()
        workbook.active.title = SHEET
    if SHEET not in workbook.sheetnames:
        workbook.create_sheet(SHEET, 0)
    _ensure_headers(workbook[SHEET], HEADERS)
    if "Nicht beworben" not in workbook.sheetnames:
        _ensure_headers(workbook.create_sheet("Nicht beworben"), NOT_APPLIED_HEADERS)
    if "Legende" not in workbook.sheetnames:
        legend = workbook.create_sheet("Legende")
        for row in LEGEND:
            legend.append(row)
        legend.column_dimensions["A"].width, legend.column_dimensions["B"].width = 24, 110
    else:
        legend = workbook["Legende"]
        known = {str(row[0].value) for row in legend.iter_rows(min_row=1) if row[0].value}
        for row in EXTRA_LEGEND:
            if row[0] not in known:
                legend.append(row)
    if texts:
        _ensure_headers(workbook[SHEET], ("Texte",))
        if TEXT_SHEET not in workbook.sheetnames:
            workbook.create_sheet(TEXT_SHEET, min(2, len(workbook.sheetnames)))
        _ensure_headers(workbook[TEXT_SHEET], TEXT_HEADERS)
        legend = workbook["Legende"]
        known = {str(row[0].value) for row in legend.iter_rows(min_row=1) if row[0].value}
        for row in TEXT_LEGEND:
            if row[0] not in known:
                legend.append(row)
    if chance:
        # Winnability (setting queue_order: chance): the column "Chance" and its legend line; nothing else changes.
        _ensure_headers(workbook[SHEET], ("Chance",))
        legend = workbook["Legende"]
        if CHANCE_LEGEND[0] not in {str(row[0].value) for row in legend.iter_rows(min_row=1) if row[0].value}:
            legend.append(CHANCE_LEGEND)
    if ats:
        # An older tracker is upgraded in place: the sheet and its legend lines are added, nothing else changes.
        if ATS_SHEET not in workbook.sheetnames:
            workbook.create_sheet(ATS_SHEET)
        _ensure_headers(workbook[ATS_SHEET], ATS_HEADERS)
        legend = workbook["Legende"]
        known = {str(row[0].value) for row in legend.iter_rows(min_row=1) if row[0].value}
        for row in ATS_LEGEND:
            if row[0] not in known:
                legend.append(row)
    return workbook


def _save(workbook: Workbook, path: Path) -> None:
    for name in (SHEET, "Nicht beworben"):
        _style(workbook[name])
    if ATS_SHEET in workbook.sheetnames:
        _style(workbook[ATS_SHEET])
    if TEXT_SHEET in workbook.sheetnames:
        _style(workbook[TEXT_SHEET])
        for index, cell in enumerate(workbook[TEXT_SHEET][1], 1):
            width = TEXT_WIDTHS.get(str(cell.value)) or (60 if str(cell.value or "").count("_Teil") else None)
            if width:
                workbook[TEXT_SHEET].column_dimensions[get_column_letter(index)].width = width
    _validations(workbook[SHEET])
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        backup = path.with_name(f"{path.stem}_backup_{datetime.now().date().isoformat()}{path.suffix}")
        if not backup.exists():
            shutil.copy2(path, backup)
    temporary = path.with_name(path.name + ".building.tmp")
    try:
        try:
            workbook.save(temporary)
        except PermissionError as error:
            raise ArchiveBusy(f"{path.name} is open in Excel. Close it, then run the step again.") from error
        # openpyxl keeps the source ZIP handle alive after load_workbook on Windows;
        # release our own handle before the atomic replacement.
        workbook.close()
        from .safeio import atomic_write_bytes
        if not atomic_write_bytes(path, temporary.read_bytes()):
            # The complete workbook remains queued in memory and will be retried by the
            # next tracker write. The status change itself must not be lost or blocked.
            return
    finally:
        try:
            _discard(temporary)
        except OSError:
            pass


def _slug(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9ÄÖÜäöüß]+", "-", value).strip("-")
    return cleaned[:40] or "Bewerbung"


def _relative(path: Path, root: Path) -> str:
    try:
        return str(path.resolve().relative_to(root.resolve()))
    except ValueError:
        return str(path)


def _local_date(stamp: object) -> str:
    try:
        return datetime.fromisoformat(str(stamp)).astimezone().date().isoformat()
    except ValueError:
        return ""


def _letter_date(letter: Path) -> str:
    """The date printed in the letter (TT.MM.JJJJ), else the file date."""
    try:
        for text in docx_paragraphs(letter)[:12]:
            if DATE_LINE.match(text):
                day, month, year = text.split(".")
                return f"{int(year):04d}-{int(month):02d}-{int(day):02d}"
    except (zipfile.BadZipFile, KeyError, OSError, ValueError):
        pass
    return datetime.fromtimestamp(letter.stat().st_mtime).date().isoformat()


def _read_text(reader, path: Path) -> str:
    """Text of a Word file; an unreadable file leaves the cell as it is instead of stopping the sync."""
    try:
        return reader(path) if path.is_file() else ""
    except (zipfile.BadZipFile, KeyError, OSError, ValueError):
        return ""


def _copy_sent(folder: Path, manifest: Mapping[str, object], target: Path) -> None:
    """Keep the documents that were sent: the PDFs, or the Word files when no PDF exists."""
    target.mkdir(parents=True, exist_ok=True)
    pdfs = sorted(folder.glob("*.pdf"))
    sources = pdfs or [folder / str(manifest.get(key, "")) for key in ("selected_cv", "cover_letter")]
    # The record of the adapted CV (every change and its reason) stays with the documents that were sent.
    for source in [*sources, folder / "cv_tailoring.json"]:
        if source.is_file() and not (target / source.name).exists():
            shutil.copy2(source, target / source.name)


def split_text(text: str, limit: int = CELL_LIMIT) -> list[str]:
    """Parts of at most ``limit`` characters that give the text back exactly when read in order.

    A cut falls on the last line break or space before the limit (within 2,000 characters), so no word is split.
    """
    parts: list[str] = []
    start = 0
    while len(text) - start > limit:
        end = start + limit
        window = start + max(1, limit - 2000)
        cut = max(text.rfind("\n", window, end), text.rfind(" ", window, end))
        if cut <= start:
            cut = end
        parts.append(text[start:cut])
        start = cut
    if text[start:]:
        parts.append(text[start:])
    return parts


def _cell_text(value: object) -> str:
    """Text Excel can hold: control characters removed, Windows line ends made plain."""
    return ILLEGAL_CHARACTERS_RE.sub("", str(value or "").replace("\r\n", "\n")).strip()


def _archived_ad(archive: Path, application_id: str) -> tuple[str, str]:
    """The ad kept in the Stellenarchiv for one application: (text, source) or ("", "")."""
    index = archive / "Stellenarchiv" / "index.csv"
    if not application_id or not index.is_file():
        return "", ""
    import csv
    try:
        rows = list(csv.DictReader(index.read_text(encoding="utf-8-sig").splitlines()))
    except (OSError, csv.Error):
        return "", ""
    for row in rows:
        if str(row.get("application_id") or "").casefold() == application_id.casefold() and row.get("file"):
            try:
                body = (archive / "Stellenarchiv" / str(row["file"])).read_text(encoding="utf-8")
            except OSError:
                continue
            text = body.split("## Stellenanzeige", 1)[-1].strip() if "## Stellenanzeige" in body else ""
            if text.endswith("> nur Auszug"):
                return text[: -len("> nur Auszug")].strip(), "Auszug"
            if text:
                return text, "gekürzt" if len(" ".join(text.split())) >= FULL_AD_MAX_CHARS else "vollständig"
    return "", ""


def package_ad_text(folder: Path, archive: Path | None = None, application_id: str = "") -> tuple[str, str]:
    """The job ad of a package and where it comes from: "vollständig", "gekürzt" (the first 15,000 characters the
    package kept before 2026-12-04) or "Auszug". The full ad is ``stellenanzeige.txt``, written with the package."""
    try:
        text = (folder / AD_FILE).read_text(encoding="utf-8")
        if text.strip():
            return repair_mojibake(text), "vollständig"
    except OSError:
        pass
    brief: dict[str, object] = {}
    try:
        brief = json.loads((folder / "letter_brief.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        pass
    full = repair_mojibake(str(brief.get("ad_text_full") or ""))
    if full and brief.get("ad_text_full_source", "full") == "full":
        return full, "gekürzt" if len(full) >= FULL_AD_MAX_CHARS else "vollständig"
    if archive is not None:
        found = _archived_ad(archive, application_id)
        if found[0]:
            return found
    excerpt = repair_mojibake(str(brief.get("ad_text") or full or ""))
    return (excerpt, "Auszug") if excerpt else ("", "")


def _text_row(sheet: Worksheet, columns: Mapping[str, int], application_id: str, company: str, position: str) -> int:
    for number in range(2, sheet.max_row + 1):
        found = str(sheet.cell(number, columns["ID"]).value or "").strip().casefold()
        if application_id and found == application_id.casefold():
            return number
        if not application_id and not found and (
                str(sheet.cell(number, columns["Unternehmen"]).value or "").strip().casefold(),
                str(sheet.cell(number, columns["Position"]).value or "").strip().casefold()) == (company.casefold(), position.casefold()):
            return number
    return max(2, sheet.max_row + 1)


def write_texts(workbook: Workbook, main_row: int, *, application_id: str, company: str, position: str, date: str,
                cv_version: str, ad: str, ad_source: str, cv: str, letter: str) -> bool:
    """Keep the sent texts of one application in the sheet "Texte" and link its tracker row there.

    A text already kept is never rewritten (it is what was sent); empty cells are filled. True when anything changed.
    """
    sheet = workbook[TEXT_SHEET]
    columns = _ensure_headers(sheet, TEXT_HEADERS)
    row = _text_row(sheet, columns, application_id, company, position)
    changed = False

    def put(name: str, value: object) -> None:
        nonlocal changed
        cell = sheet.cell(row, columns[name])
        if cell.value in (None, "") and value not in (None, ""):
            cell.value = value
            changed = True

    put("ID", application_id)
    put("Unternehmen", company)
    put("Position", position)
    put("Datum", date)
    put("CV_Version", cv_version)
    for name, raw in (("Stellenanzeige", ad), ("Lebenslauf", cv), ("Anschreiben", letter)):
        text = _cell_text(raw)
        if not text or sheet.cell(row, columns[name]).value not in (None, ""):
            continue
        for number, part in enumerate(split_text(text), 1):
            column_name = name if number == 1 else f"{name}_Teil{number}"
            column = _ensure_headers(sheet, (column_name,))[column_name]
            sheet.cell(row, column, value=part)
        sheet.cell(row, columns[f"Zeichen_{name}"], value=len(text))
        if name == "Stellenanzeige":
            sheet.cell(row, columns["Quelle_Stellenanzeige"], value=ad_source)
        changed = True
    main = workbook[SHEET]
    link_column = _ensure_headers(main, ("Texte",))["Texte"]
    cell = main.cell(main_row, link_column)
    wanted = f"Texte, Zeile {row}"
    if cell.value != wanted:
        cell.value = wanted
        cell.hyperlink = Hyperlink(ref=cell.coordinate, location=f"'{TEXT_SHEET}'!A{row}")
        changed = True
    return changed


def write_keywords(workbook: Workbook, folder: Path, manifest: Mapping[str, object], *, archive: Path | None = None) -> bool:
    """Keep one job's ATS Match figures in the sheet "Schlüsselwörter" (from the package's ats_match.json). The ad's
    text is kept once; the figures follow the job (the measured shares arrive after the documents are written)."""
    try:
        record = json.loads((folder / "ats_match.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    sheet = workbook[ATS_SHEET]
    columns = _ensure_headers(sheet, ATS_HEADERS)
    application_id = str(manifest.get("application_id") or "")
    company, position = str(manifest.get("employer") or ""), str(manifest.get("title") or "")
    row = _text_row(sheet, columns, application_id, company, position)
    rows = record.get("match", {}).get("rows") or []
    after = record.get("after") or {}
    marks = {item["concept"]: item for item in after.get("keywords") or []}
    estimate = record.get("estimate") or {}
    knockouts = []
    for language in record.get("match", {}).get("languages") or []:
        if not language.get("met") and language.get("priority") != "nice":
            knockouts.append(f"{language.get('name')} {language.get('level') or ''}".strip())
    years = record.get("match", {}).get("years") or {}
    if years.get("asked") and not years.get("met"):
        knockouts.append(f"{years['asked']} Jahre Erfahrung")
    knockouts += [item["term"] for item in rows if item.get("knockout") and item["status"] != "backed"]
    written = record.get("written") or {}
    values = {
        "ID": application_id, "Unternehmen": company, "Position": position,
        "Datum": str(manifest.get("generated_at") or manifest.get("created_at") or "")[:10],
        "Sprache_Anzeige": (record.get("extraction") or {}).get("language", ""),
        "Schlüsselwörter": "; ".join(item["term"] for item in rows),
        "Muss": "; ".join(item["term"] for item in rows if item["priority"] in {"must", "title"}),
        "Im_Lebenslauf": "; ".join(item["term"] for item in rows if marks.get(item["concept"], {}).get("cv")),
        "Im_Anschreiben": "; ".join(item["term"] for item in rows if marks.get(item["concept"], {}).get("letter")),
        "Ohne_Beleg": "; ".join(item["term"] for item in rows if item["status"] == "missing"),
        "Nur_Grundkenntnisse": "; ".join(item["term"] for item in rows if item["status"] == "basic"),
        "Schätzung_vorher_Prozent": estimate.get("percent"),
        "Muss_belegt": f"{(estimate.get('must') or {}).get('backed', '')} von {(estimate.get('must') or {}).get('keywords', '')}",
        "Lebenslauf_Prozent": after.get("cv_percent"), "Anschreiben_Prozent": after.get("letter_percent"),
        "Beide_Prozent": after.get("both_percent"),
        "Muss_im_Lebenslauf_Prozent": (after.get("must") or {}).get("cv_percent"),
        "Knock-out": "; ".join(knockouts),
        "Abgelehnte_Zeilen": len(written.get("refused") or []) if written else None,
    }
    changed = False
    for name, value in values.items():
        cell = sheet.cell(row, columns[name])
        value = _cell_text(value) if isinstance(value, str) else value
        if value in (None, "") or cell.value == value:
            continue
        cell.value = value
        changed = True
    if sheet.cell(row, columns["Stellenanzeige"]).value in (None, ""):
        ad, _ = package_ad_text(folder, archive, application_id)
        text = _cell_text(ad)
        if text:
            for number, part in enumerate(split_text(text), 1):
                name = "Stellenanzeige" if number == 1 else f"Stellenanzeige_Teil{number}"
                column = _ensure_headers(sheet, (name,))[name]
                sheet.cell(row, column, value=part)
            sheet.cell(row, columns["Zeichen_Stellenanzeige"], value=len(text))
            changed = True
    return changed


def sync_archive(output_dir: str | Path, archive_dir: str | Path, *, import_from: str | Path | None = None,
                 texts: bool = False, ats: bool = False, chance: bool = False) -> dict[str, object]:
    """Add or update the tracker rows of all packages that have a cover letter.

    With ``texts`` (setting tracker_texts) every application marked as sent also keeps the full text of its job ad, of
    the CV and of the cover letter that were sent in the sheet "Texte"; rows marked as sent in an older tracker get
    theirs from the package when it is still there, else from the tracker's own CV and letter columns.
    """
    packages = Path(output_dir)
    archive = Path(archive_dir)
    path = archive / TRACKER_NAME
    workbook = open_archive(path, import_from=import_from, texts=texts, ats=ats, chance=chance)
    sheet = workbook[SHEET]
    columns = _ensure_headers(sheet, HEADERS + (("Chance",) if chance else ()))
    not_applied = workbook["Nicht beworben"]
    _ensure_headers(not_applied, NOT_APPLIED_HEADERS)

    package_letters: list[dict[str, object]] = []
    for manifest_path in sorted(packages.glob("*/application.json"), key=lambda item: item.parent.name.casefold()):
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        if is_legacy_manifest(manifest):
            continue
        letter_path = manifest_path.parent / str(manifest.get("cover_letter") or "")
        package_letters.append({
            "id": str(manifest.get("application_id") or "").casefold(),
            "job": (str(manifest.get("employer") or "").casefold(), str(manifest.get("title") or "").casefold()),
            "letter": letter_path if letter_path.is_file() else None,
        })

    by_package_id = {str(item["id"]): item for item in package_letters if item["id"]}
    by_package_job = {item["job"]: item for item in package_letters if all(item["job"])}
    backfill = {"filled": 0, "cleaned": 0, "left_empty": 0, "reasons": {}}

    def backfill_sheet(target: Worksheet) -> None:
        target_columns = _ensure_headers(target, NOT_APPLIED_HEADERS if target.title == "Nicht beworben" else HEADERS)
        for number in range(2, target.max_row + 1):
            def cell_text(name: str) -> str:
                column = target_columns.get(name)
                return str(target.cell(number, column).value or "").strip() if column else ""

            package = by_package_id.get(cell_text("ID").casefold())
            if package is None:
                package = by_package_job.get((cell_text("Unternehmen").casefold(), cell_text("Position").casefold()))
            if package is None:
                # Manual tracker rows are never changed, but empty letter cells are accounted for.
                letter_column = target_columns["Anschreiben_Output"]
                if any(target.cell(number, column).value not in (None, "") for column in range(1, target.max_column + 1)) \
                        and target.cell(number, letter_column).value in (None, ""):
                    backfill["left_empty"] += 1
                    reasons = backfill["reasons"]
                    reasons["no matching package"] = reasons.get("no matching package", 0) + 1
                continue
            letter_path = package["letter"]
            letter_cell = target.cell(number, target_columns["Anschreiben_Output"])
            if not letter_path:
                if letter_cell.value in (None, ""):
                    backfill["left_empty"] += 1
                    reasons = backfill["reasons"]
                    reasons["package has no letter DOCX"] = reasons.get("package has no letter DOCX", 0) + 1
                continue
            if letter_cell.value in (None, ""):
                body = _read_text(letter_document_text, Path(letter_path))
                if body:
                    letter_cell.value = body[:32000]
                    backfill["filled"] += 1
                else:
                    backfill["left_empty"] += 1
                    reasons = backfill["reasons"]
                    reasons["letter DOCX could not be read"] = reasons.get("letter DOCX could not be read", 0) + 1
            else:
                cleaned = _clean_letter_cell(letter_cell.value)
                if cleaned != str(letter_cell.value).strip():
                    letter_cell.value = cleaned[:32000]
                    backfill["cleaned"] += 1

    backfill_sheet(sheet)
    backfill_sheet(not_applied)

    def value(row: int, name: str) -> str:
        cell = sheet.cell(row=row, column=columns[name]).value
        return "" if cell is None else str(cell).strip()

    by_id: dict[str, int] = {}
    by_job: dict[tuple[str, str], int] = {}
    for row in range(2, sheet.max_row + 1):
        if value(row, "ID"):
            by_id[value(row, "ID").lower()] = row
        elif value(row, "Unternehmen"):
            by_job[(value(row, "Unternehmen").casefold(), value(row, "Position").casefold())] = row

    added = updated = saved = kept_texts = 0
    handled: set[int] = set()  # tracker rows of a package (their texts come from the package)
    for manifest_path in sorted(packages.glob("*/application.json"), key=lambda item: item.parent.name.casefold()):
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        if is_legacy_manifest(manifest):
            continue
        folder = manifest_path.parent
        application_id = str(manifest.get("application_id", "")).lower()
        status = str(manifest.get("submission_status") or "")
        letter = folder / str(manifest.get("cover_letter") or "")
        has_letter = bool(manifest.get("cover_letter")) and letter.is_file()
        row = by_id.get(application_id)
        if row is None:
            row = by_job.get((str(manifest.get("employer", "")).casefold(), str(manifest.get("title", "")).casefold()))
        if status in {"skipped", "expired"}:
            decision = "Nicht beworben"
            if row is None:
                continue  # never offered for sending: nothing to record
        elif status == "submitted":
            decision = "Beworben"
        elif has_letter and status in {"not_submitted", "approved", "opened", "failed"}:
            decision = "Paket erstellt"
        else:
            continue

        def put(name: str, content: object, *, only_if_empty: bool = False) -> None:
            cell = sheet.cell(row=row, column=columns[name])
            if only_if_empty and cell.value not in (None, ""):
                return
            cell.value = content

        is_new = row is None
        if is_new:
            row = sheet.max_row + 1 if sheet.max_row > 1 or sheet.cell(row=1, column=1).value else 2
            row = max(row, 2)
            added += 1
        corrected_submission = bool(manifest.get("submission_correction_at")) and status != "submitted"
        frozen = (not is_new) and value(row, "Entscheidung").startswith("Beworben") and not corrected_submission
        put("ID", application_id)
        put("Unternehmen", manifest.get("employer", ""), only_if_empty=True)
        put("Position", manifest.get("title", ""), only_if_empty=True)
        put("Ort", manifest.get("location", ""), only_if_empty=True)
        put("Typ", tracker_type(manifest.get("employment_format")), only_if_empty=True)
        put("Lebenslauf", str(manifest.get("primary_cv_family", ""))[:3], only_if_empty=True)
        put("Score", f"{float(manifest.get('score') or 0):g} Punkte ({manifest.get('band', '')})", only_if_empty=True)
        put("Ergebnis", "Offen", only_if_empty=True)
        source = "manual" if str(manifest.get("board") or "").casefold() == "manual" else "Pipeline"
        put("Quelle", source, only_if_empty=True)
        brief_path = folder / "letter_brief.json"
        ad_text = ""
        if brief_path.exists():
            ad_text = repair_mojibake(str(json.loads(brief_path.read_text(encoding="utf-8-sig")).get("ad_text") or ""))
        put("JD-Sprache", _language(ad_text), only_if_empty=True)
        notes = [f"Treffer: {manifest.get('family_hits')}" if manifest.get("family_hits") else "",
                 f"Sprachhinweis: {manifest.get('language_flags')}" if manifest.get("language_flags") else ""]
        put("Notizen", ". ".join(note for note in notes if note), only_if_empty=True)
        if source == "manual":
            link = str(manifest.get("url") or manifest.get("application_url") or "")
        else:
            link = str(manifest.get("application_url") or manifest.get("url") or "")
        if link and not frozen:
            cell = sheet.cell(row=row, column=columns["Link"], value=link)
            cell.hyperlink = link
        if not frozen:
            if manifest.get("cv_version"):
                put("CV_Version", str(manifest["cv_version"]))
            at_confirmation = manifest.get("chance_at_confirmation")
            if chance and isinstance(at_confirmation, Mapping) and at_confirmation.get("score") is not None:
                put("Chance", int(at_confirmation["score"]))
            if has_letter:
                family = str(manifest.get("primary_cv_family", ""))
                cv_path = folder / str(manifest.get("selected_cv", ""))
                cv_body = _read_text(cv_text, cv_path)
                if cv_body:
                    put("CV_Output", cv_body[:32000])
                letter_body = _read_text(letter_document_text, letter)
                if letter_body:
                    put("Anschreiben_Output", letter_body[:32000])
            if has_letter:
                ad_full, _ = package_ad_text(folder, archive, application_id)
                if ad_full:
                    put("Stellenanzeige", ad_full[:32000])
            date = _local_date(manifest.get("status_updated_at")) if decision == "Beworben" else ""
            if not date and has_letter:
                date = _letter_date(letter)
            if date:
                put("Datum", date)
            shown = folder
            if decision == "Beworben":
                shown = archive / "Unterlagen" / f"{date or 'ohne-Datum'}_{_slug(str(manifest.get('employer', '')))}_{application_id}"
                _copy_sent(folder, manifest, shown)
                saved += 1
            cell = sheet.cell(row=row, column=columns["Ordner"], value=_relative(shown, archive.parent))
            cell.hyperlink = _relative(shown, archive).replace("\\", "/") if shown.is_relative_to(archive) else None
        if frozen and has_letter and not value(row, "Stellenanzeige"):
            # A sent row stays as it was sent; the ad's text is added once (2026-12-18).
            ad_full, _ = package_ad_text(folder, archive, application_id)
            if ad_full:
                put("Stellenanzeige", ad_full[:32000])
        if not is_new and value(row, "Entscheidung") != decision:
            updated += 1
        put("Entscheidung", decision)
        by_id[application_id] = row
        handled.add(row)
        if texts and decision == "Beworben" and not value(row, "Texte"):
            cv_cell = value(row, "CV_Output")
            family = str(manifest.get("primary_cv_family", ""))
            cv_body = _read_text(cv_text, folder / str(manifest.get("selected_cv", ""))) if manifest.get("selected_cv") else ""
            if not cv_body and family and cv_cell.startswith(family):
                cv_body = cv_cell[len(family):].lstrip("\n")
            letter_body = (_read_text(letter_document_text, letter) if has_letter else "") or value(row, "Anschreiben_Output")
            ad, ad_source = package_ad_text(folder, archive, application_id)
            kept_texts += write_texts(
                workbook, row, application_id=application_id, company=value(row, "Unternehmen"),
                position=value(row, "Position"), date=value(row, "Datum"), cv_version=value(row, "CV_Version"),
                ad=ad, ad_source=ad_source, cv=cv_body or cv_cell, letter=letter_body,
            )
    if texts:
        # Rows marked as sent without a package (an older tracker, rows typed by hand): their own cells.
        for number in range(2, sheet.max_row + 1):
            if number in handled or not value(number, "Entscheidung").startswith("Beworben") or value(number, "Texte"):
                continue
            application_id = value(number, "ID").lower()
            cv_cell = value(number, "CV_Output")
            family = value(number, "Lebenslauf")
            if family and cv_cell.startswith(family) and "\n\n" in cv_cell[:80]:
                cv_cell = cv_cell.split("\n\n", 1)[1]
            ad, ad_source = _archived_ad(archive, application_id)
            kept_texts += write_texts(
                workbook, number, application_id=application_id, company=value(number, "Unternehmen"),
                position=value(number, "Position"), date=value(number, "Datum"), cv_version=value(number, "CV_Version"),
                ad=ad, ad_source=ad_source, cv=cv_cell, letter=value(number, "Anschreiben_Output"),
            )
    keyword_rows = 0
    if ats:
        # Every prepared job with an ATS Match record, sent or not (the person's own computer only).
        for manifest_path in sorted(packages.glob("*/application.json")):
            if not (manifest_path.parent / "ats_match.json").is_file():
                continue
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                continue
            keyword_rows += write_keywords(workbook, manifest_path.parent, manifest, archive=archive)
    _save(workbook, path)
    return {
        "path": path, "added": added, "updated": updated, "documents_saved": saved,
        "rows": sheet.max_row - 1, "letter_backfill": backfill, "texts": kept_texts, "keywords": keyword_rows,
    }


def record_manual_not_applied(archive_dir: str | Path, item: Mapping[str, object]) -> dict[str, object]:
    """Ensure a removed manual link remains in the tracker as not applied, even without a package."""
    archive = Path(archive_dir)
    path = archive / TRACKER_NAME
    workbook = open_archive(path)
    sheet = workbook[SHEET]
    columns = _ensure_headers(sheet, HEADERS)
    wanted_id = str(item.get("application_id") or "").casefold()
    wanted_url = canonicalize_url(str(item.get("url") or ""))
    row = None
    for number in range(2, sheet.max_row + 1):
        existing_id = str(sheet.cell(number, columns["ID"]).value or "").casefold()
        existing_url = canonicalize_url(str(sheet.cell(number, columns["Link"]).value or ""))
        if (wanted_id and existing_id == wanted_id) or (wanted_url and existing_url == wanted_url):
            row = number
            break
    if row is None:
        row = max(2, sheet.max_row + 1)
    current = str(sheet.cell(row, columns["Entscheidung"]).value or "")
    if current.startswith("Beworben"):
        _save(workbook, path)
        return {"path": path, "decision": "Beworben", "row": row}

    def put(name: str, value: object, *, only_empty: bool = False) -> None:
        cell = sheet.cell(row, columns[name])
        if only_empty and cell.value not in (None, ""):
            return
        cell.value = value

    put("Datum", str(item.get("date") or datetime.now().date().isoformat()), only_empty=True)
    put("Unternehmen", str(item.get("employer") or ""), only_empty=True)
    put("Position", str(item.get("title") or ""), only_empty=True)
    put("Ort", str(item.get("location") or ""), only_empty=True)
    put("Typ", tracker_type(item.get("employment_format")), only_empty=True)
    score = item.get("score")
    band = str(item.get("band") or "")
    if score not in (None, ""):
        put("Score", f"{float(score):g} Punkte ({band})", only_empty=True)
    put("Lebenslauf", str(item.get("primary_cv_family") or "")[:3], only_empty=True)
    put("Entscheidung", "Nicht beworben")
    put("Ergebnis", "Offen", only_empty=True)
    put("Quelle", "manual", only_empty=True)
    put("Notizen", "Manuell aus der Liste entfernt", only_empty=True)
    put("ID", str(item.get("application_id") or ""), only_empty=True)
    link = str(item.get("url") or "")
    if link:
        cell = sheet.cell(row, columns["Link"], value=link)
        cell.hyperlink = link
    _save(workbook, path)
    return {"path": path, "decision": "Nicht beworben", "row": row}
