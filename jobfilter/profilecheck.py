"""Facts the documents need that her profile does not have yet (HQ 13 Dec late, 4b and 4f). No model.

- The salary expectation: when an ad asks for it and she has stored none, the letter would carry the field
  [Gehaltsvorstellung] and wait for her. So the question is put once into "Profile questions.md" and
  profile_questions.yaml (id S01); her answer goes into bewerberprofil.yaml (salary) and antworten.yaml.
- A LinkedIn address that looks cut off (ending in "-") goes onto "Open points.md" once as a question for her.

``check(config)`` runs at the start of every daily run and in setup; it only adds what is missing."""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import yaml

SALARY_ID = "S01"
SALARY_QUESTION = ("Welche Gehaltsvorstellung (Jahresbrutto in Euro) sollen Ihre Bewerbungen nennen, wenn eine "
                   "Anzeige danach fragt?")
LINKEDIN_POINT = "**LinkedIn address looks cut off**"


def _yaml(path: Path) -> dict[str, Any]:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


def salary_confirmed(docs: Path) -> bool:
    """Missing or unreadable confirmation leaves the salary private."""
    answers = _yaml(docs / "profile_answers.yaml").get("answers")
    return isinstance(answers, list) and any(
        isinstance(item, dict) and item.get("topic") == "salary" and item.get("answer") == "yes"
        for item in answers
    )


def salary_known(docs: Path, profile: dict[str, Any]) -> bool:
    if str(profile.get("salary") or "").strip():
        return True
    answers = (_yaml(docs / "antworten.yaml").get("facts") or {}).get("salary") or {}
    return bool(str((answers or {}).get("de") or "").strip()) if isinstance(answers, dict) else False


def ask_salary(docs: Path, root: Path) -> bool:
    """Put the salary question into profile_questions.yaml and Profile questions.md once. True when added."""
    path = docs / "profile_questions.yaml"
    data = _yaml(path) or {"created": date.today().isoformat(), "questions": []}
    questions = data.setdefault("questions", [])
    if any(str(item.get("id")) == SALARY_ID for item in questions if isinstance(item, dict)):
        return False
    questions.insert(0, {"id": SALARY_ID, "topic": "salary", "terms": ["Gehaltsvorstellung"], "kind": "fact",
                         "ads": 0, "required_in": 0, "question": SALARY_QUESTION,
                         "detail": "Eine Zahl oder eine Spanne, z. B. 48.000 Euro; sie wird nur genannt, wenn eine "
                                   "Anzeige danach fragt.", "status": "open"})
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    markdown = root / "Profile questions.md"
    text = markdown.read_text(encoding="utf-8") if markdown.is_file() else "# Profile questions (Strengthen my profile)\n"
    if f"{SALARY_ID}." not in text:
        line = (f"\n{SALARY_ID}. {SALARY_QUESTION}\n   (asked once: ads that ask for a salary expectation otherwise "
                "wait for her with [Gehaltsvorstellung]; store the answer as salary in bewerberprofil.yaml and "
                "antworten.yaml)\n")
        marker = "\nQ01."
        text = text.replace(marker, line + marker, 1) if marker in text else text.rstrip() + "\n" + line
        markdown.write_text(text, encoding="utf-8")
    return True


def linkedin_point(root: Path, linkedin: str) -> bool:
    """A LinkedIn address ending in "-" goes onto Open points.md once. True when added."""
    value = str(linkedin or "").strip().rstrip("/")
    if not value or not value.endswith("-"):
        return False
    path = root / "Open points.md"
    text = path.read_text(encoding="utf-8") if path.is_file() else "# Open points\n"
    if LINKEDIN_POINT in text:
        return False
    entry = (f"\n- {LINKEDIN_POINT} ({date.today().isoformat()}): her profile has `{linkedin}`, which ends in \"-\". "
             "Question for her: is this the full address of her LinkedIn profile? If not, the right one goes into "
             "bewerberprofil.yaml (linkedin); until then the CV and the forms use it as it is.\n")
    path.write_text(text.rstrip("\n") + "\n" + entry, encoding="utf-8")
    return True


def check(config) -> list[str]:
    """What was added (plain lines for the run's log)."""
    docs = Path(config.job_documents_dir)
    root = docs.resolve().parent
    profile = _yaml(Path(config.applicant_profile_path))
    added = []
    if not salary_known(docs, profile) and ask_salary(docs, root):
        added.append("salary question added to Profile questions.md")
    if linkedin_point(root, str(profile.get("linkedin") or "")):
        added.append("LinkedIn question added to Open points.md")
    return added
