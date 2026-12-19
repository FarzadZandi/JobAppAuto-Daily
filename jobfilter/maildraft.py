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
    """One route per job, never both, and nothing is ever sent (HQ, 13 Dec late: the order of use is the employer's
    or partner's form, then the e-mail draft, then the Arbeitsagentur page; jobfilter/applyroute.py)."""
    from .applyroute import classify
    kind, target, _ = classify(manifest, ad_text)
    return ("email", target) if kind == "email" else ("form", "")


LETTER_IN_BODY = re.compile(r"anschreiben\s+(?:bitte\s+)?(?:direkt\s+)?(?:im|in\s+den|als)\s+(?:e-?mail-?)?(?:text|nachricht)|"
                            r"im\s+text\s+(?:der|ihrer)\s+e-?mail|kein(?:e)?\s+anh(?:ä|ae)ng", re.I)


def letter_in_body(ad_text: object) -> bool:
    """The ad asks for the letter as the e-mail's text, not as an attachment."""
    return bool(LETTER_IN_BODY.search(" ".join(str(ad_text or "").split())))


AD_REFERENCE = re.compile(r"(?:Kennziffer|Referenz(?:nummer)?|Ref\.?\s*-?\s*Nr\.?|Job-?ID|Stellen-?ID|Chiffre|"
                          r"Ausschreibungsnummer)\s*[:#]?\s*([A-Z0-9][A-Z0-9_./-]{2,30})", re.I)
GENDER_TAG = re.compile(r"\s*\((?:[mwdfx]\s*/\s*){1,3}[mwdfx]\)|\s*\((?:all genders|gn\*?)\)", re.I)


def _reference(manifest: Mapping[str, object], ad_text: object = "") -> str:
    """The ad's own reference ("Kennziffer 2024-117"), else the Arbeitsagentur's reference number."""
    found = AD_REFERENCE.search(" ".join(str(ad_text or "").split()))
    if found:
        return found.group(1).rstrip(".,;")
    url = str(manifest.get("url") or "")
    if not urlsplit(url).netloc.endswith("arbeitsagentur.de"):
        return ""
    return url.rstrip("/").rsplit("/", 1)[-1]


def draft_text(manifest: Mapping[str, object], profile: Mapping[str, str], with_certificates: bool, *,
               greeting: str = "", ad_text: object = "", attachments: Sequence[str] = ()) -> tuple[str, str]:
    """Subject and body in formal German, from the package and the applicant profile only (HQ 13 Dec night: the
    subject "Bewerbung als <Stelle>" with the reference number, the letter's greeting, an "Anlagen" line)."""
    title = GENDER_TAG.sub("", " ".join(str(manifest.get("title") or "").split())).strip() or "die ausgeschriebene Position"
    reference = _reference(manifest, ad_text)
    on_board = bool(reference) and reference == _reference(manifest)
    where = (f" (Referenznummer {reference}" + (" in der Jobbörse der Bundesagentur für Arbeit)" if on_board else ")")
             if reference else "")
    documents = "mein Anschreiben, meinen Lebenslauf und meine Zeugnisse" if with_certificates else "mein Anschreiben und meinen Lebenslauf"
    name = " ".join(part for part in (profile.get("first_name", ""), profile.get("last_name", "")) if part)
    signature = "\n".join(line for line in (name, profile.get("phone", ""), profile.get("email", "")) if line)
    salutation = " ".join(str(greeting or "").split()) or "Sehr geehrte Damen und Herren,"
    salutation = salutation if salutation.endswith(",") else salutation + ","
    labels = [str(item) for item in attachments if str(item).strip()]
    body = (
        f"{salutation}\n\n"
        f"anbei sende ich Ihnen meine Bewerbung für die Position {title}{where}. "
        f"Im Anhang finden Sie {documents}.\n\n"
        "Für Rückfragen stehe ich Ihnen gern zur Verfügung.\n\n"
        f"Mit freundlichen Grüßen\n{signature}\n"
        + (f"\nAnlagen: {', '.join(labels)}\n" if labels else "")
    )
    from .germantext import application_subject
    subject = application_subject(title) + (f", Referenznummer {reference}" if reference else "")
    return subject, body


def build_draft(
    folder: str | Path, manifest: Mapping[str, object], profile: Mapping[str, str], to: str, *,
    attachments_dir: str | Path, order: Sequence[str] = (), attachment_names: Sequence[str] | None = None,
    attachment_files: Sequence[Path] | None = None, fallback_files: Sequence[Path] = (), file_stem: str = "",
    letter_body: str = "", greeting: str = "", ad_text: str = "",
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
    labels = ["Anschreiben", "Lebenslauf"] + [
        re.sub(r"[_-]+", " ", Path(path).stem).replace("Unterlagen gesamt", "Unterlagen") for path in certificates]
    subject, body = draft_text(manifest, profile, bool(certificates), greeting=greeting, ad_text=ad_text,
                               attachments=[label for label in labels if label])
    if letter_body:
        body = letter_body.rstrip() + "\n"   # the ad asks for the letter as the e-mail's text
    # No folded header lines: a subject folded onto its own line showed as empty in a mail program (HQ 13 Dec night).
    message = EmailMessage(policy=SMTP.clone(max_line_length=998))
    sender = str(profile.get("email") or "").strip()
    if sender:
        # Her address as the sender (2026-12-19: Apple Mail showed "No Sender"; with it, Message > Send Again opens the
        # draft from her account with every attachment).
        name = " ".join(part for part in (str(profile.get("first_name") or ""), str(profile.get("last_name") or "")) if part)
        message["From"] = f"{name} <{sender}>" if name else sender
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
