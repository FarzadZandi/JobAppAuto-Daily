"""No answer is lost: the answers of one sent application, listed for the person to keep (Tracker and Answers chat).

While a form is open the extension reports what is in each field (``learning.ObservationStore``) and the app keeps
every question that went to Claude with Claude's own answer (inserted, rejected by the check, a suggestion, a panel
chat answer). When the person marks the application as sent (setting ``answer_review``), ``build_items`` turns that
into one list: question, answer, where it came from. Nothing goes into the answer bank on its own: on the Answer bank
page the person saves an item as it is, edits and saves it, or drops it (``ReviewStore``). A saved answer becomes a
learned answer of the bank (or the bank's fact for a fact question) and fills the same or a similar question on a
later form before Claude is asked (``answerbank.resolve_question`` and ``learning.match_learned``).

Never collected, stored or reused: consent, marketing, data retention, gender, diversity, disability, health,
passwords, ID and bank numbers, fields about another person (``learning.never_collected``). A value the app filled
from the profile, the answer bank or the experience bank and the person left as it was is already kept there and is
not listed again. An answer that names the employer, a question about this employer or its offices is saved for this
employer only.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Mapping, Sequence

from .learning import (
    EMPLOYER_CHOICE, ID_KEYS, detect_scope, fold, kind_group_of, never_collected, remember,
)

MAX_APPLICATIONS = 100
# Who filled a value first: the app's own sources keep the value where it came from.
APP_SOURCES = {"profile", "learned", "answer bank", "saved", "experience bank", "cv"}
SOURCE_NAMES = {
    "profile": "your profile", "learned": "a learned answer", "answer bank": "the answer bank", "saved": "the answer bank",
    "experience bank": "the experience bank", "cv": "the CV data", "Claude": "Claude", "claude": "Claude",
}
CLAUDE_ALONE = {
    "inserted": "Claude, not in the form at the end", "rejected": "Claude, rejected by the check",
    "suggested": "Claude, suggestion", "chat": "Claude chat",
}
DATE_PART = re.compile(r"^(.*\S)\s+\((Tag|Monat|Jahr|Day|Month|Year|TT|MM|JJJJ|YYYY)\)$", re.I)
PART_ORDER = {"tag": 0, "day": 0, "tt": 0, "monat": 1, "month": 1, "mm": 1, "jahr": 2, "year": 2, "jjjj": 2, "yyyy": 2}


def _one_line(value: object) -> str:
    return " ".join(str(value or "").split())


def _same(left: object, right: object) -> bool:
    return fold(_one_line(left)) == fold(_one_line(right))


def _value(record: Mapping[str, object]) -> str:
    raw = str(record.get("value") or "")
    return raw.strip() if record.get("kind") == "textarea" else _one_line(raw)


def _merge_date_parts(fields: Sequence[Mapping[str, object]]) -> list[dict[str, object]]:
    """A date of three dropdowns or fields ("... (Tag)", "... (Monat)", "... (Jahr)") is one answer."""
    groups: dict[tuple[str, str], list[Mapping[str, object]]] = {}
    out: list[dict[str, object]] = []
    for field in fields:
        match = DATE_PART.match(str(field.get("label") or ""))
        if match:
            groups.setdefault((str(field.get("page") or ""), match.group(1)), []).append(field)
        else:
            out.append(dict(field))
    for (page, question), parts in groups.items():
        parts = sorted(parts, key=lambda item: PART_ORDER.get(DATE_PART.match(str(item["label"])).group(2).casefold(), 3))
        values = [_value(item) for item in parts]
        firsts = [_one_line(item.get("first_value")) for item in parts]
        day, month, year = (values + ["", "", ""])[:3] if len(values) == 3 else ("", "", "")
        if len(values) == 3 and all(values):
            joined = f"{day}.{month}.{year}" if month.isdigit() else f"{day}. {month} {year}"
        else:
            joined = " ".join(value for value in values if value)
        out.append({
            "label": question, "kind": "text", "key": "", "page": page, "options": [], "value": joined,
            "first_value": " ".join(value for value in firsts if value), "first_source": str(parts[0].get("first_source") or ""),
        })
    return out


def suggested_scope(question: str, answer: str, employer: str, title: str = "", key: str = "", kind: str = "") -> str:
    """This employer only for an answer that names the employer (or the job title), a question that names it or is
    about it ("Warum ... bei uns?"), and a choice of office, location or team; else any employer."""
    from .answerbank import classify_question
    if key == "preferred_location" or (kind in {"select", "radio"} and EMPLOYER_CHOICE.search(question)):
        return "this employer only"
    if detect_scope(answer, employer, title) == "this employer only" or detect_scope(question, employer) == "this employer only":
        return "this employer only"
    if classify_question(question).get("employer_specific"):
        return "this employer only"
    return "any employer"


def _item_id(question: str, page: str, source: str) -> str:
    return hashlib.sha1(f"{fold(question)}\u0000{page}\u0000{source}".encode("utf-8")).hexdigest()[:12]


def build_items(
    package: Mapping[str, object], *, employer: str = "", title: str = "", profile: Mapping[str, object] | None = None,
) -> list[dict[str, object]]:
    """The review list of one application from what was kept while its form was open."""
    from .answerbank import classify_question
    profile = profile or {}
    produced = {str(label): dict(value) for label, value in dict(package.get("produced") or {}).items() if isinstance(value, Mapping)}
    items: list[dict[str, object]] = []
    for field in _merge_date_parts(list(dict(package.get("fields") or {}).values())):
        label = str(field.get("label") or "").strip()
        kind = str(field.get("kind") or "text")
        key = str(field.get("key") or "")
        if not label or never_collected(label, key):
            continue
        value = _value(field)
        first = str(field.get("first_value") or "").strip()
        first_source = str(field.get("first_source") or ("user" if first else ""))
        if kind == "checkbox":
            single = value in {"Ja", "Nein"} and not field.get("options")
            if (single and value == "Nein" and first in {"", "Nein"}) or (not single and not value and not first):
                continue  # never ticked: no answer
        elif not value:
            continue
        if _same(value, first) and first_source in APP_SOURCES:
            continue  # filled from the profile or a bank and left as it was: kept there already
        if key in ID_KEYS and profile.get(key) and _same(profile.get(key), value):
            continue  # the profile's own value
        made = produced.get(" ".join(fold(label).split()), {})
        was = ""
        if first and first_source not in {"user", ""} and not _same(first, value):
            source = f"changed by you (from {SOURCE_NAMES.get(first_source, first_source)})"
            was = first
        elif made and _same(made.get("value"), value):
            made_source = str(made.get("source") or "Claude")
            if made_source in APP_SOURCES:
                continue
            source = "Claude, inserted"
        elif first_source in {"Claude", "claude"} and _same(first, value):
            source = "Claude, inserted"
        else:
            source = "typed by you"
        items.append({
            "question": label[:300], "answer": value[:2000], "kind": kind, "key": key, "page": str(field.get("page") or "")[:300],
            "options": [str(option)[:200] for option in list(field.get("options") or [])[:60]], "source": source,
            **({"was": was[:2000]} if was else {}),
        })
    for asked in list(package.get("claude") or []):
        question = str(asked.get("question") or "").strip()
        answer = str(asked.get("answer") or "").strip()
        status = str(asked.get("status") or "inserted")
        if not question or never_collected(question, asked.get("key")):
            continue
        match = next((item for item in items if _same(item["question"], question)), None)
        if match is None and status == "chat" and answer:
            match = next((item for item in items if _same(item["answer"], answer)), None)
        if match is not None and not match.get("claude_answer"):
            match["claude_answer"] = answer[:2000]
            match["claude_status"] = status
            if asked.get("reasons"):
                match["reasons"] = [str(reason) for reason in asked["reasons"]][:5]
            if status == "chat":
                match["claude_question"] = question[:300]
                if _same(match["answer"], answer):
                    match["source"] = "Claude chat, pasted by you"
            elif _same(match["answer"], answer):
                match["source"] = "Claude, inserted"
            elif match["source"].startswith("typed by you"):
                match["source"] = "typed by you (Claude's answer below)" if status != "rejected" \
                    else "typed by you (Claude's answer was rejected)"
            continue
        items.append({
            "question": question[:300], "answer": answer[:2000], "kind": str(asked.get("kind") or "textarea"), "key": "",
            "page": "", "options": [], "source": CLAUDE_ALONE.get(status, "Claude"), "claude_answer": answer[:2000],
            "claude_status": status, **({"claude_question": question[:300]} if status == "chat" else {}),
            **({"reasons": [str(reason) for reason in asked["reasons"]][:5]} if asked.get("reasons") else {}),
        })
    for item in items:
        item["id"] = _item_id(str(item["question"]), str(item["page"]), str(item.get("claude_status") or ""))
        item["scope"] = suggested_scope(str(item["question"]), str(item["answer"]), employer, title, str(item.get("key") or ""),
                                        str(item.get("kind") or ""))
        classified = classify_question(item["question"])
        if item["kind"] in {"text", "textarea"} and classified.get("kind") == "fact" and len(classified.get("fact_keys") or []) == 1:
            item["fact"] = str(classified["fact_keys"][0])
    return items


class ReviewStore:
    """The review lists of sent applications (``out/applications/answer_review.json``)."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def load(self) -> list[dict[str, object]]:
        try:
            from .safeio import read_text
            value = json.loads(read_text(self.path))
        except (OSError, ValueError):
            return []
        return [dict(item) for item in (value.get("applications") if isinstance(value, dict) else []) or [] if isinstance(item, dict)]

    def _save(self, applications: Sequence[Mapping[str, object]]) -> None:
        from .safeio import atomic_write_json
        kept = [dict(item) for item in applications if item.get("items")][-MAX_APPLICATIONS:]
        atomic_write_json(self.path, {"applications": kept}, indent=1)

    def add(self, application_id: str, items: Sequence[Mapping[str, object]], *, employer: str = "", title: str = "") -> int:
        applications = [item for item in self.load() if item.get("id") != application_id]
        if items:
            applications.append({
                "id": application_id, "employer": employer[:200], "title": title[:300],
                "sent_at": datetime.now().isoformat(timespec="seconds"), "items": [dict(item) for item in items],
            })
        self._save(applications)
        return len(items)

    def items(self) -> list[dict[str, object]]:
        """Every item still to check, newest application first, with its application's id, employer and title."""
        out = []
        for application in reversed(self.load()):
            for item in application.get("items") or []:
                out.append({**item, "application": application.get("id"), "employer": application.get("employer", ""),
                            "title": application.get("title", ""), "sent_at": application.get("sent_at", "")})
        return out

    def _take(self, application_id: str, item_id: str) -> tuple[dict[str, object], dict[str, object]]:
        applications = self.load()
        for application in applications:
            if application.get("id") != application_id:
                continue
            for item in list(application.get("items") or []):
                if item.get("id") == item_id:
                    application["items"].remove(item)
                    self._save(applications)
                    return application, item
        raise ValueError("This answer is no longer in the list.")

    def drop(self, application_id: str, item_id: str) -> None:
        self._take(application_id, item_id)

    def save(self, bank_path: str | Path, application_id: str, item_id: str, *, answer: str | None = None,
             scope: str | None = None, today: object = None) -> dict[str, object]:
        """Save one item into the answer bank (as it is, or with the person's edited answer), then take it off the list."""
        from .answerbank import load_bank, question_language, text_language, write_bank
        current = next((item for item in self.items() if item.get("application") == application_id and item.get("id") == item_id), None)
        if current is None:
            raise ValueError("This answer is no longer in the list.")
        question = str(current.get("question") or "")
        if never_collected(question, current.get("key")):
            raise ValueError("Consent, marketing, gender, diversity, disability, health, ID and bank numbers and answers "
                             "about another person are never saved.")
        text = str(current.get("answer") or "") if answer is None else str(answer)
        text = text.strip() if current.get("kind") == "textarea" else _one_line(text)
        if not text:
            raise ValueError("Write the answer first, or drop it.")
        chosen_scope = scope or str(current.get("scope") or "any employer")
        edited = not _same(text, current.get("answer"))
        group = kind_group_of(current.get("kind"))
        language = (text_language(text) or question_language(question)) if group == "text" else ""
        bank = load_bank(bank_path)
        if current.get("fact") and group == "text":
            facts = bank.setdefault("facts", {})
            facts.setdefault(str(current["fact"]), {"de": "", "en": ""})[language or "de"] = text[:600]
            outcome = "fact"
        else:
            from_person = edited or str(current.get("source") or "").startswith(("typed", "changed"))
            outcome = remember(
                bank, label=question, value=text, kind=str(current.get("kind") or "text"), options=list(current.get("options") or []),
                source="user" if from_person else "claude", edited=edited, employer=str(current.get("employer") or ""),
                package_id=application_id, scope=chosen_scope, language=language, today=today,
            )
            if current.get("claude_question") and not _same(current["claude_question"], question):
                entry = next(item for item in bank["learned"] if item.get("answer") == text[:2000] and item.get("question"))
                if current["claude_question"] not in entry.get("labels", []):
                    entry.setdefault("labels", []).append(str(current["claude_question"])[:300])
        write_bank(bank_path, bank)
        self._take(application_id, item_id)
        return {"saved": outcome, "question": question, "answer": text, "scope": chosen_scope}
