"""Form agent (setting form_agent, Form Agent chat 2026-11-29): fields the rules do not recognise, mapped to key names.

The extension reads a short digest of every field the rules leave unrecognised (extension/agent.js): label, type,
options, section and whether it is required, all of it the page's own text. This module checks that digest before
anything else sees it: only known field types, bounded lengths, never a consent, CAPTCHA, password or voluntary
question, and never a value of the person (a profile or CV value found in the page text is cut out).

The mapping is stored per portal and form signature (the fields' identities, not the URL) in out/form_maps.json, so
the same form is filled again without a model call; a field known from another form of the same portal needs none
either. A correction the person makes in the panel is stored per portal and wins over every other mapping. The store
holds no page text that could carry a value of the person: field identities are kept as hashes, labels scrubbed.

Design idea from skkhub/AI-form-filler-crx (MIT): the model returns structured mappings, never code, and the
mapping is kept per form and replayed without a model call. No code is taken from it.
"""
from __future__ import annotations

import hashlib
import math
import re
from datetime import datetime
from pathlib import Path
from typing import Iterable, Mapping, Sequence

# Field types a digest record can have (agent.js typeOf).
TYPES = ("text", "email", "tel", "url", "number", "date", "month", "textarea", "select", "radio", "combobox", "file")
LIMITS = {"identity": 300, "label": 120, "group": 80, "section": 60, "option": 40}
MAX_OPTIONS = 8
MAX_FIELDS = 12  # records per request: one request per form stays small
CHARS_PER_TOKEN = 3  # cautious for German and for key names (Story Agent used the same)

_FOLD = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss", "Ä": "ae", "Ö": "oe", "Ü": "ue"})

# The same rules as agent.js NEVER, NEVER_OPTION and VOLUNTARY: checked again here, so a record that slipped
# through in the page never reaches a request.
NEVER = re.compile(
    r"captcha|passwor[dt]|kennwort|sicherheitscode|security code|verification code|bestaetigungscode|einwillig|\bwillige\b|"
    r"zustimm|datenschutz|privacy|consent|\bterms\b|\bagb\b|bedingungen|i agree|ich stimme|ich bestaetige|i confirm|"
    r"i certify|declaration|erklaerung|acknowledg|gender|geschlecht|pronoun|\brace\b|ethnic|hispanic|latino|veteran|"
    r"disab|behinder|accommodation|sexual|orientation|religio|konfession|criminal|convicted|felony|vorstraf|straftat|"
    r"marital|familienstand|pregnan|schwanger|gesundheit|\bhealth\b|gewerkschaft|\bunion\b|\bage\b|\balter\b"
)
# Fields about another person (a referee, an emergency contact, a supervisor, a relative) and identity, tax or bank
# numbers: never sent and never mapped, so the person's own name, phone or address cannot land in them (HQ review).
OTHER = re.compile(
    r"\breferr|\breferen[cz]|empfehl|empfohlen|geworben|notfall|emergency|next of kin|angehoerig|vorgesetzt|supervisor|"
    r"\bmanager\b|ansprechpartner|contact person|kontaktperson|buerge|partner|ehegatt|spouse|mother|father|mutter|vater|"
    r"parent|eltern|maiden|geburtsname|\biban\b|\bbic\b|\bbank|konto|account number|sozialversicherung|social security|"
    r"\bssn\b|steuer|\btax\b|passport|reisepass|ausweis|national id|identity (?:card|number)|\bid number\b|"
    r"krankenkasse|krankenversicher|health insurance|rentenversicherung"
)
NEVER_OPTION = re.compile(r"^(?:male|female|maennlich|weiblich|divers|diverse|non ?binary|nonbinary)$")
VOLUNTARY = re.compile(r"equal (?:employment )?opportunit|\beeo\b|voluntary (?:disclosure|self)|self ?identif|freiwillige angaben")

# Knock-out questions, the same rules as agent.js KNOCKOUT: never sent to the mapper (they wait for the person).
KNOCKOUT = (
    ("work_permit", re.compile(
        r"arbeitserlaubnis|arbeitsberechtigung|aufenthalts(?:titel|erlaubnis|genehmigung)|\bvisum\b|\bvisa\b|sponsor|"
        r"work permit|work authori[sz]ation|authori[sz]ed to work|eligible to work|right to work|"
        r"legally (?:allowed|entitled|permitted|authori[sz]ed) to work|staatsbuergerschaft|citizenship|immigration")),
    ("salary", re.compile(
        r"gehalt|salary|verguetung|compensation|jahresbrutto|bruttojahres|einkommen|\blohn\b|"
        r"pay (?:expectation|range|requirement)|desired pay|stundenlohn|stundensatz|hourly (?:rate|wage)|tagessatz|verdienen")),
    ("degree", re.compile(
        r"(?:abgeschlossene[nrs]?|completed|have you (?:completed|earned|obtained)|do you (?:have|hold|possess)|haben sie|"
        r"verfuegen sie (?:ueber)?|besitzen sie).{0,60}(?:studium|hochschul|degree|bachelor|master|diplom|promotion|phd|"
        r"doctorate|abschluss)|(?:hoechste[nrsm]?|highest).{0,30}(?:abschluss|bildung|degree|education|qualification)|"
        r"(?:degree|abschluss|studium) in\b|required degree")),
    ("years", re.compile(
        r"(?:how many|wie viele|anzahl).{0,40}(?:years|jahre)|years? of (?:professional |relevant |work )?experience|"
        r"jahre(?:n)? (?:berufs|praxis)?erfahrung|(?:berufs|praxis)erfahrung.{0,20}jahren|erfahrung in jahren|"
        r"at least \d+ years|mindestens \d+ jahre")),
    ("notice_period", re.compile(r"kuendigungsfrist|notice period|\bnotice\b|freistellung")),
    ("relocation", re.compile(
        r"relocat|umzug|umzieh|umzugsbereit|willing to move|bereit.{0,40}(?:umzuziehen|zu ziehen)|standortwechsel|wohnortwechsel")),
)


def knockout_topic(record: Mapping[str, object]) -> str:
    """The knock-out topic of a digest record (work_permit, salary, degree, years, notice_period, relocation) or ''."""
    text = fold(f"{record.get('label', '')} {record.get('group', '')}")
    return next((topic for topic, pattern in KNOCKOUT if pattern.search(text)), "")


# Profile values that name nobody (a level, a country, a yes or no): left in page text, where options list them.
CATEGORICAL = {"salutation", "academic_title", "country", "nationality", "german_level", "english_level", "disability",
               "relocation", "travel_willingness", "driving_licence"}


def fold(text: object) -> str:
    """Lowercase words with umlauts folded and symbols removed, as agent.js words()."""
    value = str(text or "").translate(_FOLD).casefold()
    value = re.sub(r"[^\w\s/&.+#'-]", " ", value)
    return " ".join(value.split())


def _clip(value: object, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit].strip()


def personal_values(profile: Mapping[str, object] | None, cv: Mapping[str, object] | None = None) -> list[str]:
    """The person's values that could identify them in page text: names, contact, address, links, employers, schools."""
    values: set[str] = set()
    for key, value in (profile or {}).items():
        text = " ".join(str(value or "").split())
        if key in CATEGORICAL or len(text) < 3:
            continue
        if key in {"first_name", "last_name"}:
            values.update(part for part in re.split(r"[\s-]+", text) if len(part) >= 3)
        if len(text) >= 4 or key in {"first_name", "last_name"}:
            values.add(text)
    for entry in (cv or {}).get("work") or []:
        if isinstance(entry, Mapping) and len(str(entry.get("employer") or "")) >= 3:
            values.add(" ".join(str(entry["employer"]).split()))
    for entry in (cv or {}).get("education") or []:
        if isinstance(entry, Mapping) and len(str(entry.get("school") or "")) >= 3:
            values.add(" ".join(str(entry["school"]).split()))
    return sorted(values, key=len, reverse=True)


def scrub(text: str, values: Sequence[str]) -> str:
    """The text without any of the person's values (whole words, any case); digits of a phone number count too."""
    result = str(text or "")
    for value in values:
        if not value:
            continue
        digits = re.sub(r"\D", "", value)
        if len(digits) >= 6 and len(digits) >= len(value.replace(" ", "")) - 3:
            # A phone number in another format ("0151 000000" for "+49 151 000000"): its last six digits.
            result = re.sub(r"[\d][\d\s/().-]{4,}\d", lambda match: "…" if re.sub(r"\D", "", match.group(0))[-6:] == digits[-6:] else match.group(0), result)
        result = re.sub(rf"(?<!\w){re.escape(value)}(?!\w)", "…", result, flags=re.IGNORECASE)
    return " ".join(result.split())


def never(record: Mapping[str, object]) -> bool:
    """A consent, CAPTCHA, password or voluntary question: never sent, never mapped."""
    text = fold(f"{record.get('label', '')} {record.get('group', '')}")
    if NEVER.search(text) or OTHER.search(text) or VOLUNTARY.search(fold(record.get("section"))):
        return True
    return any(NEVER_OPTION.match(fold(option)) for option in record.get("options") or [])


def clean_digest(
    records: Iterable[object], values: Sequence[str] = (), *, limit: int = MAX_FIELDS,
) -> tuple[list[dict[str, object]], dict[str, int]]:
    """Checked digest records and what was left out (bad: not a digest record; never: consent, CAPTCHA and the like;
    knockout: a knock-out question; same: an identity seen before; over: beyond the limit). Every text is cut to its
    length and scrubbed of the person's values."""
    kept: list[dict[str, object]] = []
    skipped = {"bad": 0, "never": 0, "knockout": 0, "same": 0, "over": 0}
    seen: set[str] = set()
    for item in records:
        if not isinstance(item, Mapping) or str(item.get("type") or "") not in TYPES:
            skipped["bad"] += 1
            continue
        identity = _clip(item.get("identity"), LIMITS["identity"])
        options = [_clip(option, LIMITS["option"]) for option in list(item.get("options") or [])[:MAX_OPTIONS]
                   if isinstance(option, (str, int, float))]
        record = {
            "identity": identity,
            "label": scrub(_clip(item.get("label"), LIMITS["label"]), values),
            "group": scrub(_clip(item.get("group"), LIMITS["group"]), values),
            "type": str(item["type"]),
            "options": [scrub(option, values) for option in options if option],
            "more": max(0, min(int(item.get("more") or 0) if str(item.get("more") or "0").isdigit() else 0, 9999)),
            "section": scrub(_clip(item.get("section"), LIMITS["section"]), values),
            "required": bool(item.get("required")),
        }
        if not identity or not (record["label"] or record["group"]):
            skipped["bad"] += 1
            continue
        if never(record):
            skipped["never"] += 1
            continue
        if knockout_topic(record):
            skipped["knockout"] += 1
            continue
        if identity in seen:
            skipped["same"] += 1
            continue
        seen.add(identity)
        if len(kept) >= limit:
            skipped["over"] += 1
            continue
        kept.append(record)
    return kept, skipped


def digest_line(number: int, record: Mapping[str, object]) -> str:
    """One field as the request shows it: number|label (group) *|type, then |options +more when it has options. Its
    section is the heading line above it (digest_text)."""
    label = str(record.get("label") or "")
    group = str(record.get("group") or "")
    name = f"{label} ({group})" if label and group else (label or group)
    if record.get("required"):
        name += " *"
    options = "/".join(str(option) for option in record.get("options") or [])
    if record.get("more"):
        options += f" +{record['more']}"
    return "|".join([str(number), name, str(record.get("type") or "")] + ([options] if options else []))


def digest_text(records: Sequence[Mapping[str, object]]) -> str:
    """The digest as the request shows it: every section once, as [section], with its fields below it."""
    lines: list[str] = []
    section = None
    for number, record in enumerate(records, 1):
        if str(record.get("section") or "") != section:
            section = str(record.get("section") or "")
            lines.append(f"[{section}]")
        lines.append(digest_line(number, record))
    return "\n".join(lines)


def estimate_tokens(text: str) -> int:
    """Input tokens of a text, estimated on the cautious side (3 characters per token)."""
    return math.ceil(len(text or "") / CHARS_PER_TOKEN)


# ---------------------------------------------------------------- the mapper (step 2)

# The key names the mapper may give, with the field types each fits. Values are never sent: the extension fills a
# mapped field from data.json (the profile, in which the export already put the answer-bank facts, and the CV data),
# the package's files. Left out on purpose: the knock-out topics (salary, notice period, relocation, work permit, the
# highest degree) and the person's own answers (disability, gender, hourly wage, weekly hours, referrer, office).
LINE = frozenset({"text", "combobox"})
CHOICE = frozenset({"select", "radio", "combobox"})
DATE_PART = frozenset({"text", "number", "select", "combobox"})
PROFILE_KEYS: dict[str, frozenset[str]] = {
    "salutation": LINE | CHOICE, "academic_title": LINE | CHOICE, "first_name": LINE, "last_name": LINE,
    "full_name": LINE, "email": frozenset({"text", "email"}),
    "phone": frozenset({"text", "tel"}), "street": LINE, "house_number": LINE, "street_full": LINE,
    "postal_code": frozenset({"text", "number"}), "city": LINE, "postal_city": LINE,
    "address_full": frozenset({"text", "textarea"}), "country": LINE | CHOICE, "nationality": LINE | CHOICE,
    "birth_date": frozenset({"text", "date"}), "birth_day": DATE_PART, "birth_month": DATE_PART, "birth_year": DATE_PART,
    "birth_place": LINE, "linkedin": frozenset({"text", "url"}), "xing": frozenset({"text", "url"}),
    "github": frozenset({"text", "url"}), "website": frozenset({"text", "url"}),
    "german_level": LINE | CHOICE, "english_level": LINE | CHOICE, "other_languages": frozenset({"text", "textarea"}),
    "start_date": frozenset({"text", "date", "month"}), "start_day": DATE_PART, "start_month": DATE_PART,
    "start_year": DATE_PART, "current_title": LINE, "current_employer": LINE,
    "current_employment": frozenset({"text", "textarea"}), "graduation_date": frozenset({"text", "date", "month"}),
    "travel_willingness": frozenset({"text", "textarea"}), "driving_licence": frozenset({"text"}),
    "source": LINE | CHOICE, "cover_letter_text": frozenset({"textarea"}),
}
# One entry of the CV data (lebenslauf_daten.yaml): entries.js fills it into the card it belongs to.
CV_KEYS: dict[str, frozenset[str]] = {
    "work.title": LINE, "work.employer": LINE, "work.location": LINE, "work.description": frozenset({"text", "textarea"}),
    "education.school": LINE, "education.degree": LINE | CHOICE, "education.field": LINE | frozenset({"select"}),
    "education.grade": frozenset({"text"}), "language.name": LINE | frozenset({"select"}),
    "language.level": LINE | CHOICE, "skill": LINE,
}
FILE_KEYS: dict[str, frozenset[str]] = {name: frozenset({"file"}) for name in ("cv", "letter", "attachments", "documents")}
KEYS: dict[str, frozenset[str]] = {**PROFILE_KEYS, **CV_KEYS, **FILE_KEYS}
ASK = "ask"
# A key for contact, address or birth data is accepted only when the field's own text names that kind of data: a
# wrong pair must not put the person's phone, e-mail or address into a field that asks for something else.
SPECIFIC = {"email": "email", "phone": "tel"}  # the field's own type already names the data
HINTS: dict[str, re.Pattern[str]] = {
    "email": re.compile(r"mail"),
    "phone": re.compile(r"tel|phone|mobil|handy|rufnummer|nummer|number"),
    "first_name": re.compile(r"name|heiss"), "last_name": re.compile(r"name|heiss"), "full_name": re.compile(r"name|heiss"),
    "street": re.compile(r"stras|street|adress|address|anschrift"),
    "house_number": re.compile(r"haus|house|nr|nummer|number"),
    "street_full": re.compile(r"stras|street|adress|address|anschrift"),
    "address_full": re.compile(r"adress|address|anschrift"),
    "postal_code": re.compile(r"plz|postleit|postal|zip|postcode"),
    "postal_city": re.compile(r"plz|postleit|postal|zip|postcode|ort|stadt|city|town"),
    "city": re.compile(r"ort|stadt|city|town"),
    "birth_date": re.compile(r"geb|birth|born"), "birth_day": re.compile(r"geb|birth|born"),
    "birth_month": re.compile(r"geb|birth|born"), "birth_year": re.compile(r"geb|birth|born"),
    "birth_place": re.compile(r"geb|birth|born"),
    "linkedin": re.compile(r"linkedin|profil|url|link"), "xing": re.compile(r"xing|profil|url|link"),
    "github": re.compile(r"github|git|profil|url|link|portfolio"),
    "nationality": re.compile(r"national|staatsangehoerig|citizen"),
    # the whole letter only where the field asks for a letter, never for a single question ("Why this position?")
    "cover_letter_text": re.compile(r"anschreiben|motivationsschreiben|cover|letter|bewerbungsschreiben"),
}

SYSTEM = "You map the fields of a web form to key names. Answer only with lines id=key or id=ask."
MAX_REQUEST_TOKENS = 480  # estimated (system prompt and request): fields beyond it wait for the next visit
REPLY = re.compile(r"^\s*(\d{1,3})\s*[=:]\s*([A-Za-z_][\w.]*)\s*$")


def build_request(records: Sequence[Mapping[str, object]]) -> str:
    """The one request for a new form: the digest and the key names that fit its field types, never a value."""
    types = {str(record.get("type") or "") for record in records}
    fitting = lambda keys: [name for name, kinds in keys.items() if kinds & types]  # noqa: E731
    groups = [f"{title}: {' '.join(names)}" for title, names in (
        ("profile", fitting(PROFILE_KEYS)), ("cv entry", fitting(CV_KEYS)), ("files", fitting(FILE_KEYS))) if names]
    return "\n".join([
        "Map each field of a job application form to the key whose value it asks for; ask if none fits exactly or you "
        "are unsure. Never guess.",
        "Keys", *groups,
        "Fields (id|label (group)|type|options) under their [section]", digest_text(records),
        "One line per field: id=key or id=ask",
    ])


def request_tokens(records: Sequence[Mapping[str, object]]) -> int:
    """The estimated input tokens of the request for these records, the system prompt included."""
    return estimate_tokens(SYSTEM + "\n" + build_request(records))


def fit_request(records: Sequence[Mapping[str, object]], limit: int = MAX_REQUEST_TOKENS) -> list[Mapping[str, object]]:
    """The records whose request stays within the token limit, in page order; the rest wait (they are not stored, so
    the next visit asks for them, with the fields known by then left out)."""
    kept = list(records)
    while len(kept) > 1 and request_tokens(kept) > limit:
        kept.pop()
    return kept


def parse_reply(text: str) -> dict[int, str]:
    """The id=key lines of a reply; anything else in it is ignored."""
    found: dict[int, str] = {}
    for line in str(text or "").replace("```", "\n").splitlines():
        match = REPLY.match(line)
        if match and int(match.group(1)) not in found:
            found[int(match.group(1))] = match.group(2)
    return found


def unprefixed(key: str) -> str:
    """A key written with the name of its group in the request ("profile.website", "files.cv"): the measured Claude
    Haiku replies (Release, 2026-11-30) did this for profile keys, after the cv entry keys ("education.field"). The key
    itself still has to pass every check below."""
    head, _, rest = str(key).partition(".")
    group = {"profile": PROFILE_KEYS, "files": FILE_KEYS, "file": FILE_KEYS}.get(head.casefold())
    return rest if key not in KEYS and group is not None and rest in group else key


def validate(
    answers: Mapping[int, str], records: Sequence[Mapping[str, object]],
) -> tuple[dict[str, str], list[dict[str, str]]]:
    """identity -> key or "ask" for every record; a key that does not exist or does not fit the field's type is
    dropped (the field is left for the person) and listed with its reason."""
    mapping: dict[str, str] = {}
    rejected: list[dict[str, str]] = []
    for number, record in enumerate(records, 1):
        key = unprefixed(answers.get(number, ASK))
        identity = str(record["identity"])
        label = str(record.get("label") or record.get("group") or "")
        if key == ASK:
            mapping[identity] = ASK
        elif key not in KEYS:
            mapping[identity] = ASK
            rejected.append({"label": label, "key": key, "reason": "no such key"})
        elif str(record.get("type")) not in KEYS[key]:
            mapping[identity] = ASK
            rejected.append({"label": label, "key": key, "reason": f"{key} does not fit a {record.get('type')} field"})
        elif key in HINTS and SPECIFIC.get(key) != str(record.get("type")) and not HINTS[key].search(fold(f"{record.get('label', '')} {record.get('group', '')}")):
            mapping[identity] = ASK
            rejected.append({"label": label, "key": key, "reason": f"the field does not name {key}"})
        else:
            mapping[identity] = key
    return mapping, rejected


def ask_model(
    records: Sequence[Mapping[str, object]], *, model: str = "haiku", runner=None,
) -> tuple[dict[str, str], list[dict[str, str]], dict[str, object]]:
    """One Claude Haiku request through the person's Claude Code sign-in (jobfilter/claude_writer.py): the digest and
    key names, plain text, no tools. Returns the checked mapping, the dropped pairs and the usage record."""
    import subprocess

    from .claude_writer import ask_claude
    reply, usage = ask_claude(
        build_request(records), model=model, runner=runner or subprocess.run, purpose="form-map", jobs=1,
        fields=len(records), return_usage=True, structured_output=False, system_prompt=SYSTEM,
    )
    mapping, rejected = validate(parse_reply(reply), records)
    return mapping, rejected, usage


# ---------------------------------------------------------------- the store (step 3)

STORE_FORMS = 500  # forms kept, the least recently used dropped first
STORE_KNOWN = 2000  # field identities kept per portal
PORTAL = re.compile(r"[a-z][a-z0-9_-]{0,39}")
HOST = re.compile(r"[a-z0-9][a-z0-9.-]{0,252}")


def field_hash(identity: str) -> str:
    return hashlib.sha256(str(identity).encode("utf-8")).hexdigest()[:16]


def portal_key(portal: object, host: object = "") -> str:
    """The portal adapter (workday, personio, ...); for any other page its host, so different sites never share."""
    name = str(portal or "").strip().casefold()
    site = str(host or "").strip().casefold().removeprefix("www.")
    if name and name != "generic" and PORTAL.fullmatch(name):
        return name
    return f"host:{site}" if HOST.fullmatch(site) else "host:"


def signature(portal: str, identities: Iterable[str]) -> str:
    """The form: its portal and the identities of its unrecognised fields (labels, groups, types, sections, options)."""
    text = portal + "\n" + "\n".join(sorted(set(str(identity) for identity in identities)))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def empty_store() -> dict:
    return {"version": 1, "forms": {}, "known": {}, "corrections": {}}


def load_store(path: str | Path) -> dict:
    import json
    try:
        from .safeio import read_text
        value = json.loads(read_text(Path(path)))
    except (OSError, ValueError):
        return empty_store()
    if not isinstance(value, dict) or value.get("version") != 1:
        return empty_store()
    store = empty_store()
    for part in ("forms", "known", "corrections"):
        if isinstance(value.get(part), dict):
            store[part] = value[part]
    return store


def save_store(path: str | Path, store: Mapping[str, object]) -> None:
    from .safeio import atomic_write_json
    forms = store.get("forms") or {}
    if len(forms) > STORE_FORMS:
        keep = sorted(forms, key=lambda name: str((forms[name] or {}).get("used") or ""), reverse=True)[:STORE_FORMS]
        store["forms"] = {name: forms[name] for name in keep}
    for portal, known in list((store.get("known") or {}).items()):
        if len(known) > STORE_KNOWN:
            store["known"][portal] = dict(list(known.items())[-STORE_KNOWN:])
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(Path(path), store, indent=1)


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def lookup(store: Mapping[str, object], portal: str, form: str, records: Sequence[Mapping[str, object]]) -> dict[str, dict]:
    """identity -> {key, by} for the records the store knows: the person's correction first, then this form, then
    the same field on another form of the portal."""
    corrections = (store.get("corrections") or {}).get(portal) or {}
    fields = ((store.get("forms") or {}).get(form) or {}).get("fields") or {}
    known = (store.get("known") or {}).get(portal) or {}
    found: dict[str, dict] = {}
    for record in records:
        identity = str(record["identity"])
        hashed = field_hash(identity)
        if hashed in corrections:
            found[identity] = {"key": str(corrections[hashed].get("key") or ASK), "by": "person"}
        elif hashed in fields:
            found[identity] = {"key": str(fields[hashed].get("key") or ASK), "by": "store"}
        elif hashed in known:
            found[identity] = {"key": str(known[hashed] or ASK), "by": "store"}
    # Only keys that still exist and fit: a store written by an older version never fills a field wrongly.
    types = {str(record["identity"]): str(record.get("type")) for record in records}
    return {identity: item for identity, item in found.items()
            if item["key"] == ASK or types.get(identity) in KEYS.get(item["key"], ())}


def remember(store: dict, portal: str, form: str, host: str, records: Sequence[Mapping[str, object]],
             mapping: Mapping[str, str]) -> None:
    """Keep what the model gave for these records: in the form and as fields known on the portal."""
    entry = store["forms"].setdefault(form, {"portal": portal, "host": host, "fields": {}, "created": _now(), "uses": 0})
    known = store["known"].setdefault(portal, {})
    for record in records:
        identity = str(record["identity"])
        if identity not in mapping:
            continue
        hashed = field_hash(identity)
        entry["fields"][hashed] = {"key": mapping[identity], "label": str(record.get("label") or record.get("group") or "")[:80]}
        known.pop(hashed, None)
        known[hashed] = mapping[identity]
    entry["used"] = _now()


def correct(store: dict, portal: str, identity: str, key: str, label: str = "") -> None:
    """The person's mapping of one field: stored for the portal, it wins on every later form."""
    store["corrections"].setdefault(portal, {})[field_hash(identity)] = {"key": key, "label": str(label)[:80], "at": _now()}


def map_fields(
    digest: Iterable[object], *, values: Sequence[str] = (), confirmed: bool, writer: str = "claude",
    model: str = "haiku", runner=None, usage_path=None, check=None, store_path=None, portal: str = "generic",
    host: str = "",
) -> dict[str, object]:
    """The mapping of one form's unrecognised fields. From the store when it knows every field (no model call, no
    tokens, before "Ich bewerbe mich" too); otherwise one model request for the fields it does not know, only for a
    confirmed application with letter_writer claude and a signed-in Claude Code (``check`` raises ClaudeUnavailable
    otherwise). Without them the fields the store does not know stay with the person, as before."""
    from .claude_writer import ClaudeUnavailable, check_plan
    from .metrics import append_jsonl, usage_record
    records, skipped = clean_digest(digest, values)
    place = portal_key(portal, host)
    result: dict[str, object] = {"mapping": {}, "by": {}, "rejected": [], "skipped": skipped, "fields": len(records),
                                 "tokens": 0, "portal": place}
    if not records:
        return {**result, "source": "empty"}
    store = load_store(store_path) if store_path else empty_store()
    form = signature(place, [record["identity"] for record in records])
    found = lookup(store, place, form, records)
    result.update(signature=form, mapping={identity: item["key"] for identity, item in found.items()},
                  by={identity: item["by"] for identity, item in found.items()})
    missing = [record for record in records if record["identity"] not in found]
    if not missing:
        if store_path:
            entry = store["forms"].get(form)
            if entry:
                entry["used"] = _now()
                entry["uses"] = int(entry.get("uses") or 0) + 1
            else:
                remember(store, place, form, str(host or ""), records, result["mapping"])
            save_store(store_path, store)
        if usage_path:
            append_jsonl(usage_path, usage_record({}, purpose="form-map-store", jobs=1, model="", fields=len(records)))
        return {**result, "source": "store"}
    if writer != "claude":
        return {**result, "source": "off", "reason": "letter_writer is not claude: the form agent asks no model"}
    if not confirmed:
        return {**result, "source": "waiting", "reason": "Press Ich bewerbe mich: then the form agent maps the open fields once"}
    import subprocess
    sent = fit_request(missing)
    try:
        (check or check_plan)(runner or subprocess.run)
        mapping, rejected, usage = ask_model(sent, model=model, runner=runner)
    except ClaudeUnavailable as error:
        return {**result, "source": "unavailable", "reason": str(error), "kind": error.kind}
    if usage_path:
        append_jsonl(usage_path, usage)
    if store_path:
        remember(store, place, form, str(host or ""), sent, mapping)
        save_store(store_path, store)
    tokens = sum(int(usage.get(key) or 0) for key in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
    return {**result, "source": "claude", "mapping": {**result["mapping"], **mapping},
            "by": {**result["by"], **{identity: "claude" for identity in mapping}}, "rejected": rejected,
            "tokens": tokens, "sent": len(sent), "estimated_input_tokens": request_tokens(sent)}


def key_catalogue() -> dict[str, list[str]]:
    """Every key the mapper and the panel may give, with the field types it fits (for the panel's choice list)."""
    return {name: sorted(kinds) for name, kinds in KEYS.items()}


def _extension_data(config) -> dict:
    """data.json of the extension (profile and CV data): only to know which values to cut out of page text."""
    import json
    try:
        from .safeio import read_text
        data = json.loads(read_text(config.autofill_extension_dir / "data" / "data.json"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def answer_map_request(config, body: Mapping[str, object], *, confirmed: bool, runner=None) -> dict[str, object]:
    """/api/form-map: the app's side of a map request from the extension. Off unless form_agent and
    extended_form_filling are on; then map_fields decides."""
    if not getattr(config, "form_agent", False) or not getattr(config, "extended_form_filling", False):
        return {"mapping": {}, "rejected": [], "source": "off", "reason": "form_agent is off", "tokens": 0}
    data = _extension_data(config)
    values = personal_values(data.get("profile"), (data.get("form") or {}).get("cv"))
    fields = body.get("fields") if isinstance(body.get("fields"), list) else []
    result = map_fields(
        list(fields)[:40], values=values, confirmed=confirmed, writer=str(getattr(config, "letter_writer", "claude")),
        model=str(getattr(config, "claude_model", "haiku")), runner=runner,
        usage_path=config.output_dir / "usage.jsonl", store_path=store_path(config),
        portal=str(body.get("portal") or ""), host=str(body.get("host") or ""),
    )
    return {**result, "keys": key_catalogue()}


def store_path(config) -> Path:
    """out/form_maps.json: page labels (scrubbed) and key names only, never a value of the person."""
    return Path(config.output_dir) / "form_maps.json"


def answer_correction(config, body: Mapping[str, object]) -> dict[str, object]:
    """/api/form-map-correct: the person's mapping of one field from the panel ("ask" leaves it with them)."""
    if not getattr(config, "form_agent", False) or not getattr(config, "extended_form_filling", False):
        return {"saved": False, "reason": "form_agent is off"}
    identity = _clip(body.get("identity"), LIMITS["identity"])
    key = str(body.get("key") or "")
    kind = str(body.get("type") or "")
    if not identity or kind not in TYPES:
        return {"saved": False, "reason": "not a field of the form agent"}
    if key != ASK and kind not in KEYS.get(key, ()):
        return {"saved": False, "reason": f"{key or 'this key'} does not fit a {kind} field"}
    values = personal_values(_extension_data(config).get("profile"), (_extension_data(config).get("form") or {}).get("cv"))
    place = portal_key(body.get("portal"), body.get("host"))
    store = load_store(store_path(config))
    correct(store, place, identity, key, scrub(_clip(body.get("label"), LIMITS["label"]), values))
    save_store(store_path(config), store)
    return {"saved": True, "key": key, "identity": identity, "portal": place}
