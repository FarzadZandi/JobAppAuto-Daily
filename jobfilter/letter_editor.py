from __future__ import annotations

import copy
import json
import os
import tempfile
import zipfile
from pathlib import Path
from typing import Callable, Mapping, Sequence

from lxml import etree
from .safeio import discard as _discard, move as _move


NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}


def _text(paragraph: etree._Element) -> str:
    return "".join(paragraph.xpath(".//w:t/text()", namespaces=NS)).strip()


def _document(path: Path) -> tuple[list[tuple[zipfile.ZipInfo, bytes]], etree._Element, list[etree._Element]]:
    with zipfile.ZipFile(path) as archive:
        entries = [(info, archive.read(info.filename)) for info in archive.infolist()]
    xml = next(data for info, data in entries if info.filename == "word/document.xml")
    root = etree.fromstring(xml)
    return entries, root, root.xpath("//w:body/w:p", namespaces=NS)


def _slots(paragraphs: Sequence[etree._Element]) -> tuple[int, int | None, int]:
    """Indexes of the intro, the fit paragraph and the closing.

    The fit paragraph is None when the letter has none: a standard letter leaves it out instead of keeping an empty
    paragraph, which the employer would see as a blank gap. Letters rendered before that keep their empty slot."""
    greeting = next((i for i, p in enumerate(paragraphs) if _text(p).startswith("Sehr geehrt")), -1)
    closing = next((i for i, p in enumerate(paragraphs) if _text(p).startswith(("Aktuell bin ich", "Derzeit befinde", "Meinen M.Sc", "Meinen Abschluss", "Derzeit stehe ich", "Alle Prüfungen habe ich", "Ich stehe Ihnen ab", "Ich kann ab", "Ich kann mit", "Einen möglichen Starttermin"))), -1)
    if greeting < 0 or closing < 0:
        raise ValueError("The cover letter does not contain its expected greeting and closing.")
    content = [i for i in range(greeting + 1, closing) if _text(paragraphs[i])]
    if len(content) == 3:
        return content[0], (content[-1] + 1 if content[-1] + 1 < closing else None), closing
    if len(content) < 4:
        raise ValueError("The cover letter does not contain the editable hook paragraphs.")
    return content[0], content[-1], closing


def _paragraph_like(model: etree._Element, text: str) -> etree._Element:
    """A new paragraph with the paragraph and first-run formatting of model, without its bookmarks or other ids."""
    from .applications import _set_paragraph_text
    word = NS["w"]
    paragraph = etree.Element(f"{{{word}}}p", nsmap=model.nsmap)
    properties = model.find("w:pPr", namespaces=NS)
    if properties is not None:
        properties = copy.deepcopy(properties)
        for section in properties.findall("w:sectPr", namespaces=NS):   # a section break stays where it was
            properties.remove(section)
        paragraph.append(properties)
    run =etree.SubElement(paragraph, f"{{{word}}}r")
    run_properties = model.find(".//w:r/w:rPr", namespaces=NS)
    if run_properties is not None:
        run.append(copy.deepcopy(run_properties))
    _set_paragraph_text(paragraph, text)
    return paragraph


def read_letter(path: str | Path) -> dict[str, object]:
    target = Path(path)
    _, _, paragraphs = _document(target)
    intro_index, company_index, _ = _slots(paragraphs)
    values = [_text(paragraph) for paragraph in paragraphs if _text(paragraph)]
    fixed = [_text(paragraph) for index, paragraph in enumerate(paragraphs) if _text(paragraph) and index not in {intro_index, company_index}]
    return {
        "paragraphs": values,
        "intro": _text(paragraphs[intro_index]),
        "company_paragraph": _text(paragraphs[company_index]) if company_index is not None else "",
        "fixed_paragraphs": fixed,
        "mtime": target.stat().st_mtime,
    }


def edit_letter(path: str | Path, intro: str, company_paragraph: str) -> dict[str, object]:
    """Replace the two hook paragraphs in place; all other paragraph text remains untouched."""
    target = Path(path)
    entries, root, paragraphs = _document(target)
    intro_index, company_index, closing_index = _slots(paragraphs)
    fixed = [paragraph for index, paragraph in enumerate(paragraphs) if index not in {intro_index, company_index}]
    before = [_text(paragraph) for paragraph in fixed]
    from .applications import _set_paragraph_text
    _set_paragraph_text(paragraphs[intro_index], " ".join(intro.split()))
    company_text = " ".join(company_paragraph.split())
    if company_index is not None and company_text:
        _set_paragraph_text(paragraphs[company_index], company_text)
    elif company_index is not None:
        # An emptied fit paragraph leaves the letter: an empty one is a blank gap in the employer's letter.
        paragraphs[company_index].getparent().remove(paragraphs[company_index])
    elif company_text:
        # A letter without a fit paragraph (standard letter): the new one goes before the closing, formatted like the
        # paragraph before it.
        paragraphs[closing_index].addprevious(_paragraph_like(paragraphs[closing_index - 1], company_text))
    after = [_text(paragraph) for paragraph in fixed]
    if before != after:
        raise ValueError("A fixed master paragraph changed; the letter was not saved.")
    patched = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
    handle, temporary_name = tempfile.mkstemp(prefix=f".{target.stem}.", suffix=".docx", dir=target.parent)
    os.close(handle)
    temporary = Path(temporary_name)
    try:
        with zipfile.ZipFile(temporary, "w") as destination:
            for info, data in entries:
                destination.writestr(info, patched if info.filename == "word/document.xml" else data)
        temporary.replace(target)
    finally:
        _discard(temporary)
    return read_letter(target)


def package_folder(output_dir: str | Path, application_id: str) -> tuple[Path, dict[str, object]]:
    for manifest_path in Path(output_dir).glob("*/application.json"):
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        if str(manifest.get("application_id")) == application_id:
            return manifest_path.parent, manifest
    raise FileNotFoundError(f"Application ID not found: {application_id}")


def letter_warnings(folder: Path, manifest: Mapping[str, object], intro: str, company: str, bank_path: Path) -> list[str]:
    from .applications import usable_paragraph_bank as load_paragraph_bank
    from .autofill import cv_text
    from .hooks import _facts, check_hook, letter_facts
    facts = _facts(folder, manifest, load_paragraph_bank(bank_path))
    cv_path = folder / str(manifest.get("selected_cv") or "")
    letter_path = folder / str(manifest.get("cover_letter") or "")
    master = " ".join(read_letter(letter_path)["fixed_paragraphs"]) if letter_path.is_file() else ""
    cv = cv_text(cv_path) if cv_path.is_file() else ""
    vocabulary = " ".join((
        facts["title"], facts["employer"], facts["ad"], facts["proof"], facts["applicant"], cv, master,
    ))
    return check_hook({"intro": intro, "company_paragraph": company}, vocabulary,
                      facts=letter_facts(facts, text=vocabulary, extra=(cv, master)))


def _export(config, application_id: str, *, converter: Callable[[Sequence[tuple[Path, Path]]], str] | None = None) -> dict[str, object]:
    from .autofill import export_autofill
    return export_autofill(
        config.application_output_dir, config.applicant_profile_path, config.autofill_extension_dir,
        converter=converter,
        attachment_order=config.application_attachment_allowlist,
        attachment_names=config.application_attachment_allowlist,
        residence_attachment_names=getattr(config, "application_residence_attachment_names", ()),
        attachments_dir=config.job_documents_dir / "Attachements",
        workbook_path=getattr(config, "application_workbook", None),
        database_path=getattr(config, "database_path", None),
        answer_bank_path=getattr(config, "answer_bank_path", None),
        cv_data_path=config.cv_data_path if getattr(config, "extended_form_filling", False) else None,
        form_agent=bool(getattr(config, "form_agent", False)),
        gate_config=config,
        extension_mode=str(getattr(config, "extension_mode", "full") or "full"),
        attachment_index=config.attachment_index_path if getattr(config, "attachment_index", False) else None,
        ats_match=bool(getattr(config, "ats_match", False)),
    )


def save_package(config, application_id: str, intro: str, company: str, *, converter=None) -> dict[str, object]:
    folder, manifest = package_folder(config.application_output_dir, application_id)
    path = folder / str(manifest.get("cover_letter") or "")
    warnings = letter_warnings(folder, manifest, intro, company, config.job_documents_dir / "anschreiben_bausteine.yaml")
    letter = edit_letter(path, intro, company)
    hook_path = folder / "hook.json"
    hook = json.loads(hook_path.read_text(encoding="utf-8")) if hook_path.exists() else {}
    hook.update({"intro": " ".join(intro.split()), "company_paragraph": " ".join(company.split()), "source": "user"})
    hook_path.write_text(json.dumps(hook, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    # A marked sentence the person edited away is no longer open (letter_check review, 2026-12-12).
    from . import lettercheck
    text = " ".join(f"{hook['intro']} {hook['company_paragraph']}".split())
    for mark in lettercheck.open_marks(folder):
        if str(mark.get("part")) in {"intro", "company_paragraph"} and str(mark.get("sentence")) not in text:
            lettercheck.set_status(folder, str(mark["id"]), "edited")
    report = _export(config, application_id, converter=converter)
    tracker = None
    if getattr(config, "application_archive_dir", None):
        from .archive import sync_archive
        tracker = sync_archive(config.application_output_dir, config.application_archive_dir,
                               texts=bool(getattr(config, "tracker_texts", False)),
                               ats=bool(getattr(config, "ats_match", False)),
                               chance=getattr(config, "queue_order", "lists") == "chance")
    return {
        **letter, "warnings": warnings, "export": report, "tracker": tracker,
        "reopen": manifest.get("submission_status") == "opened",
    }
