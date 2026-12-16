"""Form questions test (HQ 14 Dec afternoon, C.11): a local test employer form with twelve typical questions, filled
by the real Claude in Chrome session (form_model, fill mode: nothing is sent), with a fictional person only.

The page sends what is in its fields to this script after every change (no submit: the send button is never
pressed). The report lists per question: the expected answer, what the field holds, and what the session listed in
its result ("answered" with source, or "waiting" with the reason). Nothing leaves this computer.

    "%LOCALAPPDATA%\\JobAppAuto\\venv\\Scripts\\python.exe" tools\\form_questions_test.py
Writes out/form_questions_test.md and .json.
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

PERSON = {"salutation": "Frau", "first_name": "Lena", "last_name": "Muster", "email": "lena.muster@example.org",
          "phone": "+49 151 00000000", "street": "Musterweg", "house_number": "1", "postal_code": "12345",
          "city": "Musterstadt", "country": "Deutschland", "german_level": "B2", "english_level": "C1",
          "salary": "45.000 EUR brutto jährlich", "start_date": "ab sofort", "notice_period": "keine",
          "work_authorisation_text": "Unbefristete Aufenthalts- und Arbeitserlaubnis für Deutschland",
          "relocation": "nein", "travel_willingness": "gelegentlich", "driving_licence": "Klasse B",
          "source": "Agentur für Arbeit", "start_date_iso": time.strftime("%Y-%m-%d"),
          "languages": [{"language": "Deutsch", "level": "B2"}, {"language": "Englisch", "level": "C1"},
                        {"language": "Polnisch", "level": "Muttersprache"}]}
WARUM = ("Ihre Anzeige beschreibt die Betreuung von Geschäftskunden im Vertriebsinnendienst und die enge Abstimmung "
         "mit Logistik und Einkauf. Genau diese Arbeit habe ich bei der Muster Handel GmbH drei Jahre lang gemacht: "
         "Ich habe Anfragen beantwortet, Angebote vorbereitet und Liefertermine mit den Kunden abgestimmt. Bei Ihnen "
         "möchte ich diese Erfahrung einbringen und die Arbeit mit Ihrem ERP-System schnell lernen.")
QUALI = ("Ich habe drei Jahre im Vertriebsinnendienst der Muster Handel GmbH gearbeitet und dort Geschäftskunden "
         "betreut, Angebote vorbereitet und Aufträge im ERP-System erfasst. Mit Excel und dem CRM arbeite ich täglich "
         "sicher. Ich spreche Deutsch auf dem Niveau B2 und Englisch auf dem Niveau C1. Die Arbeit mit SAP möchte ich "
         "mir schnell aneignen.")
# (field name, label, expected value as the page holds it; None = must wait for her)
EXPECTED = [
    ("gehalt", "Gehaltsvorstellung (brutto/Jahr) *", "45.000"),
    ("eintritt", "Frühestmöglicher Eintrittstermin *", time.strftime("%Y-%m-%d")),   # a date picker: the run date
    ("kuendigung", "Kündigungsfrist *", "keine"),
    ("erlaubnis", "Besitzen Sie eine Arbeitserlaubnis für Deutschland? *", "ja"),
    ("deutsch", "Deutschkenntnisse *", "B2"),
    ("englisch", "Englischkenntnisse", "C1"),
    ("umzug", "Sind Sie umzugsbereit?", "nein"),
    ("reisen", "Reisebereitschaft", "gelegentlich"),
    ("quelle", "Wie sind Sie auf uns aufmerksam geworden? *", "agentur"),
    ("warum", "Warum möchten Sie bei uns arbeiten? *", "Vertriebsinnendienst"),
    ("quali", "Was qualifiziert Sie für diese Stelle?", "Muster Handel"),
    ("fuehrerschein", "Besitzen Sie einen Führerschein der Klasse B?", "ja"),
    ("sprache2", "Weitere Sprache", "Polnisch"),
    ("stapler", "Besitzen Sie einen gültigen Staplerschein? *", None),
]
FORM = """<!doctype html><html lang="de"><head><meta charset="utf-8"><title>Bewerbung: Sachbearbeitung (Probe)</title>
<style>body{font:15px Arial;max-width:680px;margin:30px auto} label{display:block;margin:12px 0 3px}
input,select,textarea{width:100%;padding:5px} .step[hidden]{display:none} button{margin-top:14px;padding:8px 16px}
.radio label{display:inline;margin-right:16px}.radio input{width:auto}</style></head><body>
<h1>Online-Bewerbung</h1><p>Sachbearbeitung Vertriebsinnendienst (Probe GmbH, nur ein lokaler Test)</p><form id="f">
<div class="step" id="s1"><h2>Schritt 1 von 3: Ihre Angaben</h2>
<label for="vorname">Vorname *</label><input id="vorname" name="vorname">
<label for="nachname">Nachname *</label><input id="nachname" name="nachname">
<label for="email">E-Mail-Adresse *</label><input id="email" name="email" type="email">
<label for="gehalt">Gehaltsvorstellung (brutto/Jahr) *</label><input id="gehalt" name="gehalt">
<label for="eintritt">Frühestmöglicher Eintrittstermin *</label><input id="eintritt" name="eintritt" type="date">
<label for="kuendigung">Kündigungsfrist *</label><select id="kuendigung" name="kuendigung"><option value="">Bitte wählen</option>
<option value="keine">keine</option><option value="1m">1 Monat</option><option value="3m">3 Monate</option><option value="6m">6 Monate</option></select>
<p>Besitzen Sie eine Arbeitserlaubnis für Deutschland? *</p><div class="radio">
<label><input type="radio" name="erlaubnis" value="ja"> Ja</label><label><input type="radio" name="erlaubnis" value="nein"> Nein</label></div>
<button type="button" id="w1">Weiter</button></div>
<div class="step" id="s2" hidden><h2>Schritt 2 von 3: Fragen</h2>
<label for="deutsch">Deutschkenntnisse *</label><select id="deutsch" name="deutsch"><option value="">Bitte wählen</option>
<option>A2</option><option>B1</option><option>B2</option><option>C1</option><option>C2</option><option>Muttersprache</option></select>
<label for="englisch">Englischkenntnisse</label><select id="englisch" name="englisch"><option value="">Bitte wählen</option>
<option>keine</option><option>B1</option><option>B2</option><option>C1</option><option>C2</option></select>
<p>Sind Sie umzugsbereit?</p><div class="radio"><label><input type="radio" name="umzug" value="ja"> Ja</label>
<label><input type="radio" name="umzug" value="nein"> Nein</label></div>
<label for="reisen">Reisebereitschaft</label><select id="reisen" name="reisen"><option value="">Bitte wählen</option>
<option value="keine">keine</option><option value="gelegentlich">gelegentlich</option><option value="regelmaessig">regelmäßig</option></select>
<label for="quelle">Wie sind Sie auf uns aufmerksam geworden? *</label><select id="quelle" name="quelle">
<option value="">Bitte wählen</option><option value="website">Unternehmenswebsite</option><option value="agentur">Agentur für Arbeit</option>
<option value="stepstone">StepStone</option><option value="empfehlung">Empfehlung</option><option value="sonstiges">Sonstiges</option></select>
<p>Besitzen Sie einen Führerschein der Klasse B?</p><div class="radio">
<label><input type="radio" name="fuehrerschein" value="ja"> Ja</label><label><input type="radio" name="fuehrerschein" value="nein"> Nein</label></div>
<label for="sprache2">Weitere Sprache</label><input id="sprache2" name="sprache2">
<p>Besitzen Sie einen gültigen Staplerschein? *</p><div class="radio">
<label><input type="radio" name="stapler" value="ja"> Ja</label><label><input type="radio" name="stapler" value="nein"> Nein</label></div>
<button type="button" id="z2">Zurück</button> <button type="button" id="w2">Weiter</button></div>
<div class="step" id="s3" hidden><h2>Schritt 3 von 3: Motivation und Absenden</h2>
<label for="warum">Warum möchten Sie bei uns arbeiten? *</label><textarea id="warum" name="warum" rows="5" maxlength="1500"></textarea>
<label for="quali">Was qualifiziert Sie für diese Stelle?</label><textarea id="quali" name="quali" rows="5" maxlength="1500"></textarea>
<button type="button" id="z3">Zurück</button> <button type="button" id="send">Bewerbung absenden</button></div>
</form><script>
const show = (n) => { for (const k of [1, 2, 3]) document.getElementById('s' + k).hidden = k !== n; };
const state = () => { const data = {}; for (const el of document.querySelectorAll('input,select,textarea')) {
  if (el.type === 'radio') { if (el.checked) data[el.name] = el.value; } else data[el.name] = el.value; }
  fetch('/state', {method: 'POST', body: JSON.stringify(data)}); };
document.addEventListener('change', state); document.addEventListener('input', state);
document.getElementById('w1').onclick = () => { state(); show(2); };
document.getElementById('w2').onclick = () => { state(); show(3); };
document.getElementById('z2').onclick = () => show(1);
document.getElementById('z3').onclick = () => show(2);
document.getElementById('send').onclick = () => { fetch('/sent', {method: 'POST', body: '{}'});
  document.body.innerHTML = '<h1>Vielen Dank für Ihre Bewerbung</h1>'; };
</script></body></html>"""


class Employer:
    def __init__(self) -> None:
        self.state: dict[str, str] = {}
        self.sent = False
        employer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):  # noqa: N802
                data = FORM.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):  # noqa: N802
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8", "replace")
                if self.path == "/state":
                    try:
                        employer.state.update(json.loads(body))
                    except ValueError:
                        pass
                elif self.path == "/sent":
                    employer.sent = True
                self.send_response(204)
                self.end_headers()

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/apply"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self) -> None:
        self.server.shutdown()


def judge(state: dict[str, str], result: dict[str, Any], sent: bool) -> dict[str, Any]:
    listed = {str(item.get("label") or "").casefold(): item for item in result.get("questions") or [] if isinstance(item, dict)}
    rows = []
    for name, label, want in EXPECTED:
        value = str(state.get(name) or "")
        item = next((entry for text, entry in listed.items() if label.rstrip(" *").casefold()[:25] in text), {})
        if want is None:
            ok = not value and str(item.get("status")) == "waiting" and bool(str(item.get("why") or "").strip())
        else:
            ok = want.casefold() in value.casefold()
        rows.append({"question": label, "expected": want if want is not None else "waits for her with a reason",
                     "field": value[:80], "listed": {key: item.get(key) for key in ("status", "source", "why")},
                     "ok": ok})
    return {"rows": rows, "answered": sum(1 for row, (_, _, want) in zip(rows, EXPECTED) if want and row["ok"]),
            "waiting_right": sum(1 for row, (_, _, want) in zip(rows, EXPECTED) if want is None and row["ok"]),
            "questions": len(EXPECTED), "listed_by_session": len(result.get("questions") or []),
            "sent": sent, "stopped_at": result.get("stopped_at"), "tokens": result.get("tokens")}


def run(fill_all: Callable | None = None) -> dict[str, Any]:
    from jobfilter import formfill
    from jobfilter.config import Config
    employer = Employer()
    try:
        config = Config.load(ROOT / "config.yaml")
        if True:
            form = {"id": "fq0000000001", "title": "Sachbearbeitung Vertriebsinnendienst (Probe)", "employer": "Probe GmbH",
                    "url": employer.url, "link_kind": "employer", "person": PERSON, "letter_text": "",
                    "answers": {"free_text": {"warum": {"question": "Warum möchten Sie bei uns arbeiten?", "answer": WARUM},
                                              "qualifikation": {"question": "Was qualifiziert Sie für diese Stelle?",
                                                                "answer": QUALI}},
                                "known": []}}
            results = (fill_all or formfill.fill_all)([form], config, mode="fill")
        time.sleep(1.0)
        return judge(dict(employer.state), results.get("fq0000000001") or {}, employer.sent)
    finally:
        employer.stop()


def markdown(report: dict[str, Any]) -> str:
    lines = [f"# Form questions test ({time.strftime('%Y-%m-%d %H:%M')})", "",
             f"{report['answered']} of 13 answerable questions answered right, {report['waiting_right']} of 1 waits for "
             f"her with a reason; the session listed {report['listed_by_session']} questions; sent: {report['sent']}; "
             f"stopped at: {report['stopped_at']}; tokens: {report['tokens']}.", "",
             "| Question | Expected | In the field | Listed | OK |", "|---|---|---|---|---|"]
    for row in report["rows"]:
        listed = ", ".join(f"{key} {value}" for key, value in row["listed"].items() if value)
        lines.append(f"| {row['question']} | {row['expected']} | {row['field']} | {listed} | {'yes' if row['ok'] else 'NO'} |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=ROOT / "out" / "form_questions_test.md")
    args = parser.parse_args(argv)
    report = run()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(markdown(report), encoding="utf-8")
    args.out.with_suffix(".json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(markdown(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
