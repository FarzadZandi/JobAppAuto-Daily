"""Attachment types: what the person's attachments are, by fixed file name (Farzad, 2026-12-13).

In setup the person is told the types, puts each file into ``Job App Docs/Anlagen/`` under its fixed name, and
confirms the list once. The list is kept in ``anlagen.yaml`` under ``types`` (the same index as before; with a
``types`` list the index is "typed" and the page-by-page entries of ``documents`` are no longer what is sent).
The letter's "Anlagen:" line, the e-mail draft, the form data, the form session and the extension all read it.

  Unterlagen_gesamt.pdf         all ordinary documents in one PDF, education first: the default upload
  Zeugnisse.pdf                 degree certificates and transcripts      (optional, for a separate field)
  Arbeitszeugnisse.pdf          references from employers                (optional, for a separate field)
  Zertifikate.pdf               language and training certificates       (optional, for a separate field)
  Aufenthaltstitel_Ausweis.pdf  residence permit or visa and ID: restricted. Only into a field that explicitly asks
                                for it; never into a general field, never into a combined file, never in an e-mail
                                draft unless the ad asks for it
  Weitere/                      any other file; each gets a type and a label in setup

A file that still contains "PLATZHALTER" counts as missing: it is never sent. Nothing here uses the network or a model.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Iterable, Mapping, Sequence

FOLDER = "Anlagen"
OTHER_FOLDER = "Weitere"
PLACEHOLDER = re.compile(r"platzhalter", re.IGNORECASE)


@dataclass(frozen=True)
class Type:
    key: str
    file: str
    label: str          # what an employer sees (the letter's Anlagen line, the e-mail draft)
    category: str       # the extension's upload category: combined, certificates, references, other, id
    restricted: bool
    optional: bool
    what: str           # one line for setup: what belongs in it


TYPES: tuple[Type, ...] = (
    Type("gesamt", "Unterlagen_gesamt.pdf", "Zeugnisse und Nachweise", "combined", False, False,
         "all ordinary documents in one PDF: degree certificates first, then Arbeitszeugnisse, then certificates"),
    Type("zeugnisse", "Zeugnisse.pdf", "Zeugnisse", "certificates", False, True,
         "degree certificates and transcripts (school, Bachelor, Master), for forms with a separate field"),
    Type("arbeitszeugnisse", "Arbeitszeugnisse.pdf", "Arbeitszeugnisse", "references", False, True,
         "references from employers and internships, for forms with a separate field"),
    Type("zertifikate", "Zertifikate.pdf", "Zertifikate", "certificates", False, True,
         "language and training certificates, for forms with a separate field"),
    Type("ausweis", "Aufenthaltstitel_Ausweis.pdf", "Aufenthaltstitel und Ausweis", "id", True, True,
         "residence permit or visa and ID in one file; it goes only into a field that asks for it"),
)
BY_KEY = {item.key: item for item in TYPES}
# The type of a file in Weitere/: one of the separate kinds, or "weitere" (anything else).
OTHER_KINDS = ("zeugnisse", "arbeitszeugnisse", "zertifikate", "weitere")
OTHER_LABEL = "Weitere Unterlagen"
# The order of the documents in the combined files: education first.
ORDER = ("zeugnisse", "arbeitszeugnisse", "zertifikate", "weitere")

# An ad that asks for the residence permit or the ID (then the e-mail draft may carry it).
ID_IN_AD = re.compile(r"aufenthaltstitel|aufenthaltserlaubnis|arbeitserlaubnis|niederlassungserlaubnis|blaue karte|"
                      r"blue card|residence permit|work permit|personalausweis|ausweiskopie|kopie (?:ihres|deines) "
                      r"(?:ausweises|passes)|reisepass|passport", re.IGNORECASE)


def typed(index: Mapping[str, object] | None) -> bool:
    """True when the index holds the attachment types (the person's named files), not page entries: at least one
    file is in Job App Docs/Anlagen (a placeholder counts). A list of missing files only (``types`` run on an older
    setup) leaves the older page index in charge."""
    return bool(index) and isinstance(index.get("types"), list) and any(
        isinstance(entry, dict) and entry.get("state", "missing") != "missing" for entry in index.get("types") or [])


def folder(docs_dir: str | Path) -> Path:
    return Path(docs_dir) / FOLDER


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_file(path: Path) -> dict[str, object]:
    """Pages, size, fingerprint and state (found, placeholder, unreadable) of one file."""
    info: dict[str, object] = {"bytes": path.stat().st_size, "sha256": _sha256(path), "pages": 0, "state": "found"}
    try:
        from pypdf import PdfReader
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            reader.decrypt("")
        info["pages"] = len(reader.pages)
        text = " ".join((page.extract_text() or "") for page in reader.pages[:20])
        if PLACEHOLDER.search(text) or PLACEHOLDER.search(path.stem):
            info["state"] = "placeholder"
    except Exception as error:  # noqa: BLE001 - a file that cannot be read is reported, never sent
        info["state"] = "unreadable"
        info["why"] = str(error)[:120]
    return info


def scan(docs_dir: str | Path, previous: Mapping[str, object] | None = None) -> list[dict[str, object]]:
    """Every type with what the folder holds now: found (pages, size), missing, placeholder or unreadable; then every
    file of Weitere/ with the type and label the person gave it (kept from ``previous``)."""
    root = folder(docs_dir)
    old = {str(item.get("file")): item for item in (previous or {}).get("types") or [] if isinstance(item, dict)}
    entries: list[dict[str, object]] = []
    for item in TYPES:
        path = root / item.file
        entry: dict[str, object] = {"type": item.key, "file": item.file, "label": item.label,
                                    "restricted": item.restricted, "optional": item.optional}
        entry.update(read_file(path) if path.is_file() else {"state": "missing", "pages": 0, "bytes": 0, "sha256": ""})
        before = old.get(item.file) or {}
        if before.get("confirmed") and before.get("sha256") == entry["sha256"] and before.get("state") == entry["state"]:
            entry["confirmed"] = before["confirmed"]
        entries.append(entry)
    other = root / OTHER_FOLDER
    if other.is_dir():
        for path in sorted(other.iterdir(), key=lambda item: item.name.casefold()):
            if not path.is_file() or path.name.casefold() in {"thumbs.db", "desktop.ini", ".ds_store"}:
                continue
            name = f"{OTHER_FOLDER}/{unicodedata.normalize('NFC', path.name)}"
            before = old.get(name) or {}
            kind = str(before.get("as") or "weitere")
            entry = {"type": "weitere", "file": name, "as": kind if kind in OTHER_KINDS else "weitere",
                     "label": str(before.get("label") or path.stem.replace("_", " ")), "restricted": False,
                     "optional": True}
            if path.suffix.casefold() != ".pdf":
                entry.update({"state": "unreadable", "why": "not a PDF; save it as PDF", "pages": 0,
                              "bytes": path.stat().st_size, "sha256": _sha256(path)})
            else:
                entry.update(read_file(path))
            if before.get("confirmed") and before.get("sha256") == entry["sha256"] and before.get("state") == entry["state"]:
                entry["confirmed"] = before["confirmed"]
            entries.append(entry)
    return entries


def confirm(entries: Iterable[dict[str, object]], today: str | None = None) -> list[dict[str, object]]:
    """The person confirmed the list once: every entry gets the date (missing ones too, so the list is settled)."""
    when = today or date.today().isoformat()
    return [dict(entry, confirmed=when) for entry in entries]


def usable(entry: Mapping[str, object]) -> bool:
    """A file that may be sent: found (not a placeholder, readable) and confirmed by the person."""
    return entry.get("state") == "found" and bool(entry.get("confirmed"))


def problems(index: Mapping[str, object], docs_dir: str | Path) -> list[str]:
    """What stands between the typed list and its use: a file that changed or appeared since the person confirmed the
    list, a list never confirmed. Missing optional types are no problem; a missing Unterlagen_gesamt.pdf is reported
    by ``missing`` and the quality record, it does not block the other files."""
    found: list[str] = []
    stored = {str(item.get("file")): item for item in index.get("types") or [] if isinstance(item, dict)}
    for entry in scan(docs_dir, index):
        before = stored.get(str(entry["file"]))
        if before is None:
            if entry["state"] != "missing":
                found.append(f"{entry['file']}: new in the folder; confirm your attachments again")
            continue
        if not before.get("confirmed"):
            found.append(f"{entry['file']}: not confirmed yet; confirm your attachments")
        elif before.get("sha256") != entry.get("sha256") or before.get("state") != entry.get("state"):
            found.append(f"{entry['file']}: changed since you confirmed the list; confirm your attachments again")
    for name in stored:
        if name.startswith(f"{OTHER_FOLDER}/") and not (folder(docs_dir) / name).is_file():
            found.append(f"{name}: no longer in the folder; confirm your attachments again")
    return found


def missing(index: Mapping[str, object]) -> list[str]:
    """Plain lines of what she still has to supply: required types that are missing or placeholders."""
    lines = []
    for entry in index.get("types") or []:
        if entry.get("type") == "weitere":
            continue
        item = BY_KEY.get(str(entry.get("type")))
        state = str(entry.get("state") or "missing")
        if item and state != "found" and not item.optional:
            lines.append(f"{item.file}: {state}")
    return lines


def entries_by_kind(index: Mapping[str, object]) -> dict[str, list[dict]]:
    """Usable files by kind (zeugnisse, arbeitszeugnisse, zertifikate, weitere, gesamt, ausweis)."""
    kinds: dict[str, list[dict]] = {}
    for entry in index.get("types") or []:
        if not isinstance(entry, dict) or not usable(entry):
            continue
        kind = str(entry.get("as") or entry.get("type")) if entry.get("type") == "weitere" else str(entry.get("type"))
        kinds.setdefault(kind, []).append(entry)
    return kinds


def labels(index: Mapping[str, object], ad_text: str = "") -> list[str]:
    """The letter's "Anlagen:" line after "Lebenslauf": the labels of the documents that go with the letter.
    The restricted file only when the ad asks for it."""
    kinds = entries_by_kind(index)
    names: list[str] = []
    separate = [kind for kind in ("zeugnisse", "arbeitszeugnisse", "zertifikate") if kind in kinds]
    if separate:
        names += [BY_KEY[kind].label for kind in separate]
    elif "gesamt" in kinds:
        names.append(BY_KEY["gesamt"].label)
    names += [str(entry.get("label") or OTHER_LABEL) for entry in kinds.get("weitere", [])]
    if "ausweis" in kinds and ID_IN_AD.search(ad_text or ""):
        names.append(BY_KEY["ausweis"].label)
    return list(dict.fromkeys(names))


def ad_asks_for_id(ad_text: str) -> bool:
    return bool(ID_IN_AD.search(ad_text or ""))


def setup_lines(entries: Sequence[Mapping[str, object]]) -> list[str]:
    """"Your attachments" in setup and Check setup: one line per type: found (pages, size), missing or placeholder."""
    lines = []
    for entry in entries:
        state = str(entry.get("state") or "missing")
        if state == "found":
            size = int(entry.get("bytes") or 0)
            shown = f"{size / 1_048_576:.1f} MB" if size >= 1_048_576 else f"{max(1, round(size / 1024))} KB"
            state = f"found ({entry.get('pages')} page{'s' if entry.get('pages') != 1 else ''}, {shown})"
        elif state == "unreadable":
            state = f"cannot be read ({entry.get('why') or 'save it as PDF'})"
        mark = "optional" if entry.get("optional") else "required"
        extra = ", only for fields that ask for it" if entry.get("restricted") else ""
        label = f" as {entry.get('as')}, label \"{entry.get('label')}\"" if entry.get("type") == "weitere" else ""
        lines.append(f"{entry.get('file')}{label} ({mark}{extra}): {state}")
    return lines


def refresh(index: dict[str, object], docs_dir: str | Path) -> dict[str, object]:
    """Read the folder again into ``index["types"]``: unchanged confirmed files keep their date, changed and new ones
    wait for the person's confirmation."""
    index["types"] = scan(docs_dir, index)
    return index


def set_other(index: dict[str, object], file_name: str, *, kind: str = "", label: str = "") -> dict[str, object]:
    """The type and label the person gave a file of Weitere/; the list must be confirmed again."""
    name = file_name if file_name.startswith(f"{OTHER_FOLDER}/") else f"{OTHER_FOLDER}/{file_name}"
    for entry in index.get("types") or []:
        if entry.get("file") == name:
            before = (entry.get("as"), entry.get("label"))
            if kind:
                if kind not in OTHER_KINDS:
                    raise ValueError(f"type {kind!r}: one of {', '.join(OTHER_KINDS)}")
                entry["as"] = kind
            if label:
                entry["label"] = " ".join(label.split())[:80]
            if (entry.get("as"), entry.get("label")) != before:
                entry.pop("confirmed", None)       # a changed type or label is confirmed again
            return entry
    raise ValueError(f"{name} is not in Job App Docs/{FOLDER}/{OTHER_FOLDER}; put it there and read the folder again")


def explain() -> list[str]:
    """The step "Your attachments": the types, one line each on what belongs in it."""
    lines = [f"Put your attachments into Job App Docs/{FOLDER}/ under these names:"]
    for item in TYPES:
        lines.append(f"  {item.file}: {item.what}" + ("" if item.optional else " (required)"))
    lines.append(f"  {OTHER_FOLDER}/: any other file (a driving licence, a portfolio); you give each a type and a label")
    lines.append("A file that still says PLATZHALTER counts as missing and is never sent.")
    return lines


def attachments_key(index_path: str | Path | None, docs_dir: str | Path) -> str:
    """A fingerprint of the attachment list and of every attachment file (Anlagen and the older Attachements): the
    extension's data is stale when it was exported under another one (Track B, HQ 2026-12-13: her real documents
    added after jobs were prepared must go out with them)."""
    digest = hashlib.sha256()
    if index_path and Path(index_path).is_file():
        digest.update(Path(index_path).read_bytes())
    for name in (FOLDER, "Attachements"):
        root = Path(docs_dir) / name
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*"), key=lambda item: item.as_posix().casefold()):
            if path.is_file():
                stat = path.stat()
                digest.update(f"{path.relative_to(root).as_posix()}|{stat.st_size}|{stat.st_mtime_ns}\n".encode("utf-8"))
    return digest.hexdigest()[:16]
