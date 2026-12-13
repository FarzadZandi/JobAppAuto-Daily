"""E-mail applications as drafts for the user's own mail program.

Some jobs can only be applied for by e-mail; on the Arbeitsagentur the address often appears only
after its CAPTCHA. jobfilter then writes a ready e-mail file with the PDFs attached and opens it.
The header ``X-Unsent: 1`` makes Outlook open the file as a new, unsent message: the user checks it
and presses Send. jobfilter never sends anything itself.
"""
from __future__ import annotations

import re
from email.message import EmailMessage
from email.policy import SMTP
from pathlib import Path
from typing import Mapping, Sequence
from urllib.parse import urlsplit

MAX_BYTES = 10_000_000  # many mail servers refuse bigger messages
EMAIL = re.compile(r"^[\w.+-]+@[\w-]+(?:\.[\w-]+)+$")


def clean_address(value: object) -> str:
    address = str(value or "").strip().removeprefix("mailto:").split("?")[0].strip().strip("<>.,;:")
    return address if EMAIL.match(address) and not address.lower().endswith("arbeitsagentur.de") else ""


_ANY_ADDRESS = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_APPLY_WORDS = re.compile(r"bewerb|unterlagen|lebenslauf|anschreiben|apply|application|cv\b|e-?mail an|per (?:e-?)?mail",
                          re.IGNORECASE)
_NOT_APPLY = re.compile(r"^(?:datenschutz|privacy|dsb|noreply|no-reply|presse|press|newsletter|support|webmaster)",
                        re.IGNORECASE)


def address_in_ad(text: object) -> str:
    """The application address an ad gives ("Bitte senden Sie Ihre Bewerbung an bewerbung@beispiel.de"; Letters,
    2026-12-11): an address with a word about applying within 120 characters before it or 40 after it. Privacy,
    press and no-reply addresses never count; "" when there is none."""
    value = " ".join(str(text or "").split())
    for match in _ANY_ADDRESS.finditer(value):
        address = clean_address(match.group(0))
        if not address or _NOT_APPLY.match(address):
            continue
        around = value[max(0, match.start() - 120):match.start()] + " " + value[match.end():match.end() + 40]
        if _APPLY_WORDS.search(around):
            return address
    return ""


def route(manifest: Mapping[str, object], ad_text: object = "") -> tuple[str, str]:
    """One route per job (Letters, 2026-12-11, Farzad's proposal), never both, and nothing is ever sent:
    - an address the extension read on the employer's page or behind the CAPTCHA (apply_email; kept only when the page
      shows no form to go on to): the e-mail draft;
    - the employer's form found behind the ad (external_url): the form;
    - a job page of the Arbeitsagentur (its contact shows only behind a CAPTCHA) whose ad text gives an application
      address: the e-mail draft, without the CAPTCHA;
    - otherwise the page itself: the form (the extension reads it and reports an address when there is no form)."""
    stored = clean_address(manifest.get("apply_email"))
    if stored:
        return "email", stored
    if str(manifest.get("external_url") or "").strip():
        return "form", ""
    host = urlsplit(str(manifest.get("url") or "")).netloc.lower()
    address = address_in_ad(ad_text) if host.endswith("arbeitsagentur.de") else ""
    return ("email", address) if address else ("form", "")


def _reference(manifest: Mapping[str, object]) -> str:
    url = str(manifest.get("url") or "")
    if not urlsplit(url).netloc.endswith("arbeitsagentur.de"):
        return ""
    return url.rstrip("/").rsplit("/", 1)[-1]


def draft_text(manifest: Mapping[str, object], profile: Mapping[str, str], with_certificates: bool) -> tuple[str, str]:
    """Subject and body in formal German, from the package and the applicant profile only."""
    title = " ".join(str(manifest.get("title") or "").split()) or "die ausgeschriebene Position"
    reference = _reference(manifest)
    where = f" (Referenznummer {reference} in der Jobbörse der Bundesagentur für Arbeit)" if reference else ""
    documents = "mein Anschreiben, meinen Lebenslauf und meine Zeugnisse" if with_certificates else "mein Anschreiben und meinen Lebenslauf"
    name = " ".join(part for part in (profile.get("first_name", ""), profile.get("last_name", "")) if part)
    signature = "\n".join(line for line in (name, profile.get("phone", ""), profile.get("email", "")) if line)
    body = (
        "Sehr geehrte Damen und Herren,\n\n"
        f"anbei sende ich Ihnen meine Bewerbung für die Position {title}{where}. "
        f"Im Anhang finden Sie {documents}.\n\n"
        "Für Rückfragen stehe ich Ihnen gern zur Verfügung.\n\n"
        f"Mit freundlichen Grüßen\n{signature}\n"
    )
    from .germantext import application_subject
    return application_subject(title), body


def build_draft(
    folder: str | Path, manifest: Mapping[str, object], profile: Mapping[str, str], to: str, *,
    attachments_dir: str | Path, order: Sequence[str] = (), attachment_names: Sequence[str] | None = None,
    attachment_files: Sequence[Path] | None = None, fallback_files: Sequence[Path] = (), file_stem: str = "",
) -> tuple[Path, list[str]]:
    """Write the .eml draft next to the package. Returns its path and the certificates left out for size.

    ``attachment_files`` (setting attachment_index): the built files to attach instead of the allowlisted names,
    usually the one combined attachments file; when it does not fit, the ``fallback_files`` (one file per category)
    are tried one by one. ID and residence documents are never among them."""
    package = Path(folder)
    address = clean_address(to)
    if not address:
        raise ValueError(f"Not a usable e-mail address: {to}")
    # The PDFs carry the names the export gives them (setting applicant_file_stem, else the profile's name).
    person = (str(file_stem or "").strip() or f"{profile['first_name']}_{profile['last_name']}").replace(" ", "_")
    documents = [package / f"Anschreiben_{person}.pdf", package / f"Lebenslauf_{person}.pdf"]
    missing = [path.name for path in documents if not path.is_file()]
    if missing:
        raise ValueError(f"PDF missing: {', '.join(missing)}. Click 'Update PDFs and form data' first.")
    names = [str(name) for name in (attachment_names if attachment_names is not None else manifest.get("attachments", []))]
    names.sort(key=lambda name: list(order).index(name) if name in order else len(order))
    total = sum(path.stat().st_size for path in documents)
    certificates, left_out = [], []
    if attachment_files is not None:
        sources = [Path(path) for path in attachment_files if Path(path).is_file()]
        if fallback_files and sum(path.stat().st_size for path in sources) + total > MAX_BYTES:
            sources = [Path(path) for path in fallback_files if Path(path).is_file()]
    else:
        sources = []
        for name in names:
            source = Path(attachments_dir) / name
            if not source.is_file():
                source = package / "Attachements" / name
            if source.is_file():
                sources.append(source)
    for source in sources:
        if total + source.stat().st_size > MAX_BYTES:
            left_out.append(source.name)
            continue
        certificates.append(source)
        total += source.stat().st_size
    subject, body = draft_text(manifest, profile, bool(certificates))
    message = EmailMessage(policy=SMTP)
    message["To"] = address
    message["Subject"] = subject
    message["X-Unsent"] = "1"  # Outlook: open as a new message, ready to send
    message.set_content(body)
    for path in [*documents, *certificates]:
        message.add_attachment(path.read_bytes(), maintype="application", subtype="pdf", filename=path.name)
    target = package / f"Bewerbung_{person}.eml"
    target.write_bytes(message.as_bytes())
    # Forms fix (HQ, 2026-12-12: a real draft had the text but no attachments): the written file is read back and
    # must carry the letter, the CV and every attachment chosen, else no draft is offered.
    expected = attached_names(target)
    if expected != [path.name for path in [*documents, *certificates]]:
        target.unlink(missing_ok=True)
        raise ValueError("The e-mail draft lost its attachments while it was written; no draft was opened.")
    return target, left_out


def attached_names(path: str | Path) -> list[str]:
    """The file names attached to a written draft, in order."""
    from email import policy
    from email.parser import BytesParser
    message = BytesParser(policy=policy.default).parsebytes(Path(path).read_bytes())
    return [str(part.get_filename() or "") for part in message.iter_attachments()]
