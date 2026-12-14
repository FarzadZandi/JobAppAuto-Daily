"""The letter's head and foot from the ad (Letters, 2026-12-11): recipient block with the contact person and the
street when the ad names them, a greeting by name, and an "Anlagen" line when attachments go with the letter.

Rules only, no model: a contact person counts only with "Frau" or "Herr" and a capitalised name after a contact word
of the ad ("Ihre Ansprechpartnerin", "Kontakt", "Fragen beantwortet"); a street only as "<name>straße 12" (or weg,
allee, platz, ring, gasse, damm, ufer) followed by a five-digit postcode and a town. Nothing found: the letter stays
as before ("Sehr geehrte Damen und Herren,", company and location).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Sequence

_CONTACT_WORDS = (r"Ansprechpartner(?:in)?|Ansprechperson|Kontaktperson|Kontakt|Fragen\s+(?:beantwortet|richten)|"
                  r"wenden\s+Sie\s+sich|steht\s+Ihnen|Recruiter(?:in)?|Personalreferent(?:in)?|Rückfragen")
_NAME = r"[A-ZÄÖÜ][a-zäöüß]+(?:-[A-ZÄÖÜ][a-zäöüß]+)?"
CONTACT = re.compile(
    rf"(?:{_CONTACT_WORDS})[^\n.!?]{{0,60}}?\b(Frau|Herrn?)\s+((?:(?:Dr\.|Prof\.)\s+)*)((?:{_NAME}\s+)?{_NAME})\b")
_STREET_ENDINGS = r"(?i:stra(?:ß|ss)e|str\.|weg|allee|platz|ring|gasse|damm|ufer|chaussee|markt)"
STREET = re.compile(
    rf"\b((?:[A-ZÄÖÜ][\wäöüß.-]*[ -])?[A-ZÄÖÜ]?[\wäöüß.-]*{_STREET_ENDINGS}\s+\d+[a-zA-Z]?(?:/\d+)?(?:\s*[-–]\s*\d+[a-zA-Z]?)?)"
    r"\s*[,•|·]?\s*(?:D-)?(\d{5})\s+((?:(?:Bad|Schwäbisch|Sankt|St\.|Bergisch|Hann\.|Frankfurt am|Halle \(Saale\))\s)?[A-ZÄÖÜ][\wäöüß.-]+(?:\s(?:am|an der|im|bei|ob der)\s[A-ZÄÖÜ][\wäöüß.-]+)?)")
_NOT_A_NAME = {"Frau", "Herr", "Herrn", "Team", "Personal", "Recruiting", "Bewerbung", "Bewerbungen", "Unternehmen"}


@dataclass
class Contact:
    salutation: str     # "Frau" or "Herr"
    title: str          # "Dr. " or ""
    name: str           # "Anna Beispiel" or "Beispiel"

    @property
    def last_name(self) -> str:
        return self.name.split()[-1]

    def greeting(self) -> str:
        """"Sehr geehrte Frau Dr. Beispiel," or "Sehr geehrter Herr Beispiel,"."""
        word = "Sehr geehrte" if self.salutation == "Frau" else "Sehr geehrter"
        return f"{word} {self.salutation} {self.title}{self.last_name},"

    def line(self) -> str:
        """The recipient line: "Frau Dr. Anna Beispiel" (German letters address "Herrn" in the block)."""
        return f"{'Herrn' if self.salutation == 'Herr' else 'Frau'} {self.title}{self.name}"


def contact(ad: str) -> Contact | None:
    text = " ".join(str(ad or "").split())
    for match in CONTACT.finditer(text):
        name = match.group(3).strip()
        if any(part in _NOT_A_NAME for part in name.split()):
            continue
        salutation = "Frau" if match.group(1) == "Frau" else "Herr"
        title = " ".join(match.group(2).split())
        return Contact(salutation, f"{title} " if title else "", name)
    return None


def address(ad: str) -> tuple[str, str] | None:
    """("Beispielstraße 12", "30159 Hannover") of the ad's postal address, or None."""
    text = " ".join(str(ad or "").split())
    match = STREET.search(text)
    if not match:
        return None
    street = " ".join(match.group(1).split())
    words = street.split(" ")
    # A word before a one-word street ("Personalmanagement Musterstraße 6") is the line before it, not the street; it
    # belongs only to a two-word street ("Heilbronner Straße 4", "Am Markt 1"; HQ's run of 14 Dec).
    if len(words) >= 3 and not re.fullmatch(r"(?i)(?:stra(?:ß|ss)e|str\.|weg|platz|allee|ring|gasse|markt|damm|ufer|"
                                            r"steig|pfad|chaussee|berg|hof|park|tor|graben|kai)", words[1]):
        street = " ".join(words[1:])
    return street, f"{match.group(2)} {match.group(3)}"


def attachments_line(attachments: Sequence[str]) -> str:
    """"Anlagen: Lebenslauf, Zeugnisse" when documents go with the letter beside the CV; "" without any."""
    names = [str(name) for name in attachments if str(name or "").strip()]
    if not names:
        return ""
    return "Anlagen: Lebenslauf, Zeugnisse und Nachweise"
