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
        text = re.sub(r"- If the first message names a \"JobAppAuto\" chat.*?follow them\.\n", "", text, flags=re.S)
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
          private: list[Path] | None = None) -> dict:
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
    args = parser.parse_args(argv)
    result = build(args.out, ref=args.ref, with_dev=args.with_dev, init=args.git_init, private=args.private)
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
