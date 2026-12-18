"""Send rehearsal (Track B, HQ 2026-12-13): the whole path of her phone answer, on a local test employer, with the real
app code, the real Claude in Chrome session and the real jobfilter extension, and fictional data only.

What it does, in a temporary folder:
1. Five fictional prepared jobs of "Lena Muster" (fictional), each with a CV and a letter PDF. Their form is a local test
   employer on this computer (127.0.0.1): three steps without a page load (her details; CV, letter and further
   documents; "Bewerbung absenden"), then a confirmation page. One job's employer shows an error page instead.
2. The jobfilter app on a free port for this folder, and the daily run's question: what her phone would be asked.
   Before the question, the forms of the two "yes" jobs are filled as the daily run does it, up to the send button, and
   must pass the gate "ready" (fix of 2026-12-17: the gate of 15 Dec refused every job of this rehearsal).
3. The answers: yes (sent, counted only with the page's confirmation), yes on the error page (sent, not counted),
   no (skipped for good), later (waits for her), no answer (counts as later). The two yes answers run in one
   Claude in Chrome session, as on her phone (so two sessions in all: fill, then send).
4. A report: per job what the app recorded and what the test employer received, and the tokens per step.

The extension's data is replaced by the fictional jobs while this runs and put back afterwards. Nothing leaves this
computer: the employer is local. Close the jobfilter window first (it would write the extension's data too).

Usage (on the PC with Chrome, Claude in Chrome and the jobfilter extension loaded):
  "%LOCALAPPDATA%\\JobAppAuto\\venv\\Scripts\\python.exe" tools\\send_rehearsal.py
  python3 tools/send_rehearsal.py            (Mac)
Options: --short only the one job that is sent (fewest tokens: still one fill and one send session); --keep keeps the temporary folder; --out FILE writes the report there (default out/send_rehearsal.md).
"""
from __future__ import annotations

import argparse
import email.parser
import email.policy
import html
import json
import shutil
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

PERSON = {"salutation": "Frau", "first_name": "Lena", "last_name": "Muster", "email": "lena.muster@example.org",
          "phone": "+49 151 00000000", "street": "Musterweg", "house_number": "1", "postal_code": "12345",
          "city": "Musterstadt", "country": "Deutschland", "german_level": "B2", "english_level": "C1"}
# (case, id, employer behaviour)
JOBS = (("yes", "aa11bb22cc01", "ok"), ("yes_error_page", "aa11bb22cc02", "error"), ("no", "aa11bb22cc03", "ok"),
        ("later", "aa11bb22cc04", "ok"), ("no_answer", "aa11bb22cc05", "ok"))
CONFIRMATION = "Vielen Dank für Ihre Bewerbung! Ihre Unterlagen sind bei uns eingegangen."


# ------------------------------------------------------------------------------------------------ the test employer

FORM = """<!doctype html><html lang="de"><head><meta charset="utf-8"><title>Bewerbung: {title} | Probe GmbH</title>
<style>body{{font:15px Arial;max-width:640px;margin:30px auto}} label{{display:block;margin:10px 0 3px}}
input{{width:100%;padding:5px}} .step[hidden]{{display:none}} button{{margin-top:14px;padding:8px 16px}}</style></head>
<body><h1>Online-Bewerbung</h1><p>{title} (Probe GmbH, nur ein lokaler Test)</p>
<form id="f" method="post" enctype="multipart/form-data" action="/submit/{n}">
<div class="step" id="s1"><h2>Schritt 1 von 3: Ihre Angaben</h2>
<label for="vorname">Vorname *</label><input id="vorname" name="vorname" required>
<label for="nachname">Nachname *</label><input id="nachname" name="nachname" required>
<label for="email">E-Mail-Adresse *</label><input id="email" name="email" type="email" required>
<label for="telefon">Telefonnummer</label><input id="telefon" name="telefon">
<button type="button" id="w1">Weiter</button></div>
<div class="step" id="s2" hidden><h2>Schritt 2 von 3: Dokumente</h2>
<label for="cv">Lebenslauf *</label><input id="cv" name="cv" type="file" accept=".pdf">
<label for="anschreiben">Anschreiben</label><input id="anschreiben" name="anschreiben" type="file" accept=".pdf">
<label for="weitere">Weitere Dokumente (optional)</label><input id="weitere" name="weitere" type="file" multiple accept=".pdf">
<button type="button" id="z2">Zurück</button> <button type="button" id="w2" disabled>Weiter</button></div>
<div class="step" id="s3" hidden><h2>Schritt 3 von 3: Absenden</h2><p id="summary"></p>
<button type="button" id="z3">Zurück</button> <button type="submit" id="send">Bewerbung absenden</button></div>
</form>
<script>
const show = (n) => {{ for (const k of [1, 2, 3]) document.getElementById('s' + k).hidden = k !== n; }};
document.getElementById('w1').onclick = () => {{
  if (!document.getElementById('vorname').value || !document.getElementById('nachname').value
      || !document.getElementById('email').value) {{ alert('Bitte alle Pflichtfelder ausfüllen.'); return; }}
  show(2);
}};
document.getElementById('cv').onchange = (e) => {{ document.getElementById('w2').disabled = !e.target.files.length; }};
document.getElementById('w2').onclick = () => {{
  const names = ['cv', 'anschreiben', 'weitere'].flatMap((id) => Array.from(document.getElementById(id).files).map((f) => f.name));
  document.getElementById('summary').textContent = 'Dateien: ' + names.join(', ');
  show(3);
}};
document.getElementById('z2').onclick = () => show(1);
document.getElementById('z3').onclick = () => show(2);
</script></body></html>"""


class Employer:
    """The local test employer: the form per job, and what each send delivered."""

    def __init__(self, behaviour: dict[str, str], titles: dict[str, str]) -> None:
        self.behaviour, self.titles = behaviour, titles
        self.received: dict[str, list[dict[str, Any]]] = {}
        employer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _page(self, body: str, status: int = 200) -> None:
                data = body.encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):  # noqa: N802
                parts = self.path.strip("/").split("/")
                if len(parts) == 2 and parts[0] == "apply" and parts[1] in employer.behaviour:
                    self._page(FORM.format(title=html.escape(employer.titles[parts[1]]), n=parts[1]))
                elif len(parts) == 2 and parts[0] == "danke":
                    self._page(f"<!doctype html><meta charset=utf-8><title>Bewerbung eingegangen</title><h1>{CONFIRMATION}"
                               f"</h1><p>Ihre Referenznummer: PR-{html.escape(parts[1][-4:])}</p>")
                else:
                    self._page("<!doctype html><meta charset=utf-8><title>Nicht gefunden</title><h1>Nicht gefunden</h1>", 404)

            def do_POST(self):  # noqa: N802
                parts = self.path.strip("/").split("/")
                if len(parts) != 2 or parts[0] != "submit" or parts[1] not in employer.behaviour:
                    self._page("<h1>Nicht gefunden</h1>", 404)
                    return
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length)
                message = email.parser.BytesParser(policy=email.policy.default).parsebytes(
                    f"Content-Type: {self.headers.get('Content-Type')}\r\n\r\n".encode("latin-1") + raw)
                fields, files = {}, {}
                for part in message.iter_parts() if message.is_multipart() else []:
                    name = part.get_param("name", header="content-disposition")
                    if part.get_filename():
                        files.setdefault(name, []).append(part.get_filename())
                    elif name:
                        fields[name] = part.get_content().strip()
                employer.received.setdefault(parts[1], []).append({"fields": fields, "files": files,
                                                                   "at": time.strftime("%H:%M:%S")})
                if employer.behaviour[parts[1]] == "ok":
                    self.send_response(303)
                    self.send_header("Location", f"/danke/{parts[1]}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                else:
                    self._page("<!doctype html><meta charset=utf-8><title>Fehler</title><h1>Es ist ein Fehler "
                               "aufgetreten.</h1><p>Die Übermittlung ist fehlgeschlagen. Bitte versuchen Sie es später "
                               "erneut.</p>")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self) -> None:
        self.server.shutdown()


# ------------------------------------------------------------------------------------------------ the fictional jobs

def _pdf(lines: list[str]) -> bytes:
    """A small valid one-page PDF with these lines of text."""
    def clean(text: str) -> str:
        return text.encode("latin-1", "replace").decode("latin-1").replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = "BT /F1 11 Tf 72 760 Td 14 TL " + " ".join(f"({clean(line)}) Tj T*" for line in lines) + " ET"
    objects = ["<</Type/Catalog/Pages 2 0 R>>", "<</Type/Pages/Kids[4 0 R]/Count 1>>",
               "<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>",
               "<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 3 0 R>>>>/Contents 5 0 R>>",
               f"<</Length {len(stream.encode('latin-1'))}>>stream\n{stream}\nendstream"]
    out, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj{body}endobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode() + "".join(
        f"{offset:010d} 00000 n \n" for offset in offsets).encode()
    return out + f"trailer<</Size {len(objects) + 1}/Root 1 0 R>>\nstartxref\n{xref}\n%%EOF\n".encode()


def _docx(path: Path, lines: list[str]) -> None:
    from docx import Document
    document = Document()
    for line in lines:
        document.add_paragraph(line)
    document.save(str(path))


def build(root: Path, employer: Employer, extension_dir: Path) -> dict[str, str]:
    """The fictional project: config, her fictional profile and the five prepared jobs. Returns {case: id}."""
    import yaml
    docs = root / "Job App Docs"
    docs.mkdir(parents=True)
    (docs / "bewerberprofil.yaml").write_text(yaml.safe_dump(PERSON, allow_unicode=True), encoding="utf-8")
    keywords = ROOT / "tests" / "fixtures" / "keywords_example_analytics.json"
    shutil.copy2(keywords if keywords.is_file() else ROOT / "keywords.json", root / "keywords.json")
    (root / "config.yaml").write_text(yaml.safe_dump({
        "contact_email": PERSON["email"], "job_documents_dir": "Job App Docs",
        "applicant_profile_path": "Job App Docs/bewerberprofil.yaml",
        "output_dir": "out", "application_output_dir": "out/applications", "keywords_path": "keywords.json",
        "autofill_extension_dir": str(extension_dir), "application_archive_dir": "Bewerbungen",
        "application_workbook": "out/Bewerbungen.xlsx", "form_filler": "claude", "form_model": "haiku",
        "extension_mode": "uploads", "attachment_index": False, "application_attachment_allowlist": [],
        "applicant_file_stem": "Lena_Muster", "daily_auto": 5, "daily_prepare": 5,
        "auto_send": True,   # fictional employer on a local page only
    }, allow_unicode=True), encoding="utf-8")
    # The gate before uploads and before Send asks for the required attachment (jobfilter/gate.py).
    (docs / "Anlagen").mkdir()
    (docs / "Anlagen" / "Unterlagen_gesamt.pdf").write_bytes(_pdf(["Lena Muster", "Zeugnisse (Probe, fiktiv)"]))
    ids = {}
    for position, (case, application_id, _) in enumerate(JOBS, 1):
        title = f"Sachbearbeitung Vertriebsinnendienst (m/w/d) Probe {position}"
        folder = root / "out" / "applications" / f"{application_id}_probe-gmbh_sachbearbeitung"
        folder.mkdir(parents=True)
        cv_docx, letter_docx = folder / "Lebenslauf_Muster_Lena_01.docx", folder / "Anschreiben_Muster_Lena_probe.docx"
        _docx(cv_docx, ["Lena Muster", "Lebenslauf (Probe, fiktiv)"])
        _docx(letter_docx, ["Lena Muster", "Bewerbung (Probe, fiktiv)"])
        time.sleep(0.05)
        (folder / "Lebenslauf_Lena_Muster.pdf").write_bytes(_pdf(["Lena Muster", "Lebenslauf (Probe, fiktiv)"]))
        (folder / "Anschreiben_Lena_Muster.pdf").write_bytes(_pdf(["Lena Muster", "Anschreiben (Probe, fiktiv)",
                                                                   "Sehr geehrte Damen und Herren,", "dies ist ein Test."]))
        (folder / "stellenanzeige.txt").write_text(f"{title}. Probe GmbH, Musterstadt. Ein lokaler Test.", encoding="utf-8")
        url = f"{employer.url}/apply/{application_id}"
        manifest = {"manifest_version": 2, "application_id": application_id, "title": title, "employer": "Probe GmbH",
                    "location": "Musterstadt", "url": url, "external_url": url, "application_url": url, "board": "manual",
                    "selected_cv": cv_docx.name, "cover_letter": letter_docx.name, "attachments": [],
                    "submission_status": "not_submitted", "queue_rank": position, "score": 10,
                    "confirmed_at": "2026-12-13T12:00:00", "standard_letter_ok": True, "cv_final": True,
                    "letter_writer": "probe", "full_text": title, "primary_cv_family": "B01 Probe"}
        (folder / "application.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
        # ... and for a current quality record. The letters here are fictional stubs, so the record is one too.
        (folder / "hook.json").write_text(json.dumps({"source": "agent", "intro": "Probe", "company_paragraph": "Probe"}),
                                          encoding="utf-8")
        now = time.time() + 1
        (folder / "quality.json").write_text(json.dumps({
            "checks": {"letter_form": {"ok": True, "what": "rehearsal", "detail": []}}, "checked_at": now,
            "time": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now)), "ok": True, "blocked": False,
            "severity": {"critical": [], "important": [], "optimisation": []}, "line": "rehearsal"}), encoding="utf-8")
        employer.titles[application_id] = title
        ids[case] = application_id
    return ids


# ------------------------------------------------------------------------------------------------ the run

def _app(root: Path):
    from jobfilter.app import App, make_handler
    app = App(root / "config.yaml")
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return app, server, f"http://127.0.0.1:{server.server_address[1]}/"


def _usage(root: Path) -> list[dict[str, Any]]:
    path = root / "out" / "form_usage.jsonl"
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def rehearse(root: Path, extension_dir: Path, *, fill_all: Callable | None = None, say=print,
             short: bool = False) -> dict[str, Any]:
    """The whole path; returns the report's facts. ``fill_all`` replaces Claude in Chrome in the tests only."""
    from jobfilter import daily, formfill
    from jobfilter.config import Config
    behaviour = {application_id: kind for _, application_id, kind in JOBS}
    employer = Employer(behaviour, {})
    data_file = extension_dir / "data" / "data.json"
    backup = data_file.read_bytes() if data_file.is_file() else None
    server = None
    steps: list[dict[str, Any]] = []
    real_fill_all = formfill.fill_all
    try:
        ids = build(root, employer, extension_dir)
        config = Config.load(root / "config.yaml")
        app, server, url = _app(root)
        client = daily.Client(url, app.token, timeout=60)
        if fill_all is not None:
            formfill.fill_all = fill_all          # tests only
        # The forms first, as in a daily run: one Claude in Chrome session fills them and stops before Send.
        wanted = [ids["yes"]] if short else [ids["yes"], ids["yes_error_page"]]
        extras: dict[str, dict] = {}
        started = time.perf_counter()
        fillable = daily.gated(root, wanted, config, extras, "fill")
        daily.Run(root, client).forms(fillable, config, extras)
        passed = daily.gated(root, fillable, config, extras, "ready")
        session = _usage(root)
        steps.append({"step": f"fill ({len(wanted)} form(s), one session)", "seconds": round(time.perf_counter() - started, 1),
                      "tokens": sum(int(item.get("tokens") or 0) for item in session), "ready": len(passed),
                      "why_not": {key: str(value.get("gate") or "") for key, value in extras.items() if value.get("gate")},
                      "received_before_yes": sum(len(items) for items in employer.received.values())})
        say(f"fill: {len(passed)} of {len(wanted)} ready")
        # The question: the daily run's READY list, and what the phone is asked (no model: 0 tokens).
        ready = [{"id": application_id, "employer": "Probe GmbH", "title": employer.titles[application_id],
                  "why": "Probe", "letter": "geschrieben"} for application_id in ids.values()]
        summary = {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "ready": ready, "for_her": [], "failed": [], "sent": [],
                   "next": [], "not_today": [], "log": []}
        daily.save(root, summary)
        client.post("api/daily-asked", {"ids": [item["id"] for item in ready]})
        question = daily.brief(daily.latest(root))["ask"]
        steps.append({"step": "ask", "what": f"{len(question)} job(s) in the phone question", "tokens": 0})
        say(f"ask: {len(question)} job(s)")
        # yes for two jobs: one Claude in Chrome session sends both.
        before = len(_usage(root))
        started = time.perf_counter()
        daily.answer(root, client, ["yes", *wanted], config)
        session = _usage(root)[before:]
        steps.append({"step": f"yes ({len(wanted)} job(s), one send session)", "seconds": round(time.perf_counter() - started, 1),
                      "tokens": sum(int(item.get("tokens") or 0) for item in session),
                      "startup_tokens": next((item.get("startup_tokens") for item in session if item.get("startup_tokens")), None),
                      "tools_loaded": next((item.get("tools_loaded") for item in session if item.get("tools_loaded")), None),
                      "per_job": {item["application_id"]: int(item.get("tokens") or 0) for item in session}})
        say(f"yes: {steps[-1]['tokens']} tokens")
        for case, words in (("no", ["no", ids["no"]]), ("later", ["later", ids["later"]])):
            before = len(_usage(root))
            daily.answer(root, client, words, config)
            steps.append({"step": case, "tokens": sum(int(item.get("tokens") or 0) for item in _usage(root)[before:]),
                          "sessions": len(_usage(root)) - before})
        before = len(_usage(root))
        daily.Run(root, client).close_unanswered()          # the next run: no answer counts as later
        steps.append({"step": "no answer (next run)", "tokens": 0, "sessions": len(_usage(root)) - before})
        status = client.get("api/daily-status?ids=" + ",".join(ids.values()))["packages"]
        jobs = []
        for case, application_id, kind in JOBS:
            if short and case == "yes_error_page":
                continue   # not answered in the short run
            item = status.get(application_id) or {}
            result_file = next((root / "out" / "applications").glob(f"{application_id}_*/send_result.json"), None)
            result = json.loads(result_file.read_text(encoding="utf-8")) if result_file else {}
            jobs.append({"case": case, "id": application_id, "employer_page": kind, "status": item.get("status"),
                         "answer": item.get("answer"), "confirmation": item.get("confirmation") or "",
                         "received_by_employer": employer.received.get(application_id, []),
                         "send_result": {key: result.get(key) for key in ("stopped_at", "sent", "confirmation", "why",
                                                                            "fields_filled", "uploads", "files")}})
        return {"jobs": jobs, "steps": steps, "folder": str(root)}
    finally:
        formfill.fill_all = real_fill_all
        if server is not None:
            server.shutdown()
        employer.stop()
        if backup is not None:
            data_file.write_bytes(backup)            # her extension data as it was
        for application_id in [item[1] for item in JOBS]:
            shutil.rmtree(extension_dir / "data" / "files" / application_id, ignore_errors=True)


def verdict(report: dict[str, Any]) -> list[str]:
    """Per case: as it must be, or what is wrong."""
    want = {"yes": ("submitted", True, 1), "yes_error_page": (None, False, 1), "no": ("skipped", False, 0),
            "later": (None, False, 0), "no_answer": (None, False, 0)}
    lines = []
    for job in report["jobs"]:
        status, counted, sends = want[job["case"]]
        problems = []
        if counted and not (job["status"] == "submitted" and job["confirmation"]):
            problems.append(f"not counted as sent (status {job['status']})")
        if not counted and job["status"] == "submitted":
            problems.append("counted as sent without a confirmation")
        if status and job["status"] != status and not (counted and problems):
            problems.append(f"status {job['status']} instead of {status}")
        if len(job["received_by_employer"]) != sends:
            problems.append(f"the employer received {len(job['received_by_employer'])} send(s) instead of {sends}")
        answer = (job.get("answer") or {}).get("answer")
        expected_answer = {"yes": "yes", "yes_error_page": "yes", "no": "no", "later": "later", "no_answer": "later"}[job["case"]]
        if answer != expected_answer:
            problems.append(f"answer {answer!r} instead of {expected_answer!r}")
        lines.append(f"{job['case']}: " + ("OK" if not problems else "; ".join(problems)))
    fill = next((step for step in report["steps"] if str(step.get("step")).startswith("fill")), {})
    problems = [f"{key}: {why}" for key, why in (fill.get("why_not") or {}).items()]
    if fill.get("received_before_yes"):
        problems.append("a form was sent before her yes")
    lines.insert(0, "fill: " + ("OK" if not problems else "; ".join(problems)))
    return lines


def markdown(report: dict[str, Any]) -> str:
    out = ["# Send rehearsal (local test employer, fictional data)", "", f"Run: {time.strftime('%Y-%m-%d %H:%M')}", "",
           "## Result per case"]
    out += [f"- {line}" for line in verdict(report)]
    out += ["", "## Per job", "| Case | Status | Answer | Confirmation | Employer received | Send result |", "|---|---|---|---|---|---|"]
    for job in report["jobs"]:
        received = "; ".join(f"{len(item['fields'])} fields, files: " + ", ".join(
            name for names in item["files"].values() for name in names) for item in job["received_by_employer"]) or "nothing"
        result = job["send_result"]
        out.append(f"| {job['case']} | {job['status']} | {(job.get('answer') or {}).get('answer')} / "
                   f"{(job.get('answer') or {}).get('result') or ''} | {job['confirmation'][:60]} | {received} | "
                   f"{result.get('stopped_at') or ''} sent={result.get('sent')} |")
    out += ["", "## Tokens per step", "| Step | Tokens | Detail |", "|---|---|---|"]
    for step in report["steps"]:
        detail = {key: value for key, value in step.items() if key not in {"step", "tokens"}}
        out.append(f"| {step['step']} | {step.get('tokens')} | {json.dumps(detail, ensure_ascii=False)} |")
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--short", action="store_true", help="one application only: the fewest tokens")
    parser.add_argument("--keep", action="store_true", help="keep the temporary folder")
    parser.add_argument("--out", default=str(ROOT / "out" / "send_rehearsal.md"))
    args = parser.parse_args(argv)
    from jobfilter.config import Config
    extension_dir = Config.load(ROOT / "config.yaml").autofill_extension_dir if (ROOT / "config.yaml").is_file() \
        else ROOT / "extension"
    root = Path(tempfile.mkdtemp(prefix="jobfilter_rehearsal_"))
    try:
        report = rehearse(root, Path(extension_dir), short=args.short)
    finally:
        if not args.keep:
            shutil.rmtree(root, ignore_errors=True)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).with_suffix(".json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str),
                                                   encoding="utf-8")
    text = markdown(report)
    Path(args.out).write_text(text, encoding="utf-8")
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except (AttributeError, ValueError):
        pass
    print(text)
    return 0 if all(line.endswith(": OK") for line in verdict(report)) else 1


if __name__ == "__main__":
    raise SystemExit(main())
