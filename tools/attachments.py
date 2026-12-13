"""Attachments: what each file and page range in Job App Docs/Attachements is (guide stage 1, step 7).

classify  reads every file page by page and writes Job App Docs/anlagen.yaml: one entry per document with its pages,
          category, kind, title, issuer, date and language. Entries of files that did not change keep the person's
          decisions; changed and new files are read again.
set       records the person's decision for exactly these pages (a page the rules left unclear, a wrong entry, or
          whether an ID or residence document may go into a form field that explicitly asks for it).
confirm   the person said the list is right: every decided entry gets today's date. Only confirmed entries are sent.
check     OK when every file is indexed and unchanged, every page has one entry, nothing is unclear or unconfirmed.
types     (attachment types, 2026-12-13) reads Job App Docs/Anlagen: per fixed type found (pages, size), missing or
          placeholder; Weitere/ files with their type and label. Writes the list into anlagen.yaml (unconfirmed).
type      the type and label of one file of Anlagen/Weitere (--file, --as zeugnisse|arbeitszeugnisse|zertifikate|weitere,
          --label "what an employer sees").
confirm-types  the person confirmed the list once: every type gets today's date.
text      (guide stage 2) writes the text of every confirmed document except ID, residence and skipped ones, one
          Markdown file per document with the source to cite, and _overview.md with what was left out and why.

Categories (the same for everyone): certificates = Zeugnisse und Zertifikate, references = Arbeitszeugnisse,
other = Weitere Unterlagen, id = Ausweis und Aufenthaltstitel (restricted), cv and letter (never sent as attachments),
skip (not sent). ID and residence documents keep no text, issuer or date and are never read for facts.

Usage:
  python3 tools/attachments.py classify "Job App Docs"
  python3 tools/attachments.py set "Job App Docs" --file NAME --pages 3-4 --category references [--kind reference]
          [--title TEXT] [--issuer TEXT] [--date YYYY-MM-DD] [--language de] [--upload yes|no]
  python3 tools/attachments.py confirm "Job App Docs" [--file NAME] [--pages 3-4]
  python3 tools/attachments.py check "Job App Docs"
  python3 tools/attachments.py text "Job App Docs" --out workspace/sources/anlagen
  python3 tools/attachments.py types "Job App Docs"
  python3 tools/attachments.py type "Job App Docs" --file Fuehrerschein.pdf --as weitere --label "Führerschein Klasse B"
  python3 tools/attachments.py confirm-types "Job App Docs"
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jobfilter import attachments as at  # noqa: E402
from jobfilter import attachtypes as types  # noqa: E402

try:  # German names and umlauts in the output on every system
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
except (AttributeError, ValueError):
    pass


def _index_file(args: argparse.Namespace) -> Path:
    return Path(args.index) if args.index else at.index_path(args.docs)


def _open_points(index: dict, status: at.IndexStatus) -> list[str]:
    points = []
    for entry in index.get("documents") or []:
        where = at.label(entry)
        if entry.get("category") == "unclear":
            points.append(f"{where}: {entry.get('note') or 'unclear'}")
        elif entry.get("category") == at.RESTRICTED and not entry.get("confirmed"):
            points.append(f"{where}: ID or residence document ({entry.get('title') or 'kind unknown'}). Ask whether the app "
                          "may attach it to a form field that explicitly asks for this document; record --kind and --upload "
                          "yes or no with set")
        elif entry.get("note") and not entry.get("confirmed"):
            points.append(f"{where}: {entry.get('note')}")
    waiting = [item for item in status.unconfirmed]
    if waiting:
        points.append(f"{len(waiting)} entr{'y' if len(waiting) == 1 else 'ies'} decided by the rules wait for the person's "
                      "confirmation: show the list, then run confirm")
    return points


def cmd_classify(args: argparse.Namespace) -> int:
    path = _index_file(args)
    previous = None
    if path.is_file():
        try:
            previous = at.load_index(path)
        except at.AttachmentError as error:
            print(f"The old index cannot be read and is replaced: {error}")
    try:
        index, report = at.classify_folder(args.docs, previous)
    except at.AttachmentError as error:
        print(f"Problem: {error}")
        return 1
    at.save_index(path, index)
    status = at.index_status(index, args.docs)
    print(f"Read: {len(report.read)} file(s); unchanged, kept as decided: {len(report.kept)}; removed: {len(report.removed)}")
    print(f"Index: {path} ({len(index['files'])} file(s), {len(index['documents'])} document(s))")
    for entry in index["documents"]:
        print("  " + at.describe(entry))
    for problem in report.problems:
        print(f"  not indexed: {problem}")
    points = _open_points(index, status)
    if points:
        print("Open points for the person:")
        for point in points:
            print(f"  - {point}")
    return 0


def _yes_no(value: str | None) -> bool | None:
    if value is None:
        return None
    if value.casefold() in {"yes", "ja", "true", "1"}:
        return True
    if value.casefold() in {"no", "nein", "false", "0"}:
        return False
    raise at.AttachmentError(f"--upload {value!r}: write yes or no")


def cmd_set(args: argparse.Namespace) -> int:
    path = _index_file(args)
    try:
        index = at.load_index(path)
        entry = at.set_document(index, args.file, args.pages, category=args.category, kind=args.kind or "",
                                title=args.title, issuer=args.issuer, date_text=args.date, language=args.language,
                                upload=_yes_no(args.upload))
    except at.AttachmentError as error:
        print(f"Problem: {error}")
        return 1
    at.save_index(path, index)
    print("Recorded: " + at.describe(entry))
    return 0


def cmd_confirm(args: argparse.Namespace) -> int:
    path = _index_file(args)
    try:
        index = at.load_index(path)
        count = at.confirm_documents(index, args.file or "", args.pages or "")
    except at.AttachmentError as error:
        print(f"Problem: {error}")
        return 1
    at.save_index(path, index)
    status = at.index_status(index, args.docs, fingerprints=False)
    print(f"Confirmed: {count} entr{'y' if count == 1 else 'ies'}" + (f"; still unclear: {', '.join(status.unclear)}" if status.unclear else ""))
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    path = _index_file(args)
    try:
        index = at.load_index(path)
    except at.AttachmentError as error:
        print(f"Problems:\n  - {error}")
        return 1
    status = at.index_status(index, args.docs)
    if status.ok:
        print(f"OK: {status.documents} document(s), all confirmed; {status.restricted} ID or residence document(s), "
              f"{status.restricted_allowed} allowed for form fields that explicitly ask for them")
        return 0
    print("Problems:")
    for problem in status.problems:
        print(f"  - {problem}")
    for where in status.unclear:
        print(f"  - {where}: unclear; decide it with the person (set)")
    if status.unconfirmed:
        print(f"  - not confirmed by the person: {', '.join(status.unconfirmed)} (show the list, then confirm)")
    return 1


def cmd_text(args: argparse.Namespace) -> int:
    path = _index_file(args)
    try:
        index = at.load_index(path)
    except at.AttachmentError as error:
        print(f"Problem: {error}")
        return 1
    problems = at.index_status(index, args.docs).problems
    if problems:
        print("Problems (classify again first):")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    result = at.write_evidence_texts(index, args.docs, args.out)
    print(f"Written to {args.out}: {len(result['written'])} document(s) to read for the evidence ledger")
    for name in result["written"]:
        print(f"  {name}")
    if result["left_out"]:
        print("Left out:")
        for reason in result["left_out"]:
            print(f"  - {reason}")
    return 0


def _typed(args: argparse.Namespace) -> tuple[Path, dict]:
    path = _index_file(args)
    index = at.load_index(path) if path.is_file() else at.empty_index()
    return path, index


def cmd_types(args: argparse.Namespace) -> int:
    path, index = _typed(args)
    types.refresh(index, args.docs)
    try:
        at.save_index(path, index)
    except at.AttachmentError as error:
        print(f"Problem: {error}")
        return 1
    for line in types.explain():
        print(line)
    print("What the folder holds now:")
    for line in types.setup_lines(index["types"]):
        print(f"  {line}")
    waiting = [entry["file"] for entry in index["types"] if not entry.get("confirmed")]
    if waiting:
        print(f"Not confirmed yet: {', '.join(waiting)}. Show the list to the person, then run confirm-types.")
    return 0


def cmd_type(args: argparse.Namespace) -> int:
    path, index = _typed(args)
    try:
        entry = types.set_other(index, args.file, kind=args.as_type or "", label=args.label or "")
        at.save_index(path, index)
    except (ValueError, at.AttachmentError) as error:
        print(f"Problem: {error}")
        return 1
    print(f"Recorded: {entry['file']} as {entry['as']}, label \"{entry['label']}\" (confirm the list again)")
    return 0


def cmd_confirm_types(args: argparse.Namespace) -> int:
    path, index = _typed(args)
    types.refresh(index, args.docs)
    index["types"] = types.confirm(index["types"])
    try:
        at.save_index(path, index)
        saved = at.load_index(path)
    except at.AttachmentError as error:
        print(f"Problem: not confirmed: {error}")
        return 1
    if not saved.get("types") or not all(entry.get("confirmed") for entry in saved["types"]):
        print(f"Problem: not confirmed: {path.name} does not hold the confirmation after saving. Try again.")
        return 1
    print("Confirmed:")
    for line in types.setup_lines(index["types"]):
        print(f"  {line}")
    for line in types.missing(index):
        print(f"Still missing (nothing is sent in its place): {line}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("classify", "set", "confirm", "check", "text"):
        command = commands.add_parser(name)
        command.add_argument("docs", type=Path, help='the folder "Job App Docs" (it holds Attachements and anlagen.yaml)')
        command.add_argument("--index", help="another index file (default: <docs>/anlagen.yaml)")
        if name in ("set", "confirm"):
            command.add_argument("--file", required=name == "set")
            command.add_argument("--pages", required=name == "set")
        if name == "text":
            command.add_argument("--out", type=Path, required=True, help="for example workspace/sources/anlagen")
        if name == "set":
            command.add_argument("--category", required=True, choices=at.PERSON_CATEGORIES)
            command.add_argument("--kind", choices=tuple(at.KINDS))
            command.add_argument("--title")
            command.add_argument("--issuer")
            command.add_argument("--date", help="YYYY-MM-DD")
            command.add_argument("--language", help="de, en, ...")
            command.add_argument("--upload", help="ID and residence documents only: yes or no")
    for name in ("types", "type", "confirm-types"):
        command = commands.add_parser(name)
        command.add_argument("docs", type=Path, help='the folder "Job App Docs" (it holds Anlagen and anlagen.yaml)')
        command.add_argument("--index", help="another index file (default: <docs>/anlagen.yaml)")
        if name == "type":
            command.add_argument("--file", required=True, help="a file of Anlagen/Weitere")
            command.add_argument("--as", dest="as_type", choices=types.OTHER_KINDS)
            command.add_argument("--label", help="what an employer sees")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return {"classify": cmd_classify, "set": cmd_set, "confirm": cmd_confirm, "check": cmd_check,
            "text": cmd_text, "types": cmd_types, "type": cmd_type, "confirm-types": cmd_confirm_types}[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
