"""Forms through Claude in Chrome beside the app's extension (Track B, HQ 2026-12-13).

Two extensions in the same Chrome:
- Claude in Chrome (form_model, Claude Haiku) fills the text fields and walks through the steps of each form. It
  uploads nothing.
- The app's extension in "uploads only" mode (extension_mode: uploads) puts the right files into every file field of
  every page, and shows "jobfilter uploads: done" on the page, which Claude waits for before the next step.

One Claude Code session for all forms of a run (``fill_all``), so its start-up (about 125,000 tokens in HQ's test)
is paid once: ``claude -p --chrome --model <form_model>`` in a fixed working folder (form_work) with form_skill.md
(the text of .claude/skills/jobappauto-form/SKILL.md) and forms.json (the forms, one after another). It writes
result_<id>.json per form and goes on with the next one when one fails. The tokens of each form come from Claude
Code's stream output (the requests before its result file); they are logged per form in out/form_usage.jsonl,
the first form with the start-up. Nothing waits for a permission prompt (--permission-prompts none); a timeout ends
the forms not done as "timeout", never a hang.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

SKILL = Path(__file__).resolve().parent.parent / ".claude" / "skills" / "jobappauto-form" / "SKILL.md"
PROMPT = ("Lies form_skill.md in deinem Arbeitsordner und führe es genau aus, für jedes Formular aus forms.json der "
          "Reihe nach. Schreibe nach jedem Formular result_<id>.json. Antworte am Ende nur mit: fertig.")
TOOLS = "Read,Write"
CHROME_TOOLS = "mcp__claude-in-chrome__*"
STOPS = {"send", "consent", "cookie", "captcha", "login", "account", "question", "permission", "error", "no_form", "timeout",
         "not_found",
         "unavailable", "limit", "sent"}
WHY = {"consent": "a consent box is waiting for you",
       "cookie": "the website's cookie banner offers only \"accept all\"; choose yourself", "captcha": "a CAPTCHA", "login": "a login",
       "account": "an account", "question": "a required question has no answer in your files",
       "permission": "Chrome asked for a permission; allow it once", "error": "the form could not be filled",
       "no_form": "no form was found on the page", "timeout": "the form took too long",
       "unavailable": "Claude in Chrome is not available", "limit": "plan limit reached today",
       "not_found": "the job was not found on the employer's site; only the Arbeitsagentur page is left (CAPTCHA)"}
RESULT = re.compile(r"result_([0-9A-Za-z]+)\.json$")
# The same result as one line of Claude's text after each form: used when its file is missing.
RESULT_LINE = re.compile(r"RESULT[_ ]([0-9A-Za-z]+)\s*:?\s*(\{.*\})")
KEEP_LOGS = 30


def workdir(config) -> Path:
    from .agentwriter import workdir as writer_work
    return writer_work(config).parent / "form_work"


# Tokens, HQ 2026-12-13: a form session's start-up was 113,555 tokens (first request), with 154 tools loaded:
# every MCP server of the account (claude.ai connectors such as Drive, Docs, Sheets, Elicit, Microsoft 365, and the
# plugins' servers). Writer B's sessions without them start at about 13,700. Only Claude in Chrome is needed here.
LEAN = ["--strict-mcp-config", "--setting-sources", "project"]
LEAN_ENV = {"ENABLE_CLAUDEAI_MCP_SERVERS": "false"}
LEAN_REFUSED = "lean_refused.json"   # in form_work: this Claude Code dropped Claude in Chrome with LEAN; not tried again


def lean_ok(config) -> bool:
    return not (workdir(config) / LEAN_REFUSED).is_file()


def command(executable: str, config, *, lean: bool = True) -> list[str]:
    """Only Read and Write in the working folder plus the Claude in Chrome tools; no other MCP server (``lean``: none
    of the account's connectors or plugins), no slash commands, no saved session; anything else is denied without a
    prompt. Stream output: tokens per form."""
    return [executable, "-p", "--chrome", "--model", str(getattr(config, "form_model", "haiku") or "haiku"),
            *(LEAN if lean else []),
            # Claude Code checks a file write against the Edit rules too (as Writer B's command does): without
            # Edit(./**) a result file was refused under dontAsk (HQ's run of 2026-12-13, "wrote no result").
            "--tools", TOOLS, "--allowedTools", "Read", "Write(./**)", "Edit(./**)", "mcp__claude-in-chrome", CHROME_TOOLS,
            "--permission-mode", str(getattr(config, "form_permission_mode", "dontAsk") or "dontAsk"),
            "--permission-prompts", "none", "--disable-slash-commands", "--no-session-persistence",
            "--output-format", "stream-json", "--verbose"]


def chrome_ready(executable: str, runner: Callable[..., Any] = subprocess.run) -> str:
    """"" when the installed Claude Code knows --chrome, else the reason (token-free)."""
    from .agentwriter import help_text
    text = help_text(executable, runner)
    if not text:
        return "Claude Code's help could not be read"
    missing = [flag for flag in ("--chrome", "--permission-prompts", "--allowedTools")
               if not re.search(rf"(?<![\w-]){re.escape(flag)}(?![\w-])", text)]
    return ("this Claude Code has no " + ", ".join(missing) + "; update it: claude update") if missing else ""


def session_tools(stream: str) -> list[str] | None:
    """The tools the session loaded (Claude Code's init line), or None when the stream has none."""
    for line in str(stream or "").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("type") == "system" and event.get("subtype") == "init":
            return [str(name) for name in event.get("tools") or []]
    return None


def startup_tokens(stream: str) -> int:
    """The first request's input: what the session costs before any form (system prompt, tools, skill, forms)."""
    for line in str(stream or "").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("type") == "assistant":
            usage = (event.get("message") or {}).get("usage") or {}
            return sum(int(usage.get(key) or 0) for key in ("input_tokens", "cache_creation_input_tokens",
                                                            "cache_read_input_tokens"))
    return 0


def _tokens(usage: Mapping[str, Any]) -> int:
    return sum(int(usage.get(key) or 0) for key in ("input_tokens", "output_tokens", "cache_creation_input_tokens"))


def split_usage(stream: str, ids: Sequence[str]) -> tuple[dict[str, dict[str, int]], dict[str, Any]]:
    """Tokens per form from Claude Code's stream-json lines: every request until the one that writes result_<id>.json
    counts for that form (the first form carries the start-up). Returns (per form, the final result line)."""
    per = {application_id: {"tokens": 0, "cache_reads": 0, "requests": 0} for application_id in ids}
    order = list(ids)
    current = order[0] if order else ""
    seen: set[str] = set()
    final: dict[str, Any] = {}
    for line in str(stream or "").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("type") == "result":
            final = event
            continue
        if event.get("type") != "assistant":
            continue
        message = event.get("message") or {}
        key = str(message.get("id") or len(seen))
        if key not in seen and current in per:
            seen.add(key)
            usage = message.get("usage") or {}
            per[current]["tokens"] += _tokens(usage)
            per[current]["cache_reads"] += int(usage.get("cache_read_input_tokens") or 0)
            per[current]["requests"] += 1
        for block in message.get("content") or []:
            if isinstance(block, dict) and block.get("type") == "text":
                for match in RESULT_LINE.finditer(str(block.get("text") or "")):
                    if match.group(1) in per and match.group(1) == current:
                        position = order.index(current)
                        current = order[position + 1] if position + 1 < len(order) else current
            if isinstance(block, dict) and block.get("type") == "tool_use":
                found = RESULT.search(str((block.get("input") or {}).get("file_path") or ""))
                if found and found.group(1) in per:
                    position = order.index(found.group(1))
                    current = order[position + 1] if position + 1 < len(order) else found.group(1)
    return per, final


def results_in_text(stream: str) -> dict[str, dict[str, Any]]:
    """The results Claude also printed as "RESULT <id> {...}" lines (stream-json text blocks, or plain text)."""
    texts = []
    for line in str(stream or "").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            texts.append(line)
            continue
        if isinstance(event, dict) and event.get("type") == "assistant":
            texts += [str(block.get("text") or "") for block in (event.get("message") or {}).get("content") or []
                      if isinstance(block, dict) and block.get("type") == "text"]
        elif isinstance(event, dict) and event.get("type") == "result":
            texts.append(str(event.get("result") or ""))
    found = {}
    for text in texts:
        for match in RESULT_LINE.finditer(text):
            try:
                value = json.loads(match.group(2))
            except ValueError:
                continue
            if isinstance(value, dict):
                found[match.group(1)] = value
    return found


def keep_log(config, stream: str, errors: str, argv: Sequence[str], ids: Sequence[str]) -> Path | None:
    """The whole output of a form session in out/form_session_<time>.log (HQ 2026-12-13), the last 30 kept."""
    from .agentwriter import _her_folder
    folder = _her_folder(config) / "out"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / time.strftime("form_session_%Y%m%d-%H%M%S.log")
        number = 1
        while path.exists():
            number += 1
            path = folder / time.strftime(f"form_session_%Y%m%d-%H%M%S_{number}.log")
        path.write_text("\n".join([f"# forms: {', '.join(ids)}", "# command: " + " ".join(map(str, argv[1:])),
                                    "# ---- stdout (stream-json)", stream or "", "# ---- stderr", errors or ""]) + "\n",
                        encoding="utf-8")
        for old in sorted(folder.glob("form_session_*.log"))[:-KEEP_LOGS]:
            try:
                old.unlink()
            except OSError:
                pass
        return path
    except OSError:
        return None


def log(config, application_id: str, record: Mapping[str, Any]) -> None:
    from .agentwriter import _her_folder
    from .safeio import append_jsonl
    append_jsonl(_her_folder(config) / "out" / "form_usage.jsonl",
                 {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "application_id": application_id,
                  "mode": record.get("mode"), "model": record.get("model"), "position": record.get("position"),
                  "forms_in_session": record.get("forms_in_session"), "seconds": record.get("seconds"),
                  "tokens": int(record.get("tokens") or 0), "cache_reads": int(record.get("cache_reads") or 0),
                  "stopped_at": record.get("stopped_at"), "steps": record.get("steps"),
                  **{key: record[key] for key in ("tools_loaded", "lean", "startup_tokens") if key in record}})


def fill_all(forms: Sequence[Mapping[str, Any]], config, *, mode: str = "fill", base_url: str = "",
             runner: Callable[..., Any] = subprocess.run, executable: str = "", retry: bool = True) -> dict[str, dict[str, Any]]:
    """All forms of a run in one Claude in Chrome session. Returns {id: result}; never raises for a form. A form the
    session ended without a result for is tried once more in a session of its own."""
    from .agentwriter import _WorkLock, ready, WriterProblem
    from .claude_writer import NO_WINDOW, _plan_env
    ids = [str(item.get("id") or "") for item in forms if item.get("id")]
    results: dict[str, dict[str, Any]] = {}
    session: dict[str, Any] = {}
    model = getattr(config, "form_model", "haiku")

    def finish(per: Mapping[str, Mapping[str, int]] | None = None, seconds: float = 0.0) -> dict[str, dict[str, Any]]:
        for position, application_id in enumerate(ids, 1):
            result = results.setdefault(application_id, {"stopped_at": "error", "why": "the session wrote no result"})
            usage = (per or {}).get(application_id) or {}
            result.update({"mode": mode, "model": model, "position": position, "forms_in_session": len(ids),
                           "seconds": seconds if position == 1 else None, "tokens": usage.get("tokens", 0),
                           "cache_reads": usage.get("cache_reads", 0)})
            if position == 1:
                result.update(session)   # tools loaded, lean or not, the start-up's tokens
            if mode != "send":
                result["sent"], result["confirmation"] = False, ""
            log(config, application_id, result)
        return results

    def everyone(stopped: str, why: str) -> dict[str, dict[str, Any]]:
        for application_id in ids:
            results[application_id] = {"stopped_at": stopped, "why": why}
        return finish()

    if not ids:
        return {}
    try:
        executable = executable or ready(runner)
    except WriterProblem as error:
        return everyone("unavailable", str(error))
    reason = chrome_ready(executable, runner)
    if reason:
        return everyone("unavailable", reason)
    work = workdir(config)
    work.mkdir(parents=True, exist_ok=True)
    per_form = max(60, int(getattr(config, "form_timeout", 420) or 420))
    timeout = min(per_form * len(ids) + 120, 6 * 3600)
    with _WorkLock(work, wait=timeout, stale=timeout + 120):
        for old in work.glob("result_*.json"):
            try:
                old.unlink()
            except OSError:
                pass
        skill = SKILL.read_text(encoding="utf-8")
        if not (work / "form_skill.md").is_file() or (work / "form_skill.md").read_text(encoding="utf-8") != skill:
            (work / "form_skill.md").write_text(skill, encoding="utf-8")
        listed = []
        for item in forms:
            entry = {key: item.get(key) for key in ("id", "title", "employer", "url", "link_kind", "person",
                                                    "letter_text", "letter_held", "find_on_site")}
            entry = {key: value for key, value in entry.items() if value is not None}
            entry["go"] = f"{base_url.rstrip('/')}/go/{item.get('id')}" if base_url else str(item.get("url") or "")
            entry["mode"] = mode
            listed.append(entry)
        (work / "forms.json").write_text(json.dumps({"mode": mode, "forms": listed}, ensure_ascii=False, indent=1),
                                         encoding="utf-8")
        started = time.perf_counter()
        stream, errors, failed, cut = "", "", False, ""
        lean = lean_ok(config)
        for attempt in (1, 2):
            argv = command(executable, config, lean=lean)
            environment = {**_plan_env(thinking_off=True), **(LEAN_ENV if lean else {})}
            try:
                done = runner(argv, input=PROMPT, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", cwd=str(work), env=environment, timeout=timeout,
                              creationflags=NO_WINDOW)
                stream = str(getattr(done, "stdout", "") or "")
                errors = str(getattr(done, "stderr", "") or "")
                failed = bool(getattr(done, "returncode", 0))
            except subprocess.TimeoutExpired as error:
                raw = error.stdout or b""
                stream = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
                raw = error.stderr or b""
                errors = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
                cut = f"no result within {timeout} seconds"
            except OSError as error:
                return everyone("unavailable", f"Claude Code could not be started: {error}")
            loaded = session_tools(stream)
            if lean and attempt == 1 and loaded is not None and not any(name.startswith("mcp__claude-in-chrome")
                                                                      for name in loaded):
                # This Claude Code drops Claude in Chrome without the account's MCP settings: remembered, and the
                # session runs again with them (once; every later run starts that way).
                keep_log(config, stream, errors, argv, ids)
                (work / LEAN_REFUSED).write_text(json.dumps({"tools": loaded[:40], "time": time.strftime(
                    "%Y-%m-%dT%H:%M:%S")}), encoding="utf-8")
                for old in work.glob("result_*.json"):
                    try:
                        old.unlink()
                    except OSError:
                        pass
                lean, cut = False, ""
                continue
            break
        session = {"tools_loaded": len(loaded or []), "lean": lean, "startup_tokens": startup_tokens(stream)}
        session_log = keep_log(config, stream, errors, argv, ids)
        seconds = round(time.perf_counter() - started, 1)
        for application_id in ids:
            try:
                result = json.loads((work / f"result_{application_id}.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(result, dict):
                stopped = str(result.get("stopped_at") or "error")
                result["stopped_at"] = stopped if stopped in STOPS else "error"
                results[application_id] = result
    printed = results_in_text(stream)
    for application_id in ids:
        if application_id not in results and isinstance(printed.get(application_id), dict):
            result = dict(printed[application_id])
            stopped = str(result.get("stopped_at") or "error")
            result["stopped_at"] = stopped if stopped in STOPS else "error"
            result["from"] = "text"
            results[application_id] = result
    per, final = split_usage(stream, ids)
    text = str(final.get("result") or "").casefold()
    for application_id in ids:
        if application_id in results:
            continue
        if cut:
            results[application_id] = {"stopped_at": "timeout", "why": cut}
        elif "limit" in text and (failed or final.get("is_error")):
            results[application_id] = {"stopped_at": "limit", "why": str(final.get("result") or "")[:200]}
    if mode != "send":
        for result in results.values():
            result["sent"] = False
    for result in results.values():
        result["session_log"] = str(session_log or "")
    missing = [item for item in forms if str(item.get("id") or "") not in results]
    done = finish(per, seconds)
    if retry and missing and not cut and len(ids) > 1:
        for item in missing:     # once more, alone: a shared session's trouble ends no other form
            again = fill_all([item], config, mode=mode, base_url=base_url, runner=runner, executable=executable,
                             retry=False)
            application_id = str(item.get("id") or "")
            if application_id in again:
                again[application_id]["retried"] = True
                done[application_id] = again[application_id]
    return done


def fill(data: Mapping[str, Any], config, *, mode: str = "fill", base_url: str = "",
         runner: Callable[..., Any] = subprocess.run, executable: str = "") -> dict[str, Any]:
    """One form (the window's "Yes, send", or a test by hand)."""
    return fill_all([data], config, mode=mode, base_url=base_url, runner=runner, executable=executable).get(
        str(data.get("id") or ""), {"stopped_at": "error", "why": "no form id"})


def uploads_since(folder: Path, since: str) -> dict[str, Any]:
    """What the extension put into the file fields of this job's pages since ``since`` (upload_report.json)."""
    try:
        report = json.loads((Path(folder) / "upload_report.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"pages": 0, "uploads": [], "empty": [], "notes": []}
    pages = [page for page in (report.get("pages") or {}).values() if str(page.get("at") or "") >= since]
    return {"pages": len(pages), "uploads": [item for page in pages for item in page.get("uploads") or []],
            "empty": [item for page in pages for item in page.get("empty") or []],
            "notes": [item for page in pages for item in page.get("notes") or []]}


def merge(result: Mapping[str, Any], uploads: Mapping[str, Any]) -> dict[str, Any]:
    """One result per form: fields from Claude, files per field from the extension, what is left and why."""
    merged = dict(result)
    merged["uploads"] = list(uploads.get("uploads") or [])
    empty = list(dict.fromkeys(uploads.get("empty") or []))
    waited = str(result.get("upload_wait") or "")
    if waited == "timeout" and not uploads.get("pages"):
        empty = empty or ["the jobfilter extension did not answer"]
    merged["uploads_empty"] = empty
    merged["upload_notes"] = list(uploads.get("notes") or [])
    # A file over a field's size limit (Farzad, 2026-12-13): the form stops for her with that reason.
    over = [name.strip() for item in merged["uploads"] for name in
            re.findall(r"Not attached \(limit of the form\): ([^\n;]+)", str(item.get("why") or ""))]
    if over and merged.get("stopped_at") not in {"captcha", "login", "account", "consent", "cookie"}:
        merged["stopped_at"] = "attachment_size"
        merged["why"] = f"too large for the form's upload field: {', '.join(dict.fromkeys(over))}; she attaches a smaller file"
    return merged


def per_file(files: Mapping[str, Any], result: Mapping[str, Any]) -> list[dict[str, Any]]:
    """form_result.json "files" (Farzad, 2026-12-13): per file of this job, the field it went into, or why not.
    ``files`` is the form data's "files" (cv, letter, attachments, documents_combined, left_out)."""
    uploaded: dict[str, list[str]] = {}
    for item in result.get("uploads") or []:
        for name in item.get("files") or []:
            uploaded.setdefault(str(name), []).append(str(item.get("field") or "upload field"))
    stopped = str(result.get("stopped_at") or "")
    answered = bool(result.get("uploads")) or not str(result.get("upload_wait") or "") == "timeout"
    why_empty = "; ".join(str(item) for item in result.get("uploads_empty") or [])

    def entry(kind: str, path: str) -> dict[str, Any]:
        name = Path(path).name
        if name in uploaded:
            return {"file": name, "kind": kind, "uploaded_into": uploaded[name]}
        if not answered:
            why = why_empty or "the jobfilter extension did not answer"
        elif why_empty:
            why = why_empty
        elif stopped and stopped not in {"send", ""}:
            why = f"not reached: the form stopped at {stopped}"
        else:
            why = "the form had no place for it"
        return {"file": name, "kind": kind, "why": why}

    rows = []
    if files.get("cv"):
        rows.append(entry("cv", str(files["cv"])))
    if files.get("letter"):
        rows.append(entry("letter", str(files["letter"])))
    attachments = [str(path) for path in files.get("attachments") or [] if path]
    combined = str(files.get("documents_combined") or "")
    sent = [path for path in [combined, *attachments] if path and Path(path).name in uploaded]
    if sent:
        rows += [{"file": Path(path).name, "kind": "attachment", "uploaded_into": uploaded[Path(path).name]} for path in sent]
    elif combined or attachments:
        rows.append(entry("attachment", combined or attachments[0]))
    for line in files.get("left_out") or []:
        rows.append({"file": str(line).split(":")[0], "kind": "attachment", "why": str(line)})
    return rows


def attachments_ok(rows: Sequence[Mapping[str, Any]]) -> tuple[bool, str]:
    """The quality check: every required attachment was uploaded, or the form had no place for it."""
    bad = [row for row in rows if not row.get("uploaded_into") and row.get("why") != "the form had no place for it"]
    if not rows:
        return True, "no attachment for this form"
    if bad:
        return False, "; ".join(f"{row['file']}: {row['why']}" for row in bad[:4])
    done = [row["file"] for row in rows if row.get("uploaded_into")]
    return True, f"uploaded: {', '.join(done)}" if done else "the form had no place for them"


def plain(result: Mapping[str, Any]) -> str:
    """One line for FOR HER: where the form stopped and what is still open."""
    stopped = str(result.get("stopped_at") or "")
    if stopped == "send":
        line = "form filled, waiting for the send button"
    else:
        line = WHY.get(stopped, "the form stopped") + (f" ({result.get('why')})" if result.get("why") else "")
    open_fields = [str(item) for item in result.get("fields_open") or []][:4]
    if open_fields:
        line += "; still open: " + ", ".join(open_fields)
    if result.get("uploads_empty"):
        line += "; attachments not uploaded: " + ", ".join(str(item) for item in result["uploads_empty"][:3])
    return line


def main(argv: list[str] | None = None) -> int:
    """python -m jobfilter.formfill <id> [<id> ...]: fill these forms in one session through the running app, stop
    before consent and send (a test by hand)."""
    from .config import Config
    from .daily import connect
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print("usage: python -m jobfilter.formfill <id> [<id> ...]")
        return 2
    config = Config.load("config.yaml")
    client, how = connect(Path("config.yaml").resolve().parent)
    if client is None:
        print(how)
        return 1
    forms = [client.post("api/form-data", {"id": application_id}) for application_id in args]
    print(json.dumps(fill_all(forms, config, base_url=client.url), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
