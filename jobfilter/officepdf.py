"""DOCX to PDF with Microsoft Word (Windows or Mac) or LibreOffice. Standard library only, so the computer check can
run a real test export before the app's own packages are installed.

Order (engine "auto"): Word on Windows (PowerShell and COM), Word for Mac (AppleScript), then LibreOffice headless.

Word for Mac is sandboxed: a document outside its own container folder needs a one-time "Grant File Access" click
per folder. The export therefore copies each DOCX into Word's container (~/Library/Containers/com.microsoft.Word/
Data/tmp), saves the PDF there and moves it out, so no access dialog appears. The first export asks once whether
Terminal may control Microsoft Word (macOS Automation); that answer is the person's.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
import zipfile
from pathlib import Path
from typing import Callable, Sequence

from .osutil import app_data_dir, is_mac, is_windows, soffice_path, word_path

Pairs = Sequence[tuple[Path, Path]]
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
WORD_CONTAINER = Path.home() / "Library/Containers/com.microsoft.Word/Data"


class PdfExportError(RuntimeError):
    pass


# Paths travel as arguments (argv), never inside the script text, so no file name can break the quoting.
MAC_SCRIPT = r'''
on run argv
	set failures to {}
	set wasRunning to (application "Microsoft Word" is running)
	repeat with i from 1 to (count of argv) by 2
		set src to item i of argv
		set dst to item (i + 1) of argv
		-- Paths become file references before Word is addressed: inside its tell block "POSIX file" would go to Word.
		set srcFile to (POSIX file src)
		set dstHFS to ((POSIX file dst) as text)
		try
			tell application "Microsoft Word"
				with timeout of 300 seconds
					open srcFile
					set theDoc to active document
					try
						save as theDoc file name dst file format format PDF
					on error
						save as theDoc file name dstHFS file format format PDF
					end try
					close theDoc saving no
				end timeout
			end tell
		on error errorText number errorNumber
			set end of failures to (src & " (" & (errorNumber as text) & "): " & errorText)
		end try
	end repeat
	if not wasRunning then
		try
			tell application "Microsoft Word" to quit saving no
		end try
	end if
	if (count of failures) > 0 then
		set AppleScript's text item delimiters to linefeed
		error (failures as text) number 1
	end if
	return "ok"
end run
'''


def mac_word_hint(message: str) -> str:
    """The one thing to do for the usual Word for Mac failures, from osascript's error text."""
    if "-1743" in message or "Not authorized" in message or "nicht berechtigt" in message.casefold():
        return ("macOS did not allow Terminal to control Microsoft Word. Open System Settings > Privacy & Security > "
                "Automation > Terminal and switch on Microsoft Word, then try again.")
    if "-1712" in message or "timed out" in message:
        return ("Word did not answer in time. Open Microsoft Word once by hand, close every first-start dialog "
                "(sign-in, What's new), quit Word and try again.")
    if "-600" in message or "-10810" in message or "-1728" in message:
        return "Microsoft Word could not be started by the script. Open Word once by hand, quit it and try again."
    return message[-500:]


def convert_with_word_mac(pairs: Pairs, *, runner: Callable[..., object] = subprocess.run,
                          container: Path | None = None) -> None:
    """Export with Word for Mac through AppleScript; every PDF is checked to exist."""
    container = container if container is not None else WORD_CONTAINER
    inside = container.is_dir()
    work = container / "tmp" / f"jobfilter-pdf-{uuid.uuid4().hex[:10]}" if inside else None
    jobs: list[tuple[Path, Path, Path]] = []  # (Word's source, Word's PDF, final PDF)
    try:
        if work is not None:
            work.mkdir(parents=True, exist_ok=True)
            for number, (source, target) in enumerate(pairs, 1):
                copy = work / f"doc{number}.docx"
                shutil.copyfile(source, copy)
                jobs.append((copy, work / f"doc{number}.pdf", Path(target)))
        else:
            # Word never started on this Mac (no container yet): Word may ask once per folder for access.
            jobs = [(Path(source).resolve(), Path(target).resolve(), Path(target)) for source, target in pairs]
        argv: list[str] = []
        for source, produced, _ in jobs:
            argv += [str(source), str(produced)]
        try:
            done = runner(["osascript", "-", *argv], input=MAC_SCRIPT, capture_output=True, text=True,
                          timeout=120 + 60 * len(jobs))
        except subprocess.TimeoutExpired as error:
            raise PdfExportError(mac_word_hint("timed out")) from error
        except OSError as error:
            raise PdfExportError(f"osascript could not run: {error}") from error
        if getattr(done, "returncode", 1):
            raise PdfExportError(mac_word_hint(str(getattr(done, "stderr", "") or getattr(done, "stdout", ""))))
        for _, produced, target in jobs:
            if not produced.is_file():
                raise PdfExportError(f"Word wrote no PDF for {target.name}")
            if produced != target:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(produced), str(target))
    finally:
        if work is not None:
            shutil.rmtree(work, ignore_errors=True)


def _ps_quote(value: Path) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def convert_with_word_windows(pairs: Pairs) -> None:
    """Export with Word. Word sometimes drops the connection after an export (seen on OneDrive
    folders), so every document gets a second try with a fresh Word, and a failed Close is ignored:
    the PDF is already written by then."""
    lines = [
        "$ErrorActionPreference = 'Stop'",
        "function New-Word { $w = New-Object -ComObject Word.Application; $w.Visible = $false; $w.DisplayAlerts = 0; return $w }",
        "$pairs = @(",
    ]
    # The leading comma keeps each pair an array of its own, also when there is only one pair.
    lines += [f"  ,@({_ps_quote(source.resolve())}, {_ps_quote(target.resolve())})" for source, target in pairs]
    lines += [
        ")",
        "$word = New-Word",
        "$failed = 0",
        "foreach ($pair in $pairs) {",
        "  $done = $false",
        "  $last = ''",
        "  for ($attempt = 0; $attempt -lt 2 -and -not $done; $attempt++) {",
        "    try {",
        "      $doc = $word.Documents.Open($pair[0], $false, $true)",
        "      $doc.ExportAsFixedFormat($pair[1], 17)",
        "      $done = $true",
        "      try { $doc.Close($false) } catch { }",
        "    } catch {",
        "      $last = $_.Exception.Message",
        "      try { $word.Quit() } catch { }",
        "      $word = New-Word",
        "    }",
        "  }",
        "  if (-not $done) { [Console]::Error.WriteLine('FAILED ' + $pair[0] + ': ' + $last); $failed++ }",
        "}",
        "try { $word.Quit() } catch { }",
        "exit $failed",
    ]
    with tempfile.NamedTemporaryFile("w", suffix=".ps1", delete=False, encoding="utf-8-sig") as handle:
        handle.write("\n".join(lines))
        script = handle.name
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script],
            check=True, capture_output=True, timeout=120 + 60 * len(pairs), creationflags=NO_WINDOW,
        )
    finally:
        try:
            os.unlink(script)
        except OSError:
            pass


def soffice() -> str | None:
    """LibreOffice on PATH or in its default Windows or Mac install location."""
    found = soffice_path()
    if found:
        return found
    candidate = r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"
    return candidate if Path(candidate).exists() else None


def _libreoffice_profile() -> str:
    """A profile of its own: a LibreOffice the person has open would otherwise swallow the headless export."""
    folder = app_data_dir() / "libreoffice-profile"
    folder.mkdir(parents=True, exist_ok=True)
    return folder.resolve().as_uri()


def convert_with_libreoffice(pairs: Pairs, *, runner: Callable[..., object] = subprocess.run) -> None:
    binary = soffice()
    if binary is None:
        raise PdfExportError("Neither Microsoft Word nor LibreOffice is available for PDF export")
    from .safeio import move
    profile = f"-env:UserInstallation={_libreoffice_profile()}"
    for source, target in pairs:
        with tempfile.TemporaryDirectory() as scratch:
            runner([binary, profile, "--headless", "--convert-to", "pdf", "--outdir", scratch, str(source)],
                   check=True, capture_output=True, timeout=180)
            produced = Path(scratch) / (Path(source).stem + ".pdf")
            if not produced.exists():
                raise PdfExportError(f"LibreOffice produced no PDF for {source}")
            move(produced, str(target))


def auto_engine() -> str:
    """The engine "auto" tries first on this computer: word, word-mac, libreoffice or none."""
    if is_windows() and word_path():
        return "word"
    if is_mac() and word_path():
        return "word-mac"
    return "libreoffice" if soffice() else "none"


def convert_to_pdf(pairs: Pairs, *, engine: str = "auto") -> str:
    """Convert (docx, pdf) pairs. Word keeps the page breaks the CVs were checked with. Returns "word" or
    "libreoffice"; Word for Mac also reports "word"."""
    if not pairs:
        return "none"
    if engine not in {"auto", "word", "libreoffice"}:
        raise PdfExportError(f"Unknown PDF engine: {engine}")
    word_error = ""
    if engine in {"auto", "word"} and os.name == "nt":
        try:
            convert_with_word_windows(pairs)
            missing = [target for _, target in pairs if not target.exists()]
            if not missing:
                return "word"
            word_error = f"Word wrote no file for {missing[0].name}"
        except subprocess.CalledProcessError as error:
            output = (error.stderr or b"") + b"\n" + (error.stdout or b"")
            word_error = " ".join(output.decode("utf-8", errors="replace").split())[-700:] or str(error)
        except (OSError, subprocess.SubprocessError) as error:
            word_error = str(error)
        if engine == "word":
            raise PdfExportError(f"Word PDF export failed: {word_error}")
    elif engine in {"auto", "word"} and sys.platform == "darwin" and word_path():
        try:
            convert_with_word_mac(pairs)
            return "word"
        except (PdfExportError, OSError) as error:
            word_error = str(error)
        if engine == "word":
            raise PdfExportError(f"Word for Mac PDF export failed: {word_error}")
    elif engine == "word":
        raise PdfExportError("Word PDF export needs Microsoft Word on Windows or Mac")
    try:
        convert_with_libreoffice(pairs)
    except PdfExportError as error:
        if word_error:
            raise PdfExportError(f"Word PDF export failed ({word_error}) and LibreOffice is not installed.") from error
        raise
    return "libreoffice"


# A one-line DOCX written with the standard library only (no python-docx needed): Calibri 11 pt, like the CVs.
_CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>'
)
_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    'Target="word/document.xml"/></Relationships>'
)


def one_line_docx(path: Path, text: str = "Testseite für den PDF-Export: Ä Ö Ü ß") -> Path:
    from xml.sax.saxutils import escape
    body = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r>'
        '<w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Calibri"/><w:sz w:val="22"/></w:rPr>'
        f'<w:t xml:space="preserve">{escape(text)}</w:t></w:r></w:p>'
        '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/></w:sectPr></w:body></w:document>'
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", _CONTENT_TYPES)
        archive.writestr("_rels/.rels", _RELS)
        archive.writestr("word/document.xml", body)
    return path


def trial_export(folder: Path | None = None) -> tuple[bool, str, str]:
    """A real export of a one-line document. Returns (ok, engine, detail); the files are removed afterwards."""
    scratch = Path(tempfile.mkdtemp(prefix="jobfilter-pdftest-", dir=folder))
    try:
        source = one_line_docx(scratch / "Testseite.docx")
        target = scratch / "Testseite.pdf"
        started = time.monotonic()
        try:
            engine = convert_to_pdf([(source, target)])
        except (PdfExportError, OSError, subprocess.SubprocessError) as error:
            return False, "none", str(error)[-600:]
        data = target.read_bytes() if target.is_file() else b""
        if not data.startswith(b"%PDF"):
            return False, engine, "the export ran but wrote no PDF"
        return True, engine, f"{len(data) // 1024 + 1} KB in {time.monotonic() - started:.0f} s"
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
