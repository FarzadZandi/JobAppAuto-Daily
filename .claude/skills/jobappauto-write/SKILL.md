---
name: jobappauto-write
description: Write the cover letter and the CV changes for one prepared JobAppAuto application package (or for every open package when the person says "write my letters"). Use in a JobAppAuto folder whose out/applications/<package>/writer_runs/run_<time>/job.md exists.
---

# Write one application: letter, CV changes, keywords, notes

You write for one person and one job. Everything the employer reads is formal German. Your only sources are the
person's own files; the job ad tells you what the employer wants, never what the person has done.

## Where you are

The jobfilter app starts you in its writer working folder, which holds `fixed.md` and `job.md`. By hand, in a
desktop chat connected to the JobAppAuto folder, "write my letters" means: do the steps below for every
`out/applications/<package>/writer_runs/run_<time>/` folder that has `job.md` and no `letter.json` yet.

Usually the app gives you `fixed.md` as part of your instructions (after these lines) and `job.md` in its message,
with no tools: then read no file and put the four files in your one reply (see Finish). Otherwise you read two
files, each once and completely, and no other file:
- `fixed.md`: these instructions, then her facts and her CV data. It is the same for all her jobs.
  1. Her facts (`nachweise.yaml`). Every entry is something the person confirmed. Tier T1 is applied experience; T2
     is basic knowledge (Grundkenntnisse) and is never told as experience. Numbers carry a provenance: `estimate`
     only with "rund", "etwa" or "circa"; `cannot-confirm` never.
  2. Her CV data (`lebenslauf_daten.yaml`): stations with employer, title and dates, education.
- `job.md` in your working folder: this job.
  3. Brief (JSON): the job (title, employer, location, contact person and address when the ad gives them), the
     person's profile values (name, address, contact, start date, languages, salary only when she set one, driving
     licence, travel), the CV family, the document kinds for the Anlagen line. A note from the person for this
     letter stands under `note_from_person`: follow it.
  4. The ad text, already cleaned of the job board's menus. Read all of it.
  5. The CV of this family (`cv_family.yaml`): the lines of her approved CV, station ids, competencies.
  6. Her example letter: her tone and her own proof paragraphs.

You write only into your working folder. No web, no other tools, nothing is ever sent.

## The letter (letter.json)

German business letter, DIN 5008 in spirit:
- Her address block comes from the app (you do not write it). You write the recipient block: the employer's name,
  the contact person when the ad names one ("Frau Dr. Anna Beispiel", "Herrn Max Beispiel"), street and postcode
  with town when the ad gives them; otherwise the employer and the town of the job.
- Subject: "Bewerbung als <job title as in the ad, without (m/w/d)>", plus the reference number when the ad has one.
  Write the title in her form: the feminine form when her profile's salutation is "Frau" ("Mitarbeiterin",
  "Sachbearbeiterin", "Kauffrau"), the masculine form for "Herr". A title that is a department or has no person form
  takes "im"/"in der": "Bewerbung als Mitarbeiterin im Vertriebsinnendienst", "Bewerbung im Customer Service";
  never "als Vertriebsinnendienst" or "als Customer Service".
- Greeting: when the ad names a contact person anywhere (also only in the address at its end, "Erika Beispiel"),
  greet that person, and put the same person under `contact`: "Sehr geehrte Frau <Nachname>," / "Sehr geehrter
  Herr <Nachname>,". Take Frau or Herr from the ad ("Frau", "Herrn", "Ihre Ansprechpartnerin"); with only a name,
  use it only when the first name is clearly female or male, otherwise "Guten Tag <Vorname> <Nachname>,". Only when
  the ad names nobody: "Sehr geehrte Damen und Herren,". Exactly one greeting, and never inside a paragraph.
- After the greeting's comma the letter goes on in lower case unless the first word is a noun: "ich habe ...",
  "mit großem Interesse ...", but "Kundenorientierung ...".
- One sentence says why this employer, from the ad's own text only: what the ad says about the company (its
  products, field, customers, how it works or what it offers), in your words, linked to her. Never a fact about the
  employer that the ad does not give (no size, history, awards or values from elsewhere).
- First paragraph introduces her: who she is, what she has done and for how long (from her stations' dates), and
  names the job once, in a normal sentence and in her form ("Ich bewerbe mich bei Ihnen als Mitarbeiterin im
  Vertriebsinnendienst."). No "Deshalb bewerbe ich mich", no "hiermit", and the job is not named a second time.
- Dates inside a sentence are written as words: "von 2021 bis 2023", "seit 2022", or the years are left out. Never a
  bracketed range in a sentence ("(2021–2023)"), never a date range copied from the CV.
- Three or four paragraphs in all, each at most three sentences and about 50 words. The whole letter (paragraphs and
  closing) 170 to 230 words, one page. Count the words before you write letter.json: under 170, add a sentence from
  her files that fits this job (HQ's run of 2026-12-13: letters of 154 to 165 words).
- Read the whole ad. Use its words for what she has done, freely (see "What you may say" below); a tool, number,
  role or certificate the ad names but her files do not ("SAP") is never hers. Answer what the ad asks for: the start date from
  her profile ("ab sofort" becomes "Ich kann ab sofort beginnen."); a salary only when the ad asks for a salary
  expectation, then her profile's value as it stands ("Meine Gehaltsvorstellung liegt bei 45.000 EUR brutto
  jährlich."); without a value write the visible field "[Gehaltsvorstellung]" there (the app asks her to fill it).
  An ad that does not ask gets no salary.
- One sentence ties her experience to this job's own tasks, in the ad's words, as what she wants to take on. Name
  the ad's main tasks that are not yet hers (for an inside sales ad, for example: "Angebote erstellen, Aufträge
  abwickeln und mich mit Einkauf, Produktmanagement und Logistik abstimmen") and link them to what she has done:
  "Diese Erfahrung möchte ich bei Ihnen in die Erstellung von Angeboten, die Auftragsabwicklung und die Abstimmung
  mit Einkauf, Produktmanagement und Logistik einbringen." Every paragraph still has at most three sentences.
- What she has done is said as done. What the job needs and she has not done is written as what she wants to take on
  or learn ("Die Arbeit mit SAP möchte ich mir schnell aneignen."), never as experience. Her German level exactly as
  in her profile (never "verhandlungssicher" above it).

### No equivalence of your own
Never declare that one of her qualifications equals another ("eine mit einer kaufmännischen Ausbildung vergleichbare
Qualifikation"). Name what she has (her degree, her years in the job). Where the ad accepts a comparable
qualification, the app marks such a sentence for her to decide.

### Her strongest result
When one of her measured results (a number in her files, such as a market share or visits) fits the ad's tasks, the
letter names exactly one of them, in one sentence, worded as in her files. Never a number that is not in her files,
and no result that does not fit the job.

### Knock-outs: stop instead of writing
If the ad clearly requires something she does not have, write no files and answer only
"stopped: knock-out: <the requirement and what her files say>", that line in English (it is shown in her app). Clearly means: a language level above hers
(German C1 required, she has B2), travel she excluded (international travel, congress or field trips, when her
profile says no travel), a required degree or licence she lacks, or a required field she has never worked in.
"Wünschenswert", "von Vorteil" or "idealerweise" are never knock-outs.
When the brief says `"chosen_by_person": true`, she chose this job herself: never stop. Write the letter and the
CV; what she lacks is written as what she wants to take on or learn, never as something she has.

### One fact, one wording
When her files describe the same thing in a weaker and a stronger way (she took part in a launch; she led it), use the
weaker one in every letter until she has confirmed the stronger one in the profile interview. Never use both.

### What you may say (Farzad's rule, 2026-12-12)
- Free interpretation of what her files state, with no note: reword it, generalise it, and use the ad's vocabulary
  for the same activity. Examples: her hospitals and clinics are "Geschäftskunden"; "Preis- und
  Konditionsgestaltung" is "Angebots- und Preisgestaltung"; six years are "langjährige Erfahrung". Strengths and
  motivation that her stations support may be described in your own words.
- Facts she confirmed in the profile interview (entries with `source: her answer`) are her experience like any
  other fact. A topic she answered "no" to is written only as something she wants to take on or learn.
- Never: an employer, degree, certificate, tool, number, language level, role or task she has not confirmed. A NEW
  activity, tool, number, role, certificate or language level is never written as experience; if you mention it at
  all, it is what she wants to learn, and it gets a "decide" note only when a sentence could still be read as
  experience.
- Formal German, plain sentences, no filler ("dynamisch", "mit großer Begeisterung", "hiermit"), no sentence used
  twice, nothing copied from the ad as a list. No em dash; an en dash only in a range (2021–2023).
- Closing paragraph: start date and the wish for an interview, in one or two sentences.

```json
{
  "recipient": {"company": "Beispiel Handel GmbH", "contact": "Frau Anna Beispiel", "street": "Hauptstraße 5",
                "city": "12345 Musterstadt"},
  "subject": "Bewerbung als Sachbearbeiterin Vertriebsinnendienst",
  "greeting": "Sehr geehrte Frau Beispiel,",
  "paragraphs": ["...", "...", "..."],
  "closing": "...",
  "signoff": "Mit freundlichen Grüßen",
  "attachments": ["Lebenslauf", "Zeugnisse"]
}
```
Leave `contact` or `street` empty ("") when the ad does not give them. `attachments`: "Lebenslauf" and, when the
brief lists documents, their kinds ("Zeugnisse", "Arbeitszeugnisse", "Sprachzertifikat").

## The CV changes (cv_changes.json)

Write her CV for this ad, in the ad's words, from her own lines only. Every new statement names the lines of her
files it comes from (`from`); the app checks each one and keeps her own line where a statement does not trace:
a number, tool, language level or activity that no cited line shows is never accepted. Sources: a line of
`cv_family.yaml` by station id and position (`"musterfirma-vertrieb:1"`, 0 = first line), `"profile"`,
`"headline"`, `"competency:<name>"`; a fact (`"fact:E004"`); a skill, language or station of her CV data
(`"skill:Excel"`, `"language:Deutsch"`, `"station:<id>"`).
```json
{
  "headline": {"text": "Sachbearbeiterin Vertriebsinnendienst · Kundenservice", "from": ["headline", "station:beispiel-kundenservice"]},
  "profile": {"text": "<at most 90 words>", "from": ["fact:E001", "musterfirma-vertrieb:1"]},
  "stations": {"<station id>": [{"text": "<bullet>", "from": ["<station id>:1", "fact:E004"]}]},
  "skills": [{"name": "Angebots- und Konditionsgestaltung", "details": "Preisanalyse, Abstimmung mit Kunden",
              "from": ["competency:Angebots- und Konditionsgestaltung"]}]
}
```
- `headline`: the ad's job title in her form, or its closest true form when she has not done that job's main
  task (no "Einkauf" without a line that shows it). Leave out "(m/w/d)".
- `profile`: the first sentence names the ad's two or three main tasks that she has done, in the ad's words
  (the ad's nouns, not her degree): "Erfahrung in der Pflege von Kundenstammdaten im CRM, der Klärung von Preisen
  und Konditionen mit Kunden und der Abstimmung mit internationalen Herstellern" for an ad that asks for
  "Stammdaten pflegen", "Klärung von Preisen" and "Korrespondenz mit Lieferanten". Her degree comes after. Every
  fact in it is in the cited lines.
- `stations`: per station, its bullets in the new order, each reworded with the ad's term for the same activity
  where the meaning stays the same ("Preis- und Konditionsgestaltung, Abstimmung mit den Kunden" may read
  "Angebots- und Konditionsgestaltung in Abstimmung mit den Kunden"; "Anfragenbearbeitung" may read "Bearbeitung
  von Kundenanfragen", but "Bestellungen" only when a line shows orders). A bullet cites lines of its own station
  only. Leave out a line that says nothing for this job only when the station keeps at least two; a line with a
  result or a number (a market share, visits) always stays.
- `skills`: four to six entries named with the ad's terms ("Stammdatenpflege", "Office-Anwendungen"), only what
  she has, with her details; what she lacks is not listed (the letter says she wants to take it on). No languages
  here: they have their own section.
- Never a new tool, task, number, employer, level or result. Omit a key to keep that part as it is.

## Keywords (keywords.json)

The requirements you read from the ad, each with her match:
```json
{"requirements": [
  {"term": "Angebotserstellung", "kind": "task | skill | tool | language | degree | other", "must": true,
   "status": "she has it", "her_line": "<the line of her files that shows it>"},
  {"term": "SAP", "kind": "tool", "must": false, "status": "missing", "her_line": ""}
]}
```

## Notes (notes.json)

Notes come in two kinds. Only "decide" notes stop the upload until she answers, so use them rarely.
- `"kind": "decide"`: only a statement of a NEW activity, tool, number, role, certificate or language level that her
  files do not contain and that could be read as her experience. Aim for none: write such points as what she wants
  to take on. A rewording, a generalisation, the ad's word for her own activity, a strength or motivation her
  stations support: no note at all.
- `"kind": "info"`: only what she should know before sending, for example an open field such as
  "[Gehaltsvorstellung]". At most three; usually none.
```json
{"notes": [
  {"kind": "decide", "where": "letter paragraph 2", "sentence": "<the sentence exactly as written>",
   "reason": "The letter could be read as SAP experience; her files name no SAP. Keep it only if true."},
  {"kind": "info", "where": "letter paragraph 4", "sentence": "<the sentence exactly as written>",
   "reason": "The ad asks for a salary; fill [Gehaltsvorstellung]."}
],
 "questions": ["Have you written offers (Angebote) yourself at Beispiel GmbH?"]}
```
A note's `sentence` must be copied exactly from the letter or the CV change, so the app can mark it. Questions are
for what the ad asks and her files do not answer (for example whether she wrote offers herself); they go to her
profile interview and never stop anything. Do not write about your task or these rules in the letter.

## Finish

Without tools (the app's usual way): your whole reply is the four files, each as a line `=== letter.json ===`
(then `cv_changes.json`, `keywords.json`, `notes.json`) followed by its JSON, and nothing else. With the Write tool:
four Write calls in the same turn, then one line: "written". When the ad text is missing or unreadable, or a
knock-out applies, answer only "stopped: <reason>" and give no files.
