"""Strengthen my profile (Track B, Farzad's decision 2026-12-12): what the ads ask for that her files do not answer.

  python tools/profile_questions.py collect [--folder .] [--top 12]
      Reads keywords.json of every package (requirements marked "missing"), the questions in "Open points.md"
      (written there by writer B) and her facts; merges duplicates, leaves out what her facts already cover or
      what she answered before, ranks by how many ads ask (required first) and writes the top questions to
      "Job App Docs/profile_questions.yaml" and, readable, to "Profile questions.md" in her folder.
  python tools/profile_questions.py answer Q03 yes --station <station id> --statement "<German sentence>"
      Her yes: a confirmed fact of that station in Job App Docs/nachweise.yaml (source: her answer, with the date),
      used as experience from then on.
  python tools/profile_questions.py answer Q05 no
      Her no: stored in Job App Docs/profile_answers.yaml, never asked again; the letter writer writes it only as
      something she wants to learn.

No model is used. Nothing is written as her fact without her yes and her own detail.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

import yaml

ANSWERS = "profile_answers.yaml"
QUESTIONS = "profile_questions.yaml"
READABLE = "Profile questions.md"
# The same topic in other words (ads and Claude's questions use both): a word stem, and the name shown to her.
TOPICS = {
    "angebot": (r"angebot|offer|quotation", "Angebote erstellen"),
    "auftrag": (r"auftrag|auftraeg|order", "Aufträge erfassen und abwickeln"),
    "reklamation": (r"reklamation|complaint", "Reklamationen bearbeiten"),
    "erp": (r"\berp\b|warenwirtschaft", "ERP-System"),
    "sap": (r"\bsap\b", "SAP"),
    "telefon": (r"telefon|phone", "Kundenkontakt per Telefon und E-Mail"),
    "messe": (r"\bmesse|trade fair", "Messen"),
    "akquise": (r"akquise|neukunden|acquisition", "Neukundengewinnung"),
    "rechnung": (r"rechnung|faktur|invoice", "Rechnungen und Fakturierung"),
    "zoll": (r"\bzoll|customs", "Zoll- und Speditionsabwicklung"),
    "logistik": (r"logistik|spedition|versand|liefer|shipping", "Logistik und Lieferungen"),
    "dokument": (r"dokumentenmanagement|ablage", "Dokumentenmanagement"),
}
DETAIL = {
    "task": "Wie haben Sie das gemacht, und für wen?",
    "tool": "Wofür und wie lange haben Sie es benutzt?",
    "skill": "Wobei haben Sie das gezeigt?",
    "language": "Auf welchem Niveau, und haben Sie einen Nachweis?",
    "degree": "Welcher Abschluss, wo und wann?",
}


def _plain(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").casefold().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue")
                  .replace("ß", "ss")).strip(" .?!,;:")


def _norm(term: str) -> str:
    text = _plain(term)
    for key, (pattern, _) in TOPICS.items():
        if re.search(pattern, text):
            return key
    return re.sub(r"(ungen|en|e|n|s)$", "", text) if len(text) > 5 else text


def _yaml(path: Path) -> dict:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        return {}


def _keywords(folder: Path) -> list[tuple[str, dict]]:
    """(package id, requirement) for every requirement marked missing in the current letter of each package."""
    found = []
    for package in sorted((folder / "out" / "applications").glob("*/application.json")):
        try:
            manifest = json.loads(package.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if manifest.get("submission_status") in {"skipped", "expired"}:
            continue
        runs = sorted((package.parent / "writer_runs").glob("run_*/done.json"))
        candidates = [path.parent / "keywords.json" for path in runs[-1:]] + [package.parent / "writer_out" / "keywords.json"]
        source = next((path for path in candidates if path.is_file()), None)
        if source is None:
            continue
        try:
            data = json.loads(source.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        for item in data.get("requirements") or []:
            if str(item.get("status") or "").casefold() == "missing" and str(item.get("term") or "").strip():
                found.append((str(manifest.get("application_id") or package.parent.name), item))
    return found


def _open_points(folder: Path) -> list[tuple[str, str]]:
    """(job, question) from the "Questions from Claude's letters" part of Open points.md."""
    try:
        text = (folder / "Open points.md").read_text(encoding="utf-8")
    except OSError:
        return []
    part = text.split("## Questions from Claude's letters", 1)[-1] if "## Questions from Claude's letters" in text else ""
    found = []
    for line in part.splitlines():
        match = re.match(r"- \d{4}-\d{2}-\d{2} \((.*?)\): (.+)", line.strip())
        if match:
            found.append((match.group(1), match.group(2)))
    return found


def _covered(facts: dict, answers: dict) -> set[str]:
    """Topics her confirmed facts already show, and topics she answered."""
    covered = set()
    for entry in facts.get("entries") or []:
        if not entry.get("confirmed"):
            continue
        text = " ".join([str(entry.get("statement") or ""), *map(str, entry.get("tools") or [])])
        for word in re.findall(r"[A-Za-zÄÖÜäöüß][\w\-/]+", text):
            covered.add(_norm(word))
        for key, (pattern, _) in TOPICS.items():
            if re.search(pattern, _plain(text)):
                covered.add(key)
    for item in answers.get("answers") or []:
        covered.add(str(item.get("topic") or ""))
    return covered


def collect(folder: Path, top: int = 12) -> list[dict]:
    docs = folder / "Job App Docs"
    facts, answers = _yaml(docs / "nachweise.yaml"), _yaml(docs / ANSWERS)
    covered = _covered(facts, answers)
    topics: dict[str, dict] = {}
    for package, item in _keywords(folder):
        topic = _norm(item["term"])
        if not topic or topic in covered:
            continue
        entry = topics.setdefault(topic, {"topic": topic, "terms": [], "kind": str(item.get("kind") or "task"),
                                          "ads": set(), "required": 0, "from_questions": []})
        if item["term"] not in entry["terms"]:
            entry["terms"].append(item["term"])
        if package not in entry["ads"]:
            entry["ads"].add(package)
            entry["required"] += int(bool(item.get("must")))
    for job, question in _open_points(folder):
        topic = next((key for key, (pattern, _) in TOPICS.items() if re.search(pattern, _plain(question))), "")
        if not topic or topic in covered:
            continue
        entry = topics.setdefault(topic, {"topic": topic, "terms": [], "kind": "task", "ads": set(), "required": 0,
                                          "from_questions": []})
        entry["from_questions"].append(question)
        entry["ads"].add("question:" + job)
    ranked = sorted(topics.values(), key=lambda item: (-len(item["ads"]), -item["required"], item["topic"]))[:top]
    questions = []
    for number, item in enumerate(ranked, 1):
        term = TOPICS[item["topic"]][1] if item["topic"] in TOPICS else (item["terms"][0] if item["terms"] else item["topic"])
        kind = item["kind"] if item["kind"] in DETAIL else "skill"
        if item["topic"] in {"sap", "erp"}:
            kind = "tool"
        ask = {"tool": f"Haben Sie mit {term} gearbeitet?",
               "language": f"Sprechen Sie {term}?",
               "degree": f"Haben Sie diesen Abschluss: \u201e{term}\u201c?",
               "skill": f"Trifft \u201e{term}\u201c auf Sie zu?"}.get(
                   kind, f"Gehörte \u201e{term}\u201c in einer Ihrer Stellen zu Ihren Aufgaben?")
        questions.append({"id": f"Q{number:02d}", "topic": item["topic"], "terms": item["terms"], "kind": kind,
                          "ads": len(item["ads"]), "required_in": item["required"], "question": ask,
                          "detail": DETAIL[kind], "status": "open"})
    return questions


def write(folder: Path, questions: list[dict]) -> tuple[Path, Path]:
    docs = folder / "Job App Docs"
    machine = docs / QUESTIONS
    machine.write_text(yaml.safe_dump({"created": date.today().isoformat(), "questions": questions},
                                      allow_unicode=True, sort_keys=False), encoding="utf-8")
    lines = ["# Profile questions (Strengthen my profile)", "",
             f"Made {date.today().isoformat()} from the ads of her packages. Ask one at a time in her setup chat. "
             "A yes needs one detail and the station (which job); it becomes a confirmed fact. A no is stored and "
             "never asked again.", ""]
    for item in questions:
        lines += [f"{item['id']}. {item['question']} {item['detail']}",
                  f"   (asked by {item['ads']} ad(s), required in {item['required_in']}; words in the ads: "
                  f"{', '.join(item['terms'][:4])})", ""]
    lines += ["Store the answers with:", "",
              '    python tools/profile_questions.py answer Q01 yes --station <station id> --statement "<Satz>"',
              "    python tools/profile_questions.py answer Q02 no", ""]
    readable = folder / READABLE
    readable.write_text("\n".join(lines), encoding="utf-8")
    return machine, readable


def answer(folder: Path, qid: str, choice: str, station: str = "", statement: str = "", today: str = "") -> dict:
    docs = folder / "Job App Docs"
    today = today or date.today().isoformat()
    questions = _yaml(docs / QUESTIONS).get("questions") or []
    question = next((item for item in questions if item["id"] == qid), None)
    if question is None:
        raise SystemExit(f"No question {qid} in {docs / QUESTIONS}")
    answers = _yaml(docs / ANSWERS) or {}
    answers.setdefault("answers", [])
    record = {"topic": question["topic"], "terms": question["terms"], "answer": choice, "date": today}
    if choice == "yes":
        cv = _yaml(docs / "lebenslauf_daten.yaml")
        stations = {str(item.get("id")) for key in ("experience", "stations", "work", "education")
                    for item in (cv.get(key) or []) if isinstance(item, dict)}
        if not station or (stations and station not in stations):
            raise SystemExit(f"--station must be one of her stations: {', '.join(sorted(stations))}")
        if not statement.strip():
            raise SystemExit("--statement: her detail as one formal German sentence")
        facts_path = docs / "nachweise.yaml"
        facts = _yaml(facts_path)
        used = {str(entry.get("id")) for entry in facts.get("entries") or []}
        fact_id = next(f"P{n:02d}" for n in range(1, 100) if f"P{n:02d}" not in used)
        entry = {"id": fact_id, "station": station, "statement": statement.strip(), "tier": "T1",
                 "source": f"Auskunft der Person (Profilinterview, her answer), {today}", "confirmed": today,
                 "confirmed_in": "profile interview"}
        if question["kind"] == "tool":
            entry["tools"] = [question["terms"][0]]
        text = facts_path.read_text(encoding="utf-8")
        block = yaml.safe_dump([entry], allow_unicode=True, sort_keys=False, width=1000)
        addition = "".join("  " + line + "\n" for line in block.splitlines())
        updated = text.rstrip("\n") + "\n" + addition
        check = yaml.safe_load(updated) or {}
        if not any(item.get("id") == fact_id for item in check.get("entries") or []):
            raise SystemExit("nachweise.yaml does not end with its entries list; add the fact by hand")
        facts_path.write_text(updated, encoding="utf-8")
        record["fact"] = fact_id
    answers["answers"].append(record)
    (docs / ANSWERS).write_text(yaml.safe_dump(answers, allow_unicode=True, sort_keys=False), encoding="utf-8")
    question["status"] = choice
    (docs / QUESTIONS).write_text(yaml.safe_dump({"created": _yaml(docs / QUESTIONS).get("created"), "questions": questions},
                                                allow_unicode=True, sort_keys=False), encoding="utf-8")
    return record


def add(folder: Path, text: str, topic: str = "", detail: str = "") -> dict:
    """One question written by hand (for example from a letter where one fact had two wordings); asked like the
    others, its answer stored the same way. The question's text stays in her files only."""
    docs = folder / "Job App Docs"
    data = _yaml(docs / QUESTIONS) or {}
    questions = data.get("questions") or []
    if any(item.get("question") == text for item in questions):
        return next(item for item in questions if item.get("question") == text)
    used = {item.get("id") for item in questions}
    qid = next(f"Q{n:02d}" for n in range(1, 100) if f"Q{n:02d}" not in used)
    item = {"id": qid, "topic": topic or "own", "terms": [topic] if topic else [], "kind": "task", "ads": 0,
            "required_in": 0, "question": text.strip(), "detail": detail or DETAIL["task"], "status": "open"}
    questions.append(item)
    data["questions"] = questions
    data.setdefault("created", date.today().isoformat())
    (docs / QUESTIONS).write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    write(folder, questions)
    return item


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("collect")
    one.add_argument("--folder", default=".")
    one.add_argument("--top", type=int, default=12)
    two = sub.add_parser("answer")
    two.add_argument("id")
    two.add_argument("choice", help="yes, used, basic, no, unknown, or one of the question's options")
    two.add_argument("--folder", default=".")
    two.add_argument("--station", default="")
    two.add_argument("--statement", default="")
    four = sub.add_parser("propose", help="profile enrichment (HQ 14 Dec): likely tasks, tools and results")
    four.add_argument("--folder", default=".")
    five = sub.add_parser("market", help="skills the market asks for: refresh the list, ask new terms, tracker sheet")
    five.add_argument("--folder", default=".")
    six = sub.add_parser("explain", help="her later explanation of how she had a term (setup chat)")
    six.add_argument("term")
    six.add_argument("how", choices=["used", "basic", "no"])
    six.add_argument("--station", default="")
    six.add_argument("--statement", default="")
    six.add_argument("--folder", default=".")
    three = sub.add_parser("add")
    three.add_argument("question")
    three.add_argument("--topic", default="")
    three.add_argument("--detail", default="")
    three.add_argument("--folder", default=".")
    args = parser.parse_args(argv)
    folder = Path(args.folder).resolve()
    if args.command == "add":
        print(json.dumps(add(folder, args.question, args.topic, args.detail), ensure_ascii=False))
        return 0
    if args.command == "propose":
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from jobfilter import enrichment
        proposals = enrichment.propose(folder)
        machine, readable = enrichment.write(folder, proposals)
        print(f"{len(proposals)} new question(s): {readable}")
        return 0
    if args.command in {"market", "explain"}:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from jobfilter import marketskills
        from jobfilter.config import Config
        if args.command == "market":
            try:
                config = Config.load(folder / "config.yaml")
            except Exception:  # noqa: BLE001 - without a config the default folders are used
                config = None
            print(json.dumps(marketskills.after_run(folder, config), ensure_ascii=False))
        else:
            print(json.dumps(marketskills.explain(folder, args.term, args.how, args.station, args.statement),
                             ensure_ascii=False))
        return 0
    if args.command == "answer" and args.id.startswith("P"):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from jobfilter import enrichment
        print(json.dumps(enrichment.answer(folder, args.id, args.choice, args.station, args.statement), ensure_ascii=False))
        return 0
    if args.command == "collect":
        questions = collect(folder, args.top)
        machine, readable = write(folder, questions)
        print(f"{len(questions)} question(s): {readable}")
        return 0
    record = answer(folder, args.id, args.choice, args.station, args.statement)
    print(json.dumps(record, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
