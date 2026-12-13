"""Small German text helpers shared by the evidence ledger and the evidence checker.

Rules and data only, no model and no dictionary download: umlaut folding (München = Muenchen), tokens that keep
compound parts apart at hyphens ("SQL-Abfragen" -> SQL, Abfragen), a light stemmer for declension and plural
("Produktgruppen" = "Produktgruppe"), and numbers in German formats (1.200, 1,5, 35 %, 2,5 Mio., zwölf).
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

_FOLD = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})
_SPACES = str.maketrans({" ": " ", " ": " ", " ": " ", " ": " ", "\t": " "})
_QUOTES = str.maketrans({"„": '"', "“": '"', "”": '"', "‚": "'", "‘": "'", "’": "'", "»": '"', "«": '"'})
# A token: letters, digits, + and # ("C++", "C#"). Hyphens, dots and slashes separate tokens, so the parts of a
# compound ("Power-BI-Dashboards") and of an abbreviation ("M.Sc.") are compared one by one.
TOKEN = re.compile(r"[^\W_][\w+#]*", re.UNICODE)
_SUFFIXES = ("innen", "ern", "em", "en", "er", "es", "e", "n", "s")


def clean(text: object) -> str:
    """NFC, plain spaces and quotes, no doubled whitespace: the form every rule reads."""
    value = unicodedata.normalize("NFC", str(text or "")).translate(_SPACES).translate(_QUOTES)
    return re.sub(r"[ ]{2,}", " ", value)


def fold(text: object) -> str:
    """Case and umlauts folded: "Universität" -> "universitaet"."""
    return clean(text).casefold().translate(_FOLD)


def stem(word: str) -> str:
    """Light stem of a folded word: one common German ending removed, at least four letters kept."""
    for suffix in _SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            return word[: -len(suffix)]
    return word


@dataclass(frozen=True)
class Token:
    text: str      # as written
    folded: str    # case and umlauts folded
    stem: str      # folded and stemmed
    start: int
    end: int


def tokens(text: str) -> list[Token]:
    found = []
    for match in TOKEN.finditer(text):
        folded = match.group(0).casefold().translate(_FOLD)
        found.append(Token(match.group(0), folded, stem(folded), match.start(), match.end()))
    return found


def stems(text: str) -> list[str]:
    return [token.stem for token in tokens(clean(text))]


_LINKERS = ("", "s", "es", "n", "en", "e")


def split_compound(word: str, known: set[str] | frozenset[str], *, minimum: int = 3) -> tuple[str, ...]:
    """Parts of a German compound, as stems, when every part is a known stem; () when it cannot be split.

    ``word`` is folded ("vertriebsdaten"); ``known`` holds folded stems ("vertrieb", "daten"). Linking letters
    between the parts are dropped ("Vertrieb-s-daten", "Lieferant-en-stamm-daten"). The longest known last part
    is tried first, and every part is split again: "vertriebsdatenanalyse" -> ("vertrieb", "daten", "analyse").
    """
    word = word.casefold()
    if len(word) < 2 * minimum:
        return ()
    for cut in range(minimum, len(word) - minimum + 1):
        left, right = word[:cut], word[cut:]
        head = stem(right)
        if head not in known and right not in known:
            continue
        for linker in _LINKERS:
            if linker and not left.endswith(linker):
                continue
            base = left[: len(left) - len(linker)] if linker else left
            if len(base) < minimum:
                continue
            first = split_compound(base, known, minimum=minimum) or ((stem(base),) if stem(base) in known or base in known else ())
            if first:
                last = split_compound(right, known, minimum=minimum) or (head if head in known else right,)
                return first + tuple(last)
    return ()


def contains_phrase(haystack: list[str], phrase: list[str]) -> bool:
    """True when the stems of ``phrase`` appear in ``haystack`` one after another."""
    if not phrase or len(phrase) > len(haystack):
        return False
    first, size = phrase[0], len(phrase)
    for index, value in enumerate(haystack[: len(haystack) - size + 1]):
        if value == first and haystack[index:index + size] == phrase:
            return True
    return False


# ------------------------------------------------------------------------------------------------- numbers

NUMBER_WORDS = {
    "zwei": 2, "drei": 3, "vier": 4, "fuenf": 5, "sechs": 6, "sieben": 7, "acht": 8, "neun": 9, "zehn": 10,
    "elf": 11, "zwoelf": 12, "dreizehn": 13, "vierzehn": 14, "fuenfzehn": 15, "sechzehn": 16, "siebzehn": 17,
    "achtzehn": 18, "neunzehn": 19, "zwanzig": 20, "dreissig": 30, "vierzig": 40, "fuenfzig": 50, "sechzig": 60,
    "siebzig": 70, "achtzig": 80, "neunzig": 90, "hundert": 100, "tausend": 1000, "dutzend": 12,
    "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "hundred": 100, "thousand": 1000, "dozen": 12,
}
# Number words that start a compound adjective: "zwölfköpfiges Team", "sechsmonatiges Praktikum".
_WORD_PREFIX = re.compile(
    r"^(" + "|".join(sorted((word for word in NUMBER_WORDS if word.isascii()), key=len, reverse=True)) + r")"
    r"(koepfig|jaehrig|monatig|woechig|taegig|stuendig|fach|mal)\w*$"
)
# Digits in German format. Digits glued to letters ("B2", "S/4HANA", "AZ-900") are names, not numbers; a full date
# (01.04.2026) or month and year (04/2026) is a date. A unit may follow.
NUMBER = re.compile(
    r"(?<![\w.,/-])(?P<num>\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+,\d+|\d+\.\d+|\d+)(?![\w/]|[.,]\d)"
    r"(?P<unit>\s?(?:%|Prozentpunkt\w*|Prozent\b|€|Euro\b|EUR\b|Mio\.?|Millionen\b|Mrd\.?|Milliarden\b|Tsd\.?|"
    r"Tausend\b|percent\b|million\b|thousand\b|k\b))?",
    re.IGNORECASE,
)
_ENGLISH_NUMBER = re.compile(r"(?<![\w.,/-])(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?)(?![\w/]|[.,]\d)")
YEAR = re.compile(r"^(?:19[5-9]\d|20[0-4]\d)$")


@dataclass(frozen=True)
class Number:
    value: float
    unit: str      # "%", "€" or ""
    text: str      # as written, with its unit
    start: int
    end: int
    word: bool = False  # written as a word ("zwölf")

    @property
    def shown(self) -> str:
        return self.text.strip()


def number_value(text: str, *, english: bool = False) -> float | None:
    """Value of one written number: "1.200" -> 1200, "1,5" -> 1.5, "35" -> 35; English "1,200" -> 1200."""
    raw = str(text or "").strip()
    if english and re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", raw):
        raw = raw.replace(",", "")
    elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?", raw):
        raw = raw.replace(".", "").replace(",", ".")
    else:
        raw = raw.replace(",", ".")
    try:
        return float(raw)
    except ValueError:
        folded = fold(raw)
        return float(NUMBER_WORDS[folded]) if folded in NUMBER_WORDS else None


_MULTIPLIERS = {"mio": 1e6, "millionen": 1e6, "million": 1e6, "mrd": 1e9, "milliarden": 1e9, "tsd": 1e3, "tausend": 1e3,
                "thousand": 1e3, "k": 1e3, "t": 1e3}
_CURRENCY = {"€", "euro", "eur"}


def unit_factor(raw: str) -> tuple[str, float]:
    """Unit and multiplier of a number's unit text: "%" -> ("%", 1), "Mio." -> ("", 1e6), and a multiplier with its
    currency as one unit (Setup for anyone, 2026-12-11): "Mio. €", "Mio. Euro", "Millionen Euro" -> ("€", 1e6),
    "T€" and "k€" -> ("€", 1e3)."""
    unit = fold(raw).strip(" .")
    if unit.startswith(("%", "prozent", "percent")):
        return "%", 1.0
    if unit in _CURRENCY:
        return "€", 1.0
    if unit in _MULTIPLIERS and unit != "t":
        return "", _MULTIPLIERS[unit]
    parts = [part for part in re.split(r"[\s.]+|(?<=[a-z])(?=€)", unit) if part]
    if len(parts) == 2 and parts[0] in _MULTIPLIERS and parts[1] in _CURRENCY:
        return "€", _MULTIPLIERS[parts[0]]
    if len(parts) == 2 and parts[0] in _CURRENCY and parts[1] in _MULTIPLIERS:   # "EUR Mio."
        return "€", _MULTIPLIERS[parts[1]]
    return "", 1.0


def number_of(value: object, unit: object = "") -> tuple[float | None, str]:
    """The value and unit kind ("%", "€" or "") of a number as a ledger writes it: the value alone ("3,66", "zwei") with
    its unit ("Mio. €"), or the value with its unit in it ("3,66 Mio. €", "35 %", "200.000 €"): one number with its
    unit (Setup for anyone, 2026-12-11)."""
    raw = clean(value).strip()
    kind, factor = unit_factor(str(unit or ""))
    parsed = number_value(raw.replace("%", "").strip())
    if parsed is None:
        found = numbers(raw)
        if len(found) != 1:
            return None, kind
        number = found[0]
        rest = (raw[:number.start] + raw[number.end:]).strip()
        extra_kind, extra = unit_factor(rest) if rest else ("", 1.0)
        if rest and extra == 1.0 and not extra_kind:
            return None, kind
        return number.value * extra * factor, number.unit or extra_kind or kind
    if "%" in raw and not kind:
        kind = "%"
    return parsed * factor, kind


def numbers(text: str, *, english: bool = False, words: bool = True) -> list[Number]:
    """Every number in a text that is not a year or part of a name, with its unit, in order."""
    source = clean(text)
    found: list[Number] = []
    taken: list[tuple[int, int]] = []
    if english:
        for match in _ENGLISH_NUMBER.finditer(source):
            value = number_value(match.group("num"), english=True)
            if value is not None:
                found.append(Number(value, "", match.group(0), match.start(), match.end()))
                taken.append((match.start(), match.end()))
    for match in NUMBER.finditer(source):
        if any(start <= match.start() < end for start, end in taken):
            continue
        raw = match.group("num")
        if YEAR.match(raw) and not match.group("unit"):
            continue  # a year is a date, checked with the dates
        value = number_value(raw)
        if value is None:
            continue
        unit, factor = unit_factor(match.group("unit") or "")
        found.append(Number(value * factor, unit, match.group(0), match.start(), match.end()))
    if words:
        for token in tokens(source):
            if token.folded in NUMBER_WORDS:
                found.append(Number(float(NUMBER_WORDS[token.folded]), "", token.text, token.start, token.end, True))
                continue
            prefix = _WORD_PREFIX.match(token.folded)
            if prefix:
                found.append(Number(float(NUMBER_WORDS[prefix.group(1)]), "", token.text, token.start, token.end, True))
    return sorted(found, key=lambda number: number.start)


def same_value(left: float, right: float) -> bool:
    return abs(left - right) <= 1e-9 * max(1.0, abs(left), abs(right))


# ------------------------------------------------------------------------------------------------- titles in letters

_APPRENTICESHIP = re.compile(r"^\s*(?:ausbildung|azubi)\b(?:\s*(?:zum|zur|zu|als)\b)?\s*[:,-]?\s*(.*)$", re.IGNORECASE)
_DUAL_STUDY = re.compile(r"^\s*dual(?:es|er|e)\s+studi\w*\b\s*[:,-]?\s*(.*)$", re.IGNORECASE)
_VOLONTARIAT = re.compile(r"^\s*volontariat\b\s*[:,-]?\s*(.*)$", re.IGNORECASE)


def application_subject(title: object) -> str:
    """The subject line of a letter or an e-mail: "Bewerbung als Pflegefachkraft", but for an Ausbildung "Bewerbung um
    einen Ausbildungsplatz als Verkäufer", for a duales Studium "Bewerbung um einen Platz im dualen Studium BWL" and
    for a Volontariat "Bewerbung um das Volontariat Museum" (Setup for Everyone, 2026-12-02)."""
    text = " ".join(str(title or "").split())
    for pattern, lead in ((_DUAL_STUDY, "Bewerbung um einen Platz im dualen Studium"),
                          (_APPRENTICESHIP, "Bewerbung um einen Ausbildungsplatz als"),
                          (_VOLONTARIAT, "Bewerbung um das Volontariat")):
        match = pattern.match(text)
        if match and match.group(1).strip():
            return f"{lead} {match.group(1).strip()}"
        if match:
            return lead.removesuffix(" als")
    return f"Bewerbung als {text}" if text else "Bewerbung"


def position_phrase(title: object) -> str:
    """What the person applies for, after "für": "die Position Pflegefachkraft", "den Ausbildungsplatz als Verkäufer",
    "das Volontariat Museum"."""
    subject = application_subject(title)
    for lead, phrase in (("Bewerbung um einen Platz im dualen Studium", "den Platz im dualen Studium"),
                         ("Bewerbung um einen Ausbildungsplatz als", "den Ausbildungsplatz als"),
                         ("Bewerbung um das Volontariat", "das Volontariat")):
        if subject.startswith(lead.removesuffix(" als")):
            rest = subject[len(lead):] if subject.startswith(lead) else ""
            return (phrase + rest).strip() if rest else phrase.removesuffix(" als")
    return f"die Position {' '.join(str(title or '').split())}".strip()
