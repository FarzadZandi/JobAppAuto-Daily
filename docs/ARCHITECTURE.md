# Architecture

## Data flow

1. `runner.py` uses adapters in `jobfilter/adapters/` and the paced `Fetcher` to collect advertisements. `store.py` deduplicates them in the private SQLite database.
2. `scoring.py` applies deterministic rules from the configured keyword JSON. `export.py` writes dated run workbooks and the two current master workbooks in `out/`.
3. `manual_links.py` reads private pasted links, never fetches job-board pages, and sends unmatched links to the local paste queue.
4. `applications.py` queues the jobs of the formats in `application_formats` (full-time from `jobs_vollzeit.xlsx`, every other format from `jobs_other.xlsx`), selects a CV family, copies one CV DOCX into an application package, and records package state in `application.json`. The app reads manifests directly; no CSV or HTML queue is generated.
5. `claude_writer.py` may write checked job-specific letter sections through Claude Haiku. `applications.py` renders the final DOCX. No model submits forms or supplies unknown personal facts.
6. `autofill.py` converts current documents to PDF and publishes a bounded six-package window to `extension/data/`. Only the current package receives temporary combined PDFs. A large general attachment PDF is cached beside its private original as `_optimised.pdf`.
7. The Edge extension recognises an employer form, fills deterministic profile and answer-bank values, uploads allowed files, and stops for login, CAPTCHA, consent, open facts, review, and submission.
8. `archive.py` records the confirmed outcome, exact CV text, and exact cover-letter text in the private tracker and archives submitted documents.

## Plug-in points

Four places where new parts attach. Each describes what exists today; the roadmap (`docs/dev/ROADMAP.md`) says
which chat extended it. New parts were built behind a config setting, default off; each part below names its default
today (version 2.0).

### 1. Job sources

- Contract: `jobfilter/adapters/base.py`. An `Adapter` has a `name`, `host_patterns` and
  `requires_position_delay`, and implements `iter_listing(url, fetch, max_pages)` (yields `JobStub`: url, title,
  employer, location, posted date) and `parse_detail(text, url)` (returns `JobAd`: adds deadline, full text,
  employment type, raw metadata). `load_detail()` fetches the public detail page by default; sources that already
  deliver whole ads override it.
- Routing: `adapter_for_url()` in `adapters/__init__.py` picks the adapter by host (`ADAPTERS`) or by URL scheme
  (`company-ats://`, `job-import://`).
- Sources today: Bundesagentur für Arbeit (`urls.txt`; public JSON endpoint with HTML fallback,
  `arbeitsagentur_use_api`), company career feeds on Greenhouse, Lever, Ashby and SmartRecruiters
  (`companies.yaml`, `companies_enabled`), an authorised CSV export such as Indeed (`indeed_import_enabled`), and
  pasted links (`manual_links.py`: a job-board page is never fetched; the job is looked up in the Arbeitsagentur
  and company feeds, otherwise the person pastes the ad text).
- Around it: `runner.py` paces all requests through `Fetcher` (delays, batch pauses, retries), `store.py` skips
  ads already seen, `scoring.py` scores every ad, `export.py` writes the two job lists.
- A new source is one adapter plus its routing entry, with a saved page or feed in `tests/fixtures/` and a test
  in `tests/test_adapters.py`. Login walls and CAPTCHAs stay with the person.

### 2. Documents

- Inputs in `job_documents_dir` (`Job App Docs/`): one CV DOCX per family (file name ends in the family number,
  for example `_02.docx`), the letter template `Anschreiben*.docx`, the paragraph bank `anschreiben_bausteine.yaml`
  (two checked proof paragraphs per family) and `Attachements/` (only names in `application_attachment_allowlist`;
  residence documents only through `application_residence_attachment_names`).
- Attachment index (`attachments.py`, `tools/attachments.py`, guide stage 1): every file in `Attachements/` is read page
  by page; rules propose one entry per document (file, pages, category, kind, title, issuer, date, language) in
  `Job App Docs/anlagen.yaml`, the person decides unclear pages and confirms the list. Categories are the same for
  everyone: Zeugnisse und Zertifikate, Arbeitszeugnisse, Weitere Unterlagen, Ausweis und Aufenthaltstitel
  (restricted: no text kept, never read for the ledger, never in a combined file), CV and letter (never attachments).
  Stage 2 reads the confirmed documents through `tools/attachments.py text`; `check_nachweise.py --attachments` refuses
  a fact from an ID document. With the setting `attachment_index` (off in the code) the export builds one file per
  category, per pair and all combined (education first) from the confirmed entries instead of the allowlist, and
  publishes an ID document only when the person allowed it (`upload: true`); `rules.js` gives each category its
  field, the combined file to a form with one attachments field, an ID document only to a field that explicitly asks
  for it, and names in the panel every category no field took. An index that does not fit the folder is not used.
- Per job, `prepare_application_packages()` in `applications.py` builds the CV into the package (`cv_from_data`,
  on by default: from `lebenslauf_daten.yaml` and the family's selection file in `Job App Docs/lebenslauf_auswahl/`,
  `cvbuild.py`, adapted to the ad by `tailoring.py`; a family without a selection file gets its family DOCX copied
  as it is), places GitHub projects in the CV's project slots
  (`github_projects.py`, off by default; in CVs with Word heading styles and in CVs from the CV renderer of guide
  stage 6 and `cvbuild.py`, whose headings are bold paragraphs; a CV rebuilt in the app gets the same project lines
  again from `application.json`), and writes `letter_brief.json` (ad text, hits) and `application.json`.
- The letter: `letter_writer` chooses who writes the job-specific opening and fit paragraph (`hook.json`):
  `claude` (Claude Haiku through the person's own Claude Code sign-in, `claude_writer.py`), `openai` (key from the
  environment only) or `standard` (fixed sentences). `hooks.py` checks both paragraphs: length, dashes and
  repeated proof sentences itself, every fact through the evidence checker (`evidence.py`, below);
  `tailor_cover_letter()` fills the template. Letters are written only after
  "Ich bewerbe mich" (`letter_prefetch` 1 also prepares the next one).
- PDFs: `export_autofill()` in `autofill.py` converts with Word on Windows or LibreOffice (`pdf_engine`) and
  shrinks large attachments (`pdfopt.py`).
- Setup-time builders, outside the app: `tools/build_cv_docx.py` (CV YAML to DOCX and text twin),
  `tools/build_letter_template.py`, `tools/build_family_letters.py`.
- Setup facts (`setupfacts.py`, `tools/setup_facts.py`, Fast Setup): one fact store `workspace/facts.yaml` for the
  whole setup; every question about the person comes from it and leaves out every stored fact, and stage 11 writes
  the profile, the answer bank, config.yaml and the intake from it. `reuse` starts a second run from the files of an
  earlier setup. The one list of stage 2 (`confirmlist.py`, `tools/confirm_list.py`): what the documents say, read
  once and corrected; one by one only numbers, conflicts and facts without a source.
- Evidence: `evidence.check(text, facts, kind)` is the one gate for letters, form and chat answers, proof
  paragraphs and CVs built from data. With `Job App Docs/nachweise.yaml` (the evidence ledger, `ledger.py`) it
  blocks employers, titles, degrees, schools, dates, tools, certificates, language levels and numbers the facts
  do not back, basic knowledge as experience, numbers outside their context or with the wrong provenance, and
  names from the ad presented as the applicant's; details the person has not confirmed go to them for
  confirmation and are never printed. Without the ledger only the old rules run.
- Detail agent (`detail.py`, `tools/detail_agent.py`, guide stage 5b): which facts an experience of the ledger
  still lacks (situation, task, own action, result, number, tool, time span), the one question to ask next (the
  experiences that serve the person's target ads first, then must-haves no evidence backs), and the person's
  confirmed answers as new ledger entries (`N04-result`). Runs in the guide chat only; no model, no tokens in
  the app. A new detail is checked against the ledger without it and with it before it is written.
- Experience bank (`storybank.py`, `Job App Docs/erfahrungen.yaml`, guide stage 5b): per experience a STAR story
  (60 to 90 words, a letter's proof paragraph), CV bullets and a 50- and a 150-word form answer; every sentence
  names the ledger entries it retells and is checked against them (numbers, tools, employer, shared words) and by
  the evidence checker. Only texts that pass are used; `doctor --json` reports it under `"experience_bank"`. With
  `experience_bank` on (`storypick.py`; off in the code, switched on by guide stage 11 step 3d for a person whose bank
  prints OK with `tools/check_erfahrungen.py`): `prepare_application_packages` picks each job's two proof
  paragraphs from the bank by the requirement matrix, the requirements the CV leaves open first, and keeps the
  choice in `letter_brief.json` (a package whose hook exists keeps its two stories while they stay ready and pass
  the checker; `hooks._facts` checks them again before any model call and stops the letter if one no longer
  passes); the hook prompt gets those two and the next stories instead of every paragraph of
  the paragraph bank; `formanswers.answer_fields` answers questions about the person's experience from the bank
  before the one Claude request of the page. Without a valid bank the paragraph bank is used as before.
- CV tailoring (`requirements.py`, `tailoring.py`, `cvrephrase.py`): the ad becomes a requirement matrix (must,
  nice to have, tasks, tools; German compounds, one-line ads), every line of the person's CV data and confirmed T1
  evidence is matched to it (direct 40, transferable 30, adjacent 20, impact 10), and the family's selection gets
  its bullets, their order, the skills order and the profile variant for this one job. Each change names the ad
  term it serves and passes the evidence checker; the record `cv_tailoring.json` keeps the family selection and
  every change, so the app shows both CVs side by side and undoes or approves per change or as a whole
  (`/api/cv`, `/api/cv-change`, `/api/cv-all`). After "Ich bewerbe mich" one optional Haiku request rewords lines
  to the ad's words; a line that fails the checks keeps the person's wording. The tracker column `CV_Version` and
  the Stellenarchiv keep the version that was sent (the family code, or the family code plus a hash).

### 3. Form filling

- The browser extension (`extension/`, Manifest V3, Edge or Chrome): `background.js` acts only on pages of an
  application package, `panel.*` is the side panel, `core.js` reads and fills pages and attaches PDFs, `rules.js`
  holds pure helpers (package matching, file assignment, page decisions), `filler.js` recognises and fills fields
  in every frame, `relay.js` talks to the local app page only. None of them ticks a consent box, clicks a button
  or submits.
- Contract: `window.__jfFiller.fill(profile, extras)` returns one entry per field with its key and a status:
  filled, kept (already correct), pick, unknown, manual (left to the person on purpose), no_match, no_value. The
  form benchmark (`tools/bench/form_fixtures.py`) counts these statuses; filled, kept and pick count as handled.
- Data: `export_autofill()` writes `extension/data/data.json` and the PDFs for the current package and five
  followers. Values come from the profile (`bewerberprofil.yaml`), the answer bank (`antworten.yaml`), learned
  answers (`learning.py`) and, for open questions, one Claude Haiku call (`formanswers.py`: purposes form,
  suggest, chat) after "Ich bewerbe mich".
- Standard mode: field rules are label and attribute patterns in `filler.js`, the same on every portal. `rules.js`
  only recognises known ATS hosts (Workday, SuccessFactors, Personio, softgarden and others) as application forms
  and never follows links on job boards.
- Extended mode (setting `extended_form_filling`, default on since HQ's decision of 2026-11-29 after the read-only
  check of real German portal pages; false goes back to the standard mode): `export_autofill()` adds
  `data.json` "form" with the structured CV data (`Job App Docs/lebenslauf_daten.yaml`, loader `cvdata.py`).
  `core.js` injects `PAGE_SCRIPTS` (filler.js first) and passes it on; `fill()` then returns a Promise.
  `entries.js` finds entry sections (heading or technical name), groups their controls into cards, matches cards
  to CV entries (existing values are kept, entries of another employer are left alone, saved entries shown as text
  are not repeated) and fills work experience, education, languages and skills. It clicks only an "Add" button of
  the same section that adds one row (never a submit, save or delete); an editor dialog is filled once and left for
  the person to save. Extra statuses: other_entry, no_entry, differs, reverted; notes (kind "note", not fields) say
  which entries are still to add.
- `controls.js` (extended mode) operates search dropdowns that re-render while typing (types up to three terms, picks
  only an equal or "starts with" option of the control's own list, removes the text when nothing matches), listbox
  buttons, multi-selects whose choice must show as a chip (skills), calendar launchers for month and year when a
  date input refuses typed text, and uploads: the file counts as attached only when its name appears on the page
  (else it is dropped on the drop zone and checked again; status unconfirmed when it never shows).
- `portals.js` (extended mode): the adapter contract, one small object per portal with `detect()` (confidence and
  evidence), `describe()` (stage of a multi-step flow, notes, optionally a `wall` the portal knows itself and `skip`,
  controls that are no fields), `fieldHints()` (profile keys by field name or label) and optionally `pageLang()`;
  `run()` fills the page through filler.js and entries.js and `verify()` reads every written profile value again
  (reverted, gone). Adapters: Workday (host or automation ids; steps from the progress bar: my_information,
  my_experience, questions, voluntary_disclosures, self_identify, review, submitted; nothing is filled on review or
  submitted pages), the portals of German employers (Personio, softgarden, JOIN, SAP SuccessFactors; see below) and
  the generic one; `register()` adds more. An account or login wall (password fields and their part of the page, a
  verify-email page or an e-mailed passcode) is never filled: its controls get status account and a note tells the
  person what to do. The background worker refills when a wizard step shows other fields (Workday "Save and
  Continue" and JOIN "Weiter" are the person's).
- Form agent (setting `form_agent`, on by default since the real Claude Haiku measurement of the Release chat,
  2026-11-30: 13 of 14 fields of the test pages mapped right; needs the extended mode; Form Agent chat, 2026-11-29):
  `agent.js` reads every field the rules leave unrecognised into a digest of the page's own text (label, the label
  of its group, type, options, section, required) with an identity that stays the same on the next visit; never
  checkboxes, passwords, CAPTCHA inputs, consent, voluntary questions or knock-out questions. `core.js` and
  `background.js` send the digest to the app before the open questions (`/api/form-map`, `formagent.py`): the store
  `out/form_maps.json` answers per portal and form signature without a model call, else one Claude Haiku request
  after "Ich bewerbe mich" maps each field to a key name (profile with the answer-bank facts, one CV entry, the
  package's files) or "ask"; every pair is checked (the key exists, it fits the type; a key written with its group
  name, "profile.website", is read as the key). A second fill writes the
  mapped fields through `filler.js` and `entries.js` (an entry on the page is kept; a mapped field is never forced).
  Knock-out questions (work permit, salary, degree, years, notice period, relocation) are found by rules, never
  written on their own and shown first in the panel ("Use this" writes the stored answer on the person's click).
  The person's correction in the panel (`/api/form-map-correct`) is stored per portal and wins. No checkbox is
  ticked on Lever or a page with a CAPTCHA widget, with the agent on or off (general since Release).
- German employer portals (extended mode), built and tested on our own synthetic pages
  (`tests/fixtures/forms/portal_*.html`, `tests/test_extension_portals.py`) from the public structure of the forms:
  Personio (`<company>.jobs.personio.de`, field names such as `available_from`, `salary_expectations`,
  `documents.<category>`; German labels inside `<html lang="en">`, so the form language comes from `?language=` or
  the labels), softgarden (`*.softgarden.io`, field names that are component paths; XING and LinkedIn import buttons
  stay with the person), JOIN (`join.com`, one wizard step per page `/apply/<step>`; choice cards move the wizard on
  and are never clicked, a calendar date stays with the person) and SuccessFactors (sign-in, sign-up, passcode and
  Quick Apply account parts stay with the person; on the application page closed sections and attachments that ask
  for a source first are left to the person). In extended mode filler.js also reads German labels the standard
  rules miss (Eintrittstermin, "Wie haben Sie diese Position gefunden?", current position and employer from the CV
  data), maps worded language levels ("Gut", "Verhandlungssicher") never above the profile level, and types a phone
  number without its country code when the page shows the code in its own control (another code: by hand).

### 4. Scheduling

- The app runs one task at a time (`Task` in `app.py`): a chain of `python -m jobfilter` steps as short child
  processes, for example add-links, run, prepare-applications, export-autofill. A second task is refused while
  one runs.
- Nightly Prepare (Windows only, opt-in): the app button creates the Task Scheduler entry "jobfilter Prepare"
  (daily, 03:00) through `create_prepare_schedule()`; it runs `python -m jobfilter.nightly`, which runs the same
  four steps. Nothing is scheduled until the person clicks it; macOS and Linux have no scheduler entry yet.
- Scheduled steps use no Claude tokens: letters and form answers wait for "Ich bewerbe mich".
- Every step writes its duration to `out/timings.jsonl` and every model call its tokens to `out/usage.jsonl`
  (`tools/bench/usage_summary.py`).

## Module map

| Area | Main modules |
|---|---|
| Collection and pacing | `runner.py`, `fetch.py`, `adapters/` |
| Deduplication and manual intake | `store.py`, `known.py`, `manual_links.py` |
| Deterministic scoring and Excel | `scoring.py`, `geography.py`, `export.py` |
| Package and letter preparation | `applications.py`, `claude_writer.py`, `hooks.py`, `paragraph_bank.py`, `cvbuild.py` |
| Evidence | `evidence.py`, `ledger.py`, `germantext.py`, `cvdata.py` |
| Setup facts and the one list | `setupfacts.py`, `confirmlist.py` |
| Form facts and answer reuse | `formanswers.py`, `answerbank.py`, `learning.py` |
| Local UI and browser handoff | `app.py`, `app_page.html`, `autofill.py`, `extension/` |
| Tracking and diagnostics | `archive.py`, `doctor.py`, `metrics.py`, `storage.py` |

## File locations and privacy

| Location | Purpose | Git status |
|---|---|---|
| `config.yaml` | Local paths, home coordinates, model and workflow settings | Private, ignored |
| `Job App Docs/` | Profile, CVs, template, paragraph bank, answers, attachments | Private, ignored |
| `seen.sqlite` | Seen-ad database | Private, ignored |
| `imports/` | Manual links and local import state | Private, ignored except schema example |
| `out/` | Workbooks, packages, logs, temporary PDFs | Private, ignored |
| `extension/data/` | Bounded local form-filler payload and PDFs | Private, ignored |
| `Bewerbungen/` | Tracker and submitted document archive | Private, ignored |
| `profile.example.yaml`, `answers.example.yaml`, `config.example.yaml`, `lebenslauf_daten.example.yaml`, `nachweise.example.yaml`, `lebenslauf_auswahl.example.yaml` | Schemas with invented values | Public |

The repository contains code, deterministic rules, local HTML fixtures, and documentation only. No private application material belongs in Git.
