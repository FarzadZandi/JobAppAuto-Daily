"""Build the clean, ready-to-install package into a folder: no git history, no personal data, no keys.

The files come from a commit (``git archive``), never from the working folder, so nothing untracked or ignored can
enter: Job App Docs, workspace, out, Bewerbungen, config.yaml, urls.txt, companies.yaml, keywords.json, the logs and
the databases are not in a commit in the first place (.gitignore). On top of that this script leaves out the project's
own working material (rules below), checks the result for personal data and secrets, writes the package's own
VERSION.json and, with --git-init, makes a new repository with one commit (the .command files keep their run bit
there also when the script runs on Windows).

Usage:
  python tools/build_clean_package.py OUT [--ref main] [--with-dev] [--git-init] [--private FILE ...]

  OUT           a new or empty folder
  --ref         the commit to take (default HEAD)
  --with-dev    keep the developer material too (tests, benchmarks and their raw data, persona runs, measurement
                double-click files, CI workflow); the default is the install package for a person
  --git-init    create a git repository in OUT with one commit "JobAppAuto <version>, clean package"
  --person      the folder whose Job App Docs and out/applications name her employers, station ids and contacts and
                the employers of every job (default: this folder): a package naming one of them is not clean
  --private     YAML files whose values must not appear in the package (for example the owner's bewerberprofil.yaml,
                antworten.yaml and config.yaml, read from his own folder); every value of 4 or more characters is
                searched in every text file of the package

Exit code 0 when the package is clean, 1 when a check found something (the folder is kept for inspection).
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import io
import json
import re
import subprocess
import sys
import tarfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Always left out: the project's own working notes and research, Codex's instructions.
ALWAYS_OUT = (
    "docs/dev/*",             # HQ's rules, roadmap and the task chats' reports (they discuss the owner's real use)
    "Websearch results/*",    # the GPT web-search reports used to pick packages
    "AGENTS.md",              # instructions for Codex, the developer
)
# Left out of the install package, kept with --with-dev.
DEV_ONLY = (
    "tests/*", "tools/bench/*", "tools/personas/*", "tools/realcheck/*", "tools/persona_run.py", "tools/measure.py",
    "tools/version_manifest.py", "docs/benchmarks/*", "scripts/browser_tests.ps1", ".github/*",
    "Measure * (Mac).command", "Measure * (Windows).bat", "pyproject-dev.toml",
)
# Never in any package, even if a commit had them by mistake (the private folders and files of .gitignore).
PRIVATE = (
    "Job App Docs/*", "workspace/*", "Bewerbungen/*", "out/*", "cache/*", "archive/*", "imports/links*.txt",
    "imports/manual_pending.json", "config.yaml", "urls.txt", "companies.yaml", "keywords.json", "keywords_*.json",
    "*.sqlite", "*.sqlite-*", "*.log", "*.zip", "*.bundle", ".sync/*", "extension/data/*", ".env", "*.pem", "*.key",
)
TEXT = {".py", ".md", ".txt", ".json", ".yaml", ".yml", ".csv", ".html", ".js", ".css", ".toml", ".bat", ".command",
        ".ps1", ".cfg", ".ini", ".tsv", ""}
BINARY = {".png", ".jpg", ".jpeg", ".ico", ".gif", ".pdf", ".docx", ".xlsx", ".zip", ".bundle", ".gz"}
SECRETS = (
    (re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{24,}"), "an API key (sk-...)"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{30,}"), "a GitHub token"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "an AWS key"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "a private key"),
    (re.compile(r"\bDE\d{2}(?: ?\d{4}){4} ?\d{2}\b"), "a German IBAN"),
)
# E-mail addresses that are fine in a package: fictional and example domains, and the people the project credits.
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# Addresses on these are fictional or public by design; every other address is listed for a person to look at.
EMAIL_OK = re.compile(r"@(?:[a-z0-9-]+\.)*(?:example(?:\.[a-z]+)?|beispiel\.[a-z]+|muster[a-z-]*\.[a-z]+|[a-z-]+\.test|"
                      r"[a-z-]+\.invalid|anthropic\.com|users\.noreply\.github\.com|localhost)$|^noreply@",
                      re.IGNORECASE)
EXAMPLE_IBAN = "DE89370400440532013000"  # the textbook example IBAN


def _matches(name: str, patterns) -> bool:
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns)


def rule_for(name: str, with_dev: bool) -> str:
    """"" when the file goes into the package, otherwise the reason it stays out."""
    if _matches(name, PRIVATE):
        return "private"
    if _matches(name, ALWAYS_OUT):
        return "working material"
    if not with_dev and _matches(name, DEV_ONLY):
        return "developer only"
    return ""


def archive(ref: str) -> tarfile.TarFile:
    data = subprocess.run(["git", "archive", "--format=tar", ref], cwd=ROOT, capture_output=True, check=True).stdout
    return tarfile.open(fileobj=io.BytesIO(data))


def _rewrite(name: str, data: bytes, with_dev: bool) -> bytes:
    """Two pointers into the project's working material that a package does not carry."""
    if with_dev or name not in ("CLAUDE.md", "README.md"):
        return data
    text = data.decode("utf-8")
    if name == "CLAUDE.md":
        text = re.sub(r"- If the first message names a \"JobAppAuto\" chat.*?follow them\.\r?\n", "", text, flags=re.S)
    if name == "README.md":
        text = re.sub(r"^\[!\[tests\]\(.*\n\n?", "", text, flags=re.M)  # the CI badge of the development repository
    return text.encode("utf-8")


def digest(path: Path) -> str:
    data = path.read_bytes()
    if path.suffix.lower() not in BINARY:
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()[:16]


def version_of(out: Path) -> str:
    match = re.search(r'^version\s*=\s*"([^"]+)"', (out / "pyproject.toml").read_text(encoding="utf-8"), re.M)
    return match.group(1) if match else "unknown"


def write_version(out: Path, ref_hash: str, with_dev: bool) -> None:
    files = sorted(path.relative_to(out).as_posix() for path in out.rglob("*") if path.is_file()
                   and ".git" not in path.relative_to(out).parts and path.name != "VERSION.json")
    manifest = {
        "package": "JobAppAuto (automatische Bewerbung)", "version": version_of(out), "date": date.today().isoformat(),
        "built_from": ref_hash, "kind": "development" if with_dev else "install",
        "method": "guide/method_reference.md (CV families, Germany)", "changes": "CHANGELOG.md",
        "files": {name: digest(out / name) for name in files},
    }
    (out / "VERSION.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
                                      newline="\n")


def private_values(paths: list[Path]) -> list[str]:
    import yaml
    values: list[str] = []

    def walk(value) -> None:
        if isinstance(value, dict):
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)
        elif isinstance(value, (str, int, float)) and not isinstance(value, bool) and len(str(value).strip()) >= 4:
            values.append(str(value).strip())

    for path in paths:
        walk(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    # Generic setting values (true, haiku, "auto"), file paths and the package's own example values would match
    # everywhere: only values that look like personal data are searched.
    return sorted({value for value in values if not re.fullmatch(r"[a-z_]+|\d{1,4}|[a-z]+-[a-z0-9-]+", value)
                   and not re.search(r"[/\\]|\.(?:ya?ml|json|docx|pdf|xlsx|txt|csv)$", value, re.I)})


# Words that are part of many company names and would match everywhere on their own.
GENERIC_NAME_WORDS = frozenset("""gmbh mbh ag se kg kgaa ohg ug co e.v. holding group gruppe deutschland germany europe
international service services solutions consulting personal personaldienstleistungen technik systems software
stein raum form gesellschaft unternehmen handel industrie persona technische engineering deutsche
hochschule universität universitaet university fachhochschule akademie institut""".split())


def person_names(folder: Path, *, distinctive_only: bool = False) -> list[str]:
    """Her employers, her contacts and every employer and contact person of her applications, read from her own
    folder at build time (never written into the code): a package that names one of them is not clean (HQ, 13 Dec:
    station ids from her employers, a contact person's name and employers of her jobs reached the code twice)."""
    import yaml
    from simplemma import is_known

    folder = Path(folder)
    names: set[str] = set()

    def add_employer(value, *, known_station: bool = False) -> None:
        text = " ".join(str(value or "").split()).strip(" ,;")
        if len(text) >= 4:
            names.add(text)
        # Keep a multi-word brand without its legal suffix. For a known station also protect
        # its leading name. A word taken out of an ad's company name is too ambiguous on its own.
        brand = re.sub(r"(?:\s+(?:gmbh|mbh|ag|se|kg|kgaa|ohg|ug|co\.?|&))+$", "", text, flags=re.I)
        if len(brand.split()) > 1:
            names.add(brand)
        first = re.split(r"[\s,/&()]+", text)[0] if text else ""
        if (known_station or not distinctive_only) and len(first) >= 5 and first[0].isupper() \
                and first.casefold() not in GENERIC_NAME_WORDS:
            names.add(first)

    def load(path: Path):
        try:
            return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except (OSError, ValueError):
            return {}

    docs = folder / "Job App Docs"
    cv = load(docs / "lebenslauf_daten.yaml")
    for station in (cv.get("work") or []) if isinstance(cv, dict) else []:
        add_employer(station.get("employer"), known_station=True)
        if str(station.get("id") or "").strip():
            names.add(str(station["id"]).strip())
    facts = load(docs / "nachweise.yaml")
    for entry in (facts.get("entries") or []) if isinstance(facts, dict) else []:
        if str(entry.get("station") or "").strip():
            names.add(str(entry["station"]).strip())
    def add_person(value) -> None:
        contact = re.sub(r"^(?:Frau|Herr|Herrn|Dr\.|Prof\.)\s+", "", " ".join(str(value or "").split())).strip(" ,;")
        words = contact.split()
        if len(words) >= 2 and all(word[:1].isupper() for word in words):
            names.add(contact)
            names.add(f"{words[0]} {words[-1]}")            # "Lea Probe" of "Lea Maria Probe"
            if len(words[-1]) >= 4 and (not distinctive_only or not is_known(words[-1].casefold(), ("de", "en"))):
                names.add(words[-1])

    sys.path.insert(0, str(ROOT))
    try:
        from jobfilter.letterhead import address as street_of, contact as contact_of
    except Exception:  # noqa: BLE001 - without the module the ads' streets and contacts are not read
        street_of = contact_of = None
    email = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
    for path in sorted((folder / "out" / "applications").glob("*/application.json")):
        try:
            manifest = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        add_employer(manifest.get("employer"))
        for key in ("apply_email",):
            if email.fullmatch(str(manifest.get(key) or "")):
                names.add(str(manifest[key]))
        try:
            ad = (path.parent / "stellenanzeige.txt").read_text(encoding="utf-8", errors="ignore")
        except OSError:
            ad = ""
        names.update(email.findall(ad))
        if street_of is not None:
            postal = street_of(ad)
            if postal:
                names.add(postal[0])
            person = contact_of(ad)
            if person is not None:
                add_person(person.line() if hasattr(person, "line") else person)
        for letter in path.parent.glob("writer_runs/*/letter.json"):
            try:
                contact = (json.loads(letter.read_text(encoding="utf-8")).get("recipient") or {}).get("contact")
            except (OSError, ValueError):
                contact = ""
            add_person(contact)
            try:
                street = (json.loads(letter.read_text(encoding="utf-8")).get("recipient") or {}).get("street")
            except (OSError, ValueError):
                street = ""
            if len(str(street or "").strip()) >= 6:
                names.add(" ".join(str(street).split()))
    return sorted(names, key=str.casefold)


# Product vocabulary that names companies on purpose: tool vendors in the glossary, the staffing agencies of the
# example settings, the example keyword lists. A name there is no finding.
VOCABULARY = ("jobfilter/data/glossary.yaml", "config.example.yaml", "templates/*", "templates/*/*")
_vocabulary_cache: dict[str, str] = {}


def in_vocabulary(name: str, root: Path) -> bool:
    key = str(root)
    if key not in _vocabulary_cache:
        texts = []
        for pattern in VOCABULARY:
            for path in sorted(Path(root).glob(pattern)):
                if path.is_file():
                    texts.append(path.read_text(encoding="utf-8", errors="ignore"))
        _vocabulary_cache[key] = "\n".join(texts)
    return re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", _vocabulary_cache[key], re.I) is not None


def name_findings(out: Path, names: list[str]) -> list[str]:
    """Files of the package that name one of her employers or contacts (a whole word, any case)."""
    findings = []
    patterns = [(name, re.compile(rf"(?<![\w-]){re.escape(name)}(?![\w-])", re.I)) for name in names]
    for path in sorted(out.rglob("*")):
        relative = path.relative_to(out).as_posix()
        if not path.is_file() or relative.startswith(".git/") or path.suffix.lower() not in TEXT:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for name, pattern in patterns:
            if pattern.search(text):
                findings.append(f"{relative}: names an employer or contact of her files ({name[:3]}...)")
    return findings


def example_values(out: Path) -> set[str]:
    """Values of the package's own example files: fictional, allowed in the package."""
    import yaml
    found: set[str] = set()
    for path in [*out.glob("*.example.yaml"), *out.glob("templates/*.yaml")]:
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        stack = [data]
        while stack:
            value = stack.pop()
            if isinstance(value, dict):
                stack.extend(value.values())
            elif isinstance(value, list):
                stack.extend(value)
            elif value is not None:
                found.add(str(value).strip())
    return found


def _valid_iban(value: str) -> bool:
    moved = value[4:] + value[:4]
    digits = "".join(str(int(char, 36)) for char in moved)
    return int(digits) % 97 == 1


def scan(out: Path, values: list[str]) -> tuple[list[str], list[str]]:
    """Findings that make the package unclean (keys, private values) and e-mail addresses for a person to review."""
    findings: list[str] = []
    review: list[str] = []
    lowered = [value.casefold() for value in values]
    for path in sorted(out.rglob("*")):
        relative = path.relative_to(out).as_posix()
        if not path.is_file() or relative.startswith(".git/"):
            continue
        if path.suffix.lower() not in TEXT:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for pattern, what in SECRETS:
            for match in pattern.finditer(text):
                value = re.sub(r"\s", "", match.group())
                if what == "a German IBAN" and (value == EXAMPLE_IBAN or not _valid_iban(value)):
                    continue  # the textbook example, or no real IBAN (wrong check digits)
                findings.append(f"{relative}: looks like {what}")
                break
        for address in sorted(set(EMAIL.findall(text))):
            if not EMAIL_OK.search(address):
                review.append(f"{relative}: {address}")
        folded = text.casefold()
        for value, original in zip(lowered, values):
            if value in folded:
                findings.append(f"{relative}: contains a private value ({original[:3]}...)")
    return findings, review


def git_init(out: Path, version: str) -> None:
    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=out, check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    git("add", "-A")
    for path in sorted(out.glob("*.command")):
        git("update-index", "--chmod=+x", path.name)
    git("commit", "-q", "-m", f"JobAppAuto {version}, clean package")


def build(out: Path, *, ref: str = "HEAD", with_dev: bool = False, init: bool = False,
          private: list[Path] | None = None, person: Path | None = ROOT) -> dict:
    out = Path(out)
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} is not empty: choose a new folder")
    out.mkdir(parents=True, exist_ok=True)
    ref_hash = subprocess.run(["git", "rev-parse", ref], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    kept: list[str] = []
    left: dict[str, list[str]] = {}
    with archive(ref) as tar:
        for member in tar.getmembers():
            if not member.isfile():
                continue
            reason = rule_for(member.name, with_dev)
            if reason:
                left.setdefault(reason, []).append(member.name)
                continue
            data = _rewrite(member.name, tar.extractfile(member).read(), with_dev)
            target = out / member.name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            target.chmod(0o755 if member.mode & 0o111 else 0o644)
            kept.append(member.name)
    write_version(out, ref_hash, with_dev)
    examples = example_values(out)
    findings, review = scan(out, [value for value in private_values(private or []) if value not in examples])
    if person is not None:
        names = [name for name in person_names(person, distinctive_only=True) if name not in examples and not in_vocabulary(name, out)]
        findings += name_findings(out, names)
    size = sum(path.stat().st_size for path in out.rglob("*") if path.is_file())
    if init and not findings:
        git_init(out, version_of(out))
    return {"ref": ref_hash, "kind": "development" if with_dev else "install", "files": len(kept) + 1,
            "bytes": size, "left_out": {reason: len(names) for reason, names in left.items()},
            "left_out_names": left, "findings": findings, "review": review, "git": bool(init and not findings)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("--ref", default="HEAD")
    parser.add_argument("--with-dev", action="store_true")
    parser.add_argument("--git-init", action="store_true")
    parser.add_argument("--private", type=Path, nargs="*", default=[])
    parser.add_argument("--person", type=Path, default=ROOT,
                        help="the folder whose Job App Docs and out/applications name her employers and contacts "
                             "(default: this folder); none of them may appear in the package")
    args = parser.parse_args(argv)
    result = build(args.out, ref=args.ref, with_dev=args.with_dev, init=args.git_init, private=args.private,
                   person=args.person)
    print(f"{result['kind']} package from {result['ref'][:7]}: {result['files']} files, "
          f"{result['bytes'] / 1024 / 1024:.1f} MB in {args.out}")
    for reason, count in result["left_out"].items():
        print(f"  left out ({reason}): {count} files")
    if result["review"]:
        print(f"E-mail addresses to look at once ({len(result['review'])}; fictional ones in examples and tests are fine):")
        for line in result["review"]:
            print(f"  {line}")
    if result["findings"]:
        print("NOT CLEAN; fix these in the repository, then build again:")
        for finding in result["findings"]:
            print(f"  {finding}")
        return 1
    print("Clean: no private folder, no key" + (", no private value" if args.private else "")
          + (f"; {len(result['review'])} e-mail address(es) listed above to look at" if result["review"] else "")
          + (". New git repository with one commit." if result["git"] else "."))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
