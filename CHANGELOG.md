# Changelog

## Unreleased: Forms fix (2026-12-12)

Four faults of HQ's real run, each rebuilt first on a fictional copy of a job board's apply page
(`tests/fixtures/forms/jobboard_apply_copy.html`) and tested with the real extension in Chromium. Extension 2.13.0.
- Attachments: on a form without an upload for the letter, a field for several files ("Weitere Dokumente",
  "Anlagen", "Zeugnisse", "Sonstige Unterlagen") gets the letter PDF first, then the attachments. With the attachment
  index the file of all categories goes in only when it fits the field's limit; else each category's own file that
  fits (a field of several files) or the largest set that fits (a field of one file); a file over the limit is named
  as "Not attached (limit of the form)". The real fault: the combined file was over the 10 MB a file and nothing was
  attached.
- A message to the employer ("Nachricht an den Arbeitgeber", "Ihre Nachricht", "Message to the recruiter") is a text
  box for the letter like a cover-letter box: the letter's text replaces the site's own default text; text the person
  typed stays. Never while the letter is held, missing or has sentences the fact check marked (`letter_marked`, from
  `letter_brief.json` "proof_warnings").
- E-mail drafts: the draft is read back after writing and must carry the letter, the CV and every attachment chosen;
  the PDFs are found by the names the export gives them (`applicant_file_stem`). It is not offered while the letter
  is not written, held, the keywords are not confirmed or the PDFs are missing or older than the letter; the app says
  why ("E-mail draft not offered yet") and the notice of a draft names the attached files.
- A page with only a button "Bewerben" (or "Jetzt bewerben", "Apply now"): the panel says "Click Bewerben on the page;
  I fill the form that opens" and the form is filled when it appears. The extension never clicks; a button that sends
  a form is never named.
- The panel says how many packages of the queue the extension holds ("6 of 10 shown; open the others from the
  jobfilter window"; `queue_total` in the extension's data).

## Unreleased: Search fix (2026-12-12)

The faults of a real Prepare run, each rebuilt first with fictional data. Report:
`docs/dev/reports/JobAppAuto-Search-fix_2026-12-12.md`.
- The ad limit of a Prepare ("Check at most 150 ads") is shared by the CV versions of `urls.txt` (its "# B01" lines):
  each version takes its turn, a version with few ads leaves its share to the others, and inside a version its
  searches are merged newest ad first (each search reads two to four listing pages ahead; the Jobsuche has no sort
  order to ask for). A listing failure ends only that search. The run summary says per version how many ads were read
  and kept (`jobfilter/runner.py`, `jobfilter/__main__.py`). The persona run reads at the app's 150 and fails when a
  version with searches reads no ad.
- Remote: with `region.remote` yes, `tools/search_urls.py` writes each search a second time Germany-wide with
  `arbeitszeit=ho` (home office).
- An ad whose saved text is page code (style sheets, scripts) counts as "no ad text": listed "open the ad yourself",
  no package (`jobfilter/fitgate.py`; the search run marks it NO AD TEXT).
- Travel: for a person who excluded travel or field work, customer visits, attending trade fairs, business trips and
  international customers on site are travel signs; a job of her own targets gets "The ad asks for travel (...), which
  you excluded" instead of "your targets are inside sales".
- A target title in the job title beats an excluded word ("Data Analyst Vertrieb" for an analyst): REVIEW, not dropped
  (`jobfilter/scoring.py`).
- "verschiedene Orte" (and mehrere Standorte, bundesweit): the nearest place the ad names, else "place unknown" in the
  distance column, never near (`jobfilter/geography.py`, the lists and the on-site knock-out).
- CV pages: a heading keeps two lines of its section, and the last paragraph of a section is never kept with the next
  heading, so a section's start no longer drags the previous section onto the next page (`jobfilter/cvbuild.py`).
- "Check my computer (Windows).bat" found no Python on a PC where the app runs (a second `:find_python` label from a
  wrong copy of the Start file); it now runs the app's own environment first, then exactly the Start file's search. The
  Mac check runs the app's environment first; the Mac Start file tries python.org, then Homebrew, then the PATH.
- The three measured benchmark files are stored with LF line endings, as `.gitattributes` says, so they no longer show
  as changed after a checkout.

## Unreleased: Letters fix round (2026-12-12)

Fixes from the real run (HQ, 2026-12-12), each fault rebuilt with fictional data first. Report:
`docs/dev/reports/JobAppAuto-Letters-fix_2026-12-12.md`.
- Defaults for every new setup: `letter_model: sonnet` (an empty value means sonnet for letters and CV writing, never
  Haiku; forms and chat stay on Haiku 4.5), `ats_match: true`, `strict_paragraph_bank: false` again. The doctor shows
  the letter model on its own line.
- New setting `letter_check: review | off | strict` (default review, `jobfilter/lettercheck.py`). review: a Claude
  letter is never refused or replaced by the standard letter because of the fact check; each doubted sentence stays
  and is marked, and the letter window and the keyword window show it with the reason in plain words and "True, keep"
  (stored in `bestaetigte_saetze.yaml`, not asked again) or "Remove" (the sentence goes, the gap closes). The letter
  is ready, and uploaded, when no marked sentence is left. The same for CV lines written for an ad. Hard stops in every
  mode: two greetings, text about the writing task, a wrong employer or job title, a placeholder, an empty or far too
  short paragraph. Form problems (length, filler, dashes, two bridge sentences, no experience sentence) still send the
  draft back for correction, as before. off: no fact check. strict: the behaviour before.
- Keywords from ads with headings in capitals or without colons ("IHRE AUFGABEN", "DAS BRINGEN SIE MIT") and from
  ads stored as one line (`jobfilter/keywords.py`); 8 new fictional ads in `tools/bench/ats/set_de_caps*.yaml`, 3 held
  out.
- The standard closing names the profile's start date: "Ich kann ab sofort beginnen.", "Ich stehe Ihnen ab dem
  01.03.2027 zur Verfügung.", "Ich kann ab März 2027 beginnen.", "Ich kann mit einem Monat Vorlauf beginnen."; only
  without a readable start date "Einen möglichen Starttermin stimme ich gerne mit Ihnen ab."
- "Paste the ad text" for an ad the app cannot read (a stub, or only page code; `jobfilter/adtext.py`): in the package
  row, the package window and the keyword window. The pasted text is stored with the package (`ad_pasted.txt`, the
  letter brief, the manifest); keywords, chance and CV are made again from it, the letter is written from it.
- "Write again" writes the letter with ATS Match when it is on (the CV stays as it is in the form).
- Fact check: "Geschäftskunden" (and Firmenkunden, Gewerbekunden, B2B-Kunden) is backed by a fact that names the
  businesses served ("Betreuung von Krankenhäusern und Kliniken"), never by a workplace ("in Kliniken"); verbs formed
  from the person's own noun line ("Terminvereinbarung": "vereinbarte Termine", "Neukundengewinnung": "gewann
  Neukunden"), and what follows such a noun belongs to its action ("im Raum Hannover").
- `tools/bench/letters.py --check review|off|strict` counts marked sentences per letter.

## Unreleased: Install and Mac (2026-12-11)

For the first install on a Mac (Apple chip, Word for Mac). Report: `docs/dev/reports/JobAppAuto-Install-and-Mac_2026-12-11.md`.
- "Check my computer (Mac).command" and "(Windows).bat": one double-click before anything is installed; OK or MISSING
  with the one thing to do for Python (3.11 to 3.14), the app's packages (offered, never system-wide or with sudo),
  Claude Code (also off PATH; one test request only after a yes), the browser and extension, the PDF engine with a
  real test export, the fonts, the job search, port 8791 and the keys (never printed). The same lines are in
  `python -m jobfilter doctor` and "Check setup" (`jobfilter/machine.py`).
- PDF on a Mac: Word for Mac through AppleScript (inside Word's own folder, so no access dialog), LibreOffice as the
  fallback with a profile of its own (`jobfilter/officepdf.py`).
- Mac: Apple's python3 stub is never run; Claude Code found in npm, nvm, volta, bun and pnpm places too; names with
  umlauts compared in NFC; pages opened with `open -a`; nightly Prepare hidden (Windows only); "Terminal" in the
  Claude steps; Apple Mail's "Send Again" for e-mail drafts.
- `docs/INSTALL_MAC_FIRST_RUN.md` (the Monday list); guide stage 10 and 12, START_HERE.md, troubleshooting.
- `tools/build_clean_package.py`: the clean install package from a commit, without history, working material or
  tests, checked for keys and private values.

## Unreleased: Letters (2026-12-11)

The faults of a real test with a second person (5 of 7 standard letters, most refused drafts true, the 2 accepted
letters not usable), each rebuilt with the fictional inside-sales and analytics personas before it was fixed.
- A, true sentences no longer refused (`jobfilter/evidence.py`, `jobfilter/claims.py`): the verb of a noun fact
  ("Kundenbetreuung" backs "betreute ich Kunden"); a known employer followed by the next noun ("bei Kelvana
  Medizintechnik Preise ...") and no name across a line break; the job applied for named as the target ("ich bewerbe
  mich als ...") and a generic role noun at a real station ("Als Mitarbeiterin in Vertrieb und Kundenbetreuung bei
  ..."); a year a confirmed fact of the station states; one activity in another form in an ATS line ("Konzeption" and
  "konzipiert"); "MS Office" and the other suites backed by their parts in letters and ATS lines too; a line break ends
  a title. The expected-failure mark of the year test is gone.
- B, bad sentences refused and no longer asked for: a field or department used as a person ("Als Vertrieb &
  Kundenbetreuung bei ..."); a sentence that only repeats its role, names only a station or only a tool; the same
  sentence twice in a letter; a fit paragraph that names neither company nor job; keyword stuffing the app's own
  measure finds. The writing requests ask for normal German sentences, "Als <job title> bei <employer>" only for a
  station with a job title and "Bei <employer> habe ich im Bereich <department> ..." otherwise.
- C, CV keywords: a keyword is never appended to a CV line or put in brackets, before a colon or into a hyphenated
  word; only the ad's word in place of the person's word when the glossary says both mean the same. A profile sentence
  is never repeated as a bullet. Skills lines still take backed items.
- D, the standard letter gets one checked job-specific sentence from the ad's strongest backed must-have, built without
  a model. New benchmark `tools/bench/letters.py` (both personas, stand-in writers, before and after with `--root`).
- E, one route per job: the employer's form when there is one; the e-mail draft when the extension read an address on
  the employer's page or behind the CAPTCHA, or when an Arbeitsagentur ad gives one in its text (no CAPTCHA then);
  never both, nothing sent.
- F, letter details: the recipient block names the contact person and the street when the ad gives them, the greeting
  names the contact ("Sehr geehrte Frau Dr. Beispiel,"), an "Anlagen" line follows when documents go with the letter,
  and a letter that would run onto a second page is shortened in its closing (`jobfilter/letterhead.py`).
- Strict paragraph bank (HQ, 2026-12-11): `strict_paragraph_bank: true` in config.example.yaml and so in every new
  setup; a config.yaml without the line keeps false. `tools/validate_bank.py` follows the setup's mode (strict before
  config.yaml exists) and every refusal names the sentence, the fact and the one thing to do; the doctor names the mode
  and the families left with fewer than two usable paragraphs, whose letters stop with that message.
Numbers in `docs/EVAL.md`, section "Letters". Limitation L42.

## Unreleased: Filter quality, HQ's review of pull request #10 (2026-12-11)

HQ ran the gates read-only on a real person's 38 packages (analytics and consulting families, a master's in
management with data skills): 5 jobs out, 4 of them wrongly, and clear misfits still kept. Each case rebuilt first
with fictional ads: 45 labelled ads for the analytics persona (fit, borderline or no, each with its reason; 30 for
tuning, 15 held out; `tools/personas/analytics/labelled_ads.yaml`). `tools/bench/filter_quality.py` now also measures
"gets a package", the jobs each persona loses and the far rule's error.
- A. Profession gate: a job goes out only when its title names the profession AND the ad strictly requires its
  training or licence with no alternative the person has; everything else is REVIEW with the reason. A list of
  alternative degrees is met when any alternative is a degree or field of the person ("engineering, business
  informatics, computer science, mathematics, economics"), and a list ending "or a related field", "oder
  vergleichbar" or "or equivalent experience" never rejects. Only an explicit training or licence asks for a
  profession ("Ausbildung zum Bankkaufmann", "Approbation", "Meisterbrief", "Zulassung als Rechtsanwalt", a
  Sachkundeprüfung); knowing a regulation (WpHG, PSD2, MaRisk) does not. "Data Engineer", "Solution Engineer",
  "Forward Deployed Engineer" and "Value Engineer" are no engineering jobs: a software and data title is no other
  profession for a person whose CV data name two or more data or IT skills; the Fachinformatiker training is a
  profession of its own.
- B. Far from your targets: a job whose title shares no field with the person's target titles, families or stations
  (compounds included: "Vertriebsassistenz" and "Vertriebsinnendienst") and whose tasks and requirements name fewer
  than two of the person's family terms, tools, skills or station fields (office tools never count) stays in the
  lists, never gets a
  package in Prepare, is never above Long shot, and is listed under "Left out by the last Prepare" with its reason and
  a button "Prepare anyway" (`/api/prepare-anyway`, for a job the last Prepare left out only; also for the jobs of
  another profession). Jobs added by hand are never judged.
- Field sales from the title and the ad together (HQ, from a real setup): an office job for the field team
  ("Außendienstkoordinator", "Innendienst mit Außendienstunterstützung", "Sachbearbeiter Außendienststeuerung") is no
  longer dropped by an excluded "Außendienst" in the title; a sales ad whose title does not say "Außendienst" is field
  sales when the ad states a travel share of half or more, or two of: a company car, willingness to travel, a sales
  territory (out, with the signs as the reason); one sign or a stated share of 30 to 49 % is REVIEW; "gelegentliche
  Reisen", "keine Reisetätigkeit" or a share under 30 % is an office job; a company car alone says nothing. 13 new
  fictional cases in the inside-sales labelled set (T65 to T72, H38 to H42).
- The lists score rows of the first gates again once (`SCORING_RULE_VERSION` 2.11-2026-12-11-r2).
- Years in a field: "Verkäufer" and "Einkäufer" now count in their field (the field groups read folded words).
- HQ's decisions recorded: the gates stay on for everyone; the low-confidence floor stays 40; years next to the field
  count half; a role one level above is a Stretch at most; far jobs are left out of Prepare but stay listed and
  recoverable.

## Unreleased: Filter quality (2026-12-11)

HQ's task "Filter quality": a test with a second person (inside sales, German B2, no technical training) rejected 4 of
150 ads; of 30 kept ads sampled, 10 did not fit, and 8 of 10 packages came from one staffing agency. Every fault is
rebuilt first with fictional ads: 101 labelled ads for the inside-sales persona (fit, borderline or no, each with its
reason; 64 for tuning, 37 held out; `tools/personas/inside-sales/labelled_ads.yaml`), measured by
`tools/bench/filter_quality.py` (also the other five personas and the years of each). New module
`jobfilter/fitgate.py`; on for everyone (HQ's items are requirements), the agency cap with its setting. Limitation L42.
- 1. Profession gate: a job that needs a profession the person does not have (engineering degree, technical or craft
  training, banking, insurance, real estate, care, medical, tax and law, teaching, IT, logistics) goes out or to
  REVIEW, never to PRIORITY. Decided from the title and the training or degree the ad requires, each against the
  person's station titles and degrees (not a customer named in a station); an alternative she has ("technische oder
  kaufmännische Ausbildung") or a nice-to-have asks nothing. One line says why ("Needs an engineering degree
  ("...Studium der Elektrotechnik..."), which your CV does not show").
- 2. Splits of a field: for an inside-sales person "Außendienst", "Area Sales Manager", "Gebietsverkaufsleiter" are
  another job (out by the title, REVIEW when only the text says so, for example 80 % travel); the side comes from her
  targets and stations, both ways. Another family gets its split by one entry in `fitgate.SPLITS` (dispatching and
  driving is the second).
- 3. Leaders written as one word ("Vertriebsleiter", "Gebietsverkaufsleiter", "Objektleiter", "Teamlead") meet the
  seniority gate like "Leiter Vertriebsinnendienst"; "Begleiter", "Halbleiter", "Praxisanleiter" and a junior title in
  a leader's department ("Praktikant Projektleitung") do not.
- 4. Language: "verhandlungssicher", "fließend", "C1" asked with B2 is a Stretch at most with the language as the
  reason (as before); "Deutsch als Muttersprache" is now read as native (Long shot; it was Good 69).
- 5. The same ad posted again (same employer or agency, text similarity 0.8 or more, another title or town) is one job:
  the newest stays, the others are "Same ad as ...", never two packages (also against a package already made).
- 6. Staffing agencies are recognised from the name and the text ("Personalvermittlung", "Arbeitnehmerüberlassung",
  "für unseren Kunden"), marked in the lists and the queue, and capped: at most 3 of every 10 packages of one Prepare
  from one agency (new setting `staffing_agency_cap`, 0 switches it off).
- 7. Benefit and boilerplate text never becomes a must-have or a keyword, also without a "Wir bieten" heading: the
  benefit words of a line ("Fixgehalt", "Arbeitsvertrag", "Home-Office-Anteil", "ÖPNV", "S-Bahn"), the end of a
  requirement list made of benefits, agency slogans and reference numbers ("Referenz-Nr. MK-2026-4711").
- 8. Years in the same field count in full: a station whose title is in the field the ad names ("3 Jahre Erfahrung im
  Vertrieb", also its other names) counts in full, a station next to it half, an ad without a field counts every
  station; never scaled by the share of backed must-haves. A role one level above the person is a Stretch at most.
- 9. An ad with few readable requirements: the requirements are read from its sentences when it has no headings, and
  such jobs are ordered by title and field closeness (40 to 69) instead of one flat 69, with "Few requirements could
  be read from this ad".
- 10. An ad without text (an Arbeitsagentur stub whose employer page was too short) is marked "NO AD TEXT" by the
  search run, never gets a package, and is listed "Open the ad yourself" with its link in the app (Prepare writes
  `out/prepare_notes.json`: no text, left out, moved to REVIEW, same ad, agency cap, each with its reason).
Numbers (fictional; details in `docs/EVAL.md`): inside-sales precision of "kept" 58.5 % to 96.0 % (tuning) and
54.2 % to 100 % (holdout), recall 100 % before and after; distinct jobs per 10 packages 8 and 7 to 10 and 10, the
largest agency share 5 to 3 and 2; noise must-haves 81 and 65 to 0; years against the true value inside sales 4.5 to
7.0 (6.9), nurse 4.5 to 10.0 (10.2). The other personas unchanged; ATS extraction holdout unchanged (83.9 %, 83.9 %);
chance holdout exact 83.3 % to 81.0 %, within one 95.2 % to 97.6 %, pairwise 93.4 % to 94.5 % (targets met);
persona run 6 of 6 (991 commands). Found by the persona run and fixed: the lists keep an ad's text on one line, so the
new checks cut it into its lines first (a short real ad is no stub; a language line is no longer hidden by a "von
Vorteil" elsewhere), and "Fluent English, German B2 or higher" asks German at B2, not fluent.

## Unreleased: Setup for anyone, HQ review (2026-12-11)

HQ rendered the inside-sales CV of pull request #9 and found two faults of item D; the branch is merged with main
20b7b4f (held-letter fix), the limitation of this work is L41.
- Dates: a station's dates stand at the right margin again (right tab stop), after a space, so the PDF text keeps a
  separator ("Hochschule X 10/2024", in `pdftotext -layout` "Hochschule X     10/2024 – 08/2026"). A station too long
  for the line beside its dates wraps on the left and the dates stay on its first line: the renderer breaks it after
  its role and employer, or between words, from Calibri's character widths (`cvbuild.station_line`,
  `jobfilter/textwidth.py`: Carlito's widths).
- Photo: it floats top right beside the name, headline and contact lines, as tall as they are (at most 3.5 x 4.5 cm,
  aspect ratio kept), instead of standing alone under them; a CV without a photo looks as before. A CV built again for
  a package keeps it. The page estimate of the CV tailoring counts no lines for the photo and one more for a broken
  station.
- Check setup has the line "job sources": what Prepare will search, or "No job source: ..." with the one thing to do,
  as Prepare says it.
- Decisions recorded (HQ): dates at the right margin; an older config.yaml reads urls.txt only when no other source is
  on; the "MS Office" rule stays in the CV build; number words without a tag count as from-cv; A to F on for everyone.
Numbers (fictional personas, #9 at d71e851 against this branch; details in `docs/EVAL.md`): pages of the 11 family
CVs 12 to 11 and of 34 job CVs 40 to 34, no CV with more pages (the inside-sales CVs 2 pages to 1); a dense CV near the
page break gains no page; station lines with their dates 51 of 51 (family CVs) and 138 of 138 (job CVs), bullets with
their text 70 of 70 and 207 of 207; persona run 6 of 6 complete (991 commands).

## Unreleased: Setup for anyone (2026-12-11)

A test of the setup with a second person's CV found eight faults (HQ's task "JobAppAuto - Setup for anyone"). Each is
rebuilt with fictional personas: the five of `tools/personas/` and a new one, Lina Musterberg, inside sales with a
business master's degree and three stations, one of them co-founded (`tools/personas/inside-sales/`).
- A. The first Prepare gets jobs: `run` (and so Prepare and the app's search) reads the Arbeitsagentur searches the
  setup writes to `urls.txt` (new settings `urls_enabled`, true in a new config.yaml, and `urls_path`; an older
  config.yaml reads them when no other source is on). The setup writes them with `tools/search_urls.py` (guide stage
  11, step 5): one search per CV version and main title, with the person's region, radius and kinds of positions.
  Without any source Prepare stops with one line that says what is missing and the one thing to do ("No job source:
  ..."); START_HERE.md knows the sentence it asks the person to write. The persona run does the setup, then the app's
  own Prepare on an offline Arbeitsagentur board with the persona's ads (`tools/bench/offline_board.py`, no network),
  and fails when no job arrives.
- B. Tool levels in the one list: a tool is found as whole words or as the parts of a compound, never inside another
  word ("Word" is not in "Keywords"); a tool a job or project line names is applied, with that line as its source; a
  tool only in a skills list keeps the level the CV gives it ("Grundkenntnisse", "sehr gut"); a tool without any level
  is asked one by one (Angewandt / Grundkenntnisse / Nein), never "basic" by default. The list shows each tool with its
  level and source line; accepting the list never sets a tool without a proposal (`confirm_list.py level`).
- C. CV build messages say what is wrong, where (section, station, line) and the one thing to do
  (`jobfilter/cvmessages.py`; Prepare's reason, the CV dialog, the doctor's family CV check, `cv_selection.py`).
  "MS Office" is backed when at least two of its parts are applied and none is basic knowledge (`jobfilter/suites.py`,
  given to the checker by the CV build); number words equal their digits ("zwei" is 2); "3,66 Mio. €" is one number
  with its unit.
- D. The app's CV keeps what the person's CV has (Farzad's decision): the photo (family CV or its DOCX), city and
  country of every station and school, a headline line under the name and a work-permit line. Bullets are Unicode
  bullets in Calibri with a small indent, so each bullet stays with its text in the PDF text. (The layout of the dates
  and the photo changed in HQ's review, see above.)
- E. No profile value without a source: what the person never said (relocation) stays empty, and
  `setup_facts.py write` names any value without a document line or an answer.
- F. A start date and a salutation the person does not know yet ("Weiß ich noch nicht", "Später") are open points:
  the checks pass and name them; forms leave the fields to the person.
- G. `tools/family_proposal.py` proposes the CV versions with one line of reason and the number of ads each, and
  recommends merging families that would lead with the same proofs; the person confirms it with one click in sitting 2.
- H. Reported, not fixed (`jobfilter/evidence.py` belongs to another chat): a year a fact states in its own range
  ("(2021–2023)") is checked only against the station's dates in the CV data (fictional case and an expected-to-fail
  test in `tests/test_setup_for_anyone.py`).
Numbers (fictional personas, start 3417901 against this branch; details in `docs/EVAL.md`): jobs at the first Prepare
0 for all six (`ValueError`) against 4 to 11 per persona; tool levels right 4 of 7 against 7 of 7 (inside sales), and
levels with no document line behind them 9 of 30 against 0 (six personas); the family CVs' photo, headline, work
permit and places 0 of 8 against 8 of 8, in the job CVs 40 of 40; pdftotext station lines with their dates 2 of 114
(five personas; the sixth had no CV before) against 138 of 138, bullets 2 of 158 against 207 of 207; setup questions
on the fast path of the five earlier personas +0 to +3 each (each a tool no document gives a level), 0 repeated;
persona run 6 of 6 complete (991 commands). Fact check, story, ATS writing and CV coverage benchmarks unchanged.

## Unreleased: Held-letter fix (2026-12-11)

Found by HQ in a real run with a second person's setup; each fault rebuilt with fictional data first
(`tests/test_held_letter_fix.py`, page `tests/fixtures/forms/karriere_held_letter_de.html`).
- A held letter can be released after the form was opened. The real error ("Cannot change <id> from opened to
  approved; allowed from: not_submitted") came from a race: the form was opened ("Open form again") while the letter
  became a PDF, and the letter thread then tried to approve the package itself. Every place that opens a form now moves
  the package only forward (`_mark_opened`). "Use the standard letter anyway" works in every state before submission
  (also for a package not yet rendered) and clears an old letter error; "Write again" after a letter error
  (`/api/letter-retry`) works in every state before submission and writes only the letter (with ATS Match the CV lines
  are not written again, so the CV in the form stays);
  a held standard letter is written again in the letter window as before (one draft, then Save). A sent or skipped
  package refuses both ("no longer open").
- The panel's Fill reads the newest data first, so the next Fill attaches the released letter without reopening the
  form (before, it used the data of the moment the panel opened).
- While the letter is held, the CV goes only into the CV's own field; a second upload field (letter or generic) waits
  with "Letter needs you" and gets the letter after the release. The CV fields are planned first, so the CV is never
  put into two fields (before: the generic field got the CV while the letter was held, and after the release the CV
  field got CV and letter, the CV twice).
- The package row shows the hold ("Letter needs you", or "Cover letter missing" after a letter error) with "Write
  again" and "Use the standard letter anyway" before "Open form"; "Open form" on a held package asks first. The keyword
  window shows the hold with both buttons.
- "Next form, not sent yet" next to "I submitted in Edge, next form": the package stays open, keeps its letter and
  "Ich bewerbe mich", and goes back to the queue after the others (in this session); the click writes nothing to the
  tracker.
- The fill leaves a site's own search alone ("Jobtitel, Stichwort", "Ort / PLZ", "Jobs finden" in the header): a box
  with role="search", a form, header or nav with a search mark, a box with a job-search mark, or a keyword box with a
  search button, as long as the box holds no application part (file, e-mail, text area, password).
- Address: "Straße" with "Nr." (also "No.", "Hnr.") right after it is street and house number; a profile street with
  its number ("Musterweg 12a") is split for such forms, and a number the profile has twice is written once.
- Extension 2.12.0.

## Unreleased: Output quality review (2026-12-11)

HQ ran the paragraph check read-only on a real paragraph bank: 13 of 20 paragraphs refused, at least half wrongly.
Two fictional persons in `tools/bench/fact_check/` reproduce every pattern (the second with the station layout of the
real data: units of one university, a degree from the same university, family CVs worded more strongly than the
station lines); 120 new cases, 32 of them a holdout written before the fix.
- A verb equals its own noun: "Konzeption und Durchführung von Befragungen, Interviews und Fokusgruppen" backs
  "konzipiert und durchgeführt" for every object of the list; "Unterstützung bei der Konzeption und Durchführung" stays
  taking part, also when the text puts "unterstützt" at the end; a separable verb whose particle stands after a list
  ("führte ich Befragungen, Interviews und Fokusgruppen durch") is read as one verb (`jobfilter/claims.py`).
- A truncated pair ("Forschungs- und Analyseprojekte") names both compounds; what a ledger number counts (its unit)
  stands at the strength of its statement.
- Stations by unit: an employer named as unit and institution ("Fakultät für ... der Universität Musterstadt",
  "Technologiepark der Universität Musterstadt") names the station; the university alone names every station there;
  a name inside a longer one counts as the longer one; a school's short form ("TU Musterstadt") is its name
  (`jobfilter/evidence.py`: `place_names`, `places`).
- The family CVs are facts: the station bullets of `lebenslauf_auswahl/B01.yaml` ... (the CVs the person approved)
  count for their station like the lines of `lebenslauf_daten.yaml`; the app, the setup's `tools/validate_bank.py` and
  the persona run read them.
- A role resolves to a lead: "als Leiter des Forschungsteams" needs a fact of the station that states a lead of a
  team (and names the Forschung somewhere); "als Leiter des Gründerzentrums" without such a fact stays refused.
- A grade next to its degree ("an der TU Musterstadt (Note 1,5)") is the degree's grade; another grade or the grade of
  the other degree stays refused. "M.Sc." and "Bachelor" are no objects of the activity rule.
- Kept refused: a result credited to the person where the fact credits others (now also "für einen Kunden
  eingeworben" and plural owners such as "Gründerteams"), a tool in no fact, "Rückläufe" where the fact only has
  "Rücklaufquote", a compound of a general word ("Abschlussarbeiten geleitet") where the fact says "Betreuung".
- Safety net: a stored paragraph that fails the check is no longer removed. The doctor line "paragraph bank check"
  warns with sentence and fact, the keyword window shows the warning of the letter's paragraphs
  (`letter_brief.json` "proof_warnings"), the setup check lists the new rules as warnings. The new setting
  `strict_paragraph_bank: true` (default false) brings back the removal.
- Decision b: a form with one upload field for the whole application ("Upload", "Datei", "Bewerbungsunterlagen") gets
  the CV first, then the letter, then the attachments (`Bewerbungsunterlagen_<name>.pdf` is now CV first); a field too
  small for it gets the CV and the letter with the CV first, else the CV alone. Extension 2.11.0.

## Unreleased: Output quality (2026-12-10)

HQ found eight faults in three real applications of 2026-12-10; each went to an employer. Each is rebuilt with
fictional data (tests and benchmark cases first) and fixed.
- No invented CV skill: a term goes into the CV only when it, or its glossary or ESCO synonym in the fact's own
  language, stands in a confirmed fact; a translation or a broader field never does ("audit" backed by "Audit Trails"
  no longer writes "Wirtschaftsprüfung"). Every written CV line and skills line is checked like a letter sentence
  (`jobfilter/atswriter.py`).
- No match by spelling: a part of a compound or of a product name is no match ("Strecke" and "ETL-Strecken",
  "Experten" and "Expert Choice", "criteria" and "scikit-criteria", "projects" and "Microsoft Project", "Web" and "Web
  Scraping"); a generic word of the job title ("Business", "Data") is no keyword (`jobfilter/atsmatch.py`,
  `jobfilter/keywords.py`). New benchmark `tools/bench/ats_match.py` (44 fictional cases): precision 55.8 % → 96.0 %.
- No text about the task in a letter: a sentence that talks about the writing task (Beleg, Station, Fakt, Vorgabe,
  Prompt) or about the ad as a text ("in Ihrer Anzeige nennen Sie ...") is refused; the prompts no longer use those
  words, and the opening names the position and one true reason from the person's facts.
- One greeting: a greeting at the start of the opening is removed, and a letter with two greetings is never rendered.
- Stored paragraphs are checked: every paragraph of `anschreiben_bausteine.yaml` goes through the fact check with the
  station verb rule and the new rule "a result keeps its owner"; the doctor line "paragraph bank check" names each
  failing paragraph with its sentence and the fact, and a failing paragraph is never used in a letter, a prompt or a
  check.
- A standard letter is held: "Letter needs you" with the reasons; nothing is uploaded until the person chooses "Write
  again" or "Use the standard letter anyway" (`/api/letter-standard-ok`).
- Proofs that fit the job: the two proof paragraphs are chosen from every usable paragraph of the bank by the ad's
  must-haves the person's facts back (`jobfilter/proofpick.py`); the keyword window says "No example of yours fits this
  job's requirements" before "Write my CV and letter" when none does.
- One upload field: the CV is never replaced. The CV's only field gets one PDF with the CV first and then the letter
  (`Lebenslauf_und_Anschreiben_<name>.pdf`) when the form has no letter field and no letter text box, otherwise the CV
  alone. Extension 2.10.0.
- Bridge sentences: a sentence that names the employer, the position or an ad task as something the person wants to
  bring, take on or learn is allowed; one that smuggles in experience no fact backs is refused. Each paragraph has at
  most one bridge sentence and at least one experience sentence.
- Model and effort as options: `letter_model` may be `opus`; `letter_effort` low, medium or high (empty = today's
  requests, `--thinking disabled --effort low`). Forms stay on Claude Haiku 4.5. Doctor checks the combination; a
  `CLAUDE_CODE_EFFORT_LEVEL` variable never reaches a request. The double-click "Measure letter models" writes ten
  fictional ads twice with Sonnet as today, Sonnet with medium effort and Opus with low effort.

## Unreleased: Winnability 3 (2026-12-10)

Every package can be opened, and the order works for everyone.
- Every "Open form" is active. A package outside the extension's window of six is made ready on its click: its CV
  PDF is built, it is exported in addition to the window and the app waits until its files are there
  ("Preparing this package ..." on the button; on failure the reason and "Try again"). "Apply next" does the same for
  the next package (`jobfilter/app.py`: `make_ready`, `/api/prepare-open`).
- The export window holds the first six of the current order, and the package being opened on top
  (`jobfilter/autofill.py`); when the order changes (Prepare, a status, queue_order), the app exports the new six
  once, in the background.
- A package whose CV cannot be built names the real reason on its line (no CV for its family, a missing CV file, no
  form link) instead of "CV PDF missing; run Prepare".
- New setups order by chance (`config.example.yaml`: `queue_order: chance`); a config.yaml without the line keeps
  lists. The experience level (entry, professional, senior, lead) is asked once and written to config.yaml as
  `seniority` (`jobfilter/setupfacts.py`). guide/12 explains the order; doctor names the order and the level, and
  warns when the CV data has no language levels. The persona run uses the chance for all five persons.

## Winnability 2 (2026-12-10, merged as pull request #5)

- Seniority for the chance (`jobfilter/chance.py`): config.yaml's `seniority` wins, the setup's answer is next, else
  the working years outside studies in the CV data decide (under 2 entry, 2 to 5 professional, more senior). The
  status (enrolled, graduating, exams_done) no longer lowers the level: a person finishing a second degree after years
  of work keeps them. The reason names the source and the years, for example "Senior role, you are at professional
  level (about 4.5 working years, from CV data)".
- Benchmark: a fictional career changer finishing a second degree (12 labelled pairs, 2 new holdout ads); none of
  his Senior roles is a Long shot any more.

## Winnability (2026-12-10, merged as pull request #4)

HQ review of pull request #4 (same day), all in `jobfilter/chance.py` unless named:
- Fewer than three must-haves read from an ad: "low confidence", at most Good, after the confident jobs of its band;
  the reason says "Few requirements could be read from this ad".
- A language in the title or a bare phrase ("Fluent German", "German speaking", "(French and German Speaking)",
  "fließend Deutsch", "verhandlungssicher") counts as C1 required.
- The weakest of must-haves, experience and language limits the score (at most 100 x (0.45 + 0.55 x weakest));
  5 or more years short, or a title two levels above the person, is a Long shot.
- Relevant years follow the share of the ad's must-haves a station backs, never more than all working years.
- Weights back to the start values; a required language two or more levels below is a Long shot, one level below a
  Stretch at most, also for the language of the ad (German ad = German B2).
- Generic single words are no must-haves ("Detail", "Structure", "Mitarbeitenden").
- Seniority from config.yaml (`seniority`, new), else the setup, else the working years outside studies in the CV
  data; the reason names the source.
- `python -m jobfilter chance-preview`: every open package with score, band, confidence and reasons, best first;
  read-only, also with `queue_order: lists`.
- `claude_writer.save_refused`: a locked `letter_refused.json` no longer stops the writer.
- Benchmark: 13 new fictional ads (55 in all); holdout of 32 pairs: exact band 90.6 %, within one band 100 %,
  pairwise order 98.2 % (today's lists 68.2 %), no Long shot above a Strong.

One setting, `queue_order`, `lists` by default (HQ switches it to `chance` after review). Numbers in `docs/EVAL.md`.

- New `jobfilter/chance.py`: the chance of being invited, 0 to 100, from what the app already reads (the ad's
  must-haves and which confirmed facts back them, years against relevant years, the title's level against the
  person's seniority, languages by CEFR level, degree level and field, the relevance score), with caps for a required
  language two levels below and for knock-outs the profile clearly misses (work permit or citizenship, driving
  licence, security clearance, on-site work far away without relocation). Bands: Strong, Good, Stretch, Long shot;
  up to three plain reasons, the weakest first. No model, no network, no tokens; about 6 ms per ad.
- With `queue_order: chance`: Prepare scores every job it checks (after the drop rules) and packages the best first;
  the queue, the export order and "Apply next" follow the score (manual jobs first; ties by deadline, then newest);
  Long shots stay at the end. The app shows "Chance 72 · Good" with the reasons in the queue, the "now" section and
  the package window; the Keywords window lists the must-haves no fact backs before "Write my CV and letter".
- The tracker gets a column "Chance" (the score at "Ich bewerbe mich"); the package manifest keeps the parts.
  `tools/chance_report.py` prints the invitation rate per band once 20 applications have an outcome; it changes no
  weight.
- New benchmark `tools/bench/chance.py` (42 fictional ads, two fictional persons, hand labels written before the
  code): holdout exact band 70.0 %, within one band 95.0 %, pairwise order 93.0 % (today's lists 75.4 %), no Long shot
  above a Strong.

## Unreleased: ATS Match 2 (2026-12-08)

Setting `ats_match` stays off. Numbers in `docs/EVAL.md`.

- The evidence checker ranks verbs and activity nouns by strength (support, do, create, lead; `jobfilter/claims.py`)
  and refuses a letter or CV line that says more than the person's fact: a stronger verb or role, a new activity,
  tool or result, a fact under another station, words of autonomy, a fact offered as proof of an ability or of being
  suitable. Fact check: 56 of 56 invented caught, 0 of 56 true blocked.
- The ATS request asks for a retelling: bullets stay bullets, skills only the named terms, each letter sentence names
  its station and keeps the fact's verb, no dash. A connector dash is corrected to a comma; lines not asked for are
  refused; a refused letter keeps the standard opening and the person's own two proof paragraphs, and the Keywords
  section says why.
- Real Claude Haiku 4.5 (ten runs of fictional applications): in the last two runs 4 of 4 and 3 of 4 letters and 4 of
  4 CV lines accepted, about 250 output tokens per application. Every real answer is kept and labelled
  (`tools/bench/ats/recorded_gold.yaml`) and replayed by the benchmark; a realistic stand-in built from them
  (`tools/bench/ats_standin.py`) replaces the old obedient one by default.
- Keyword extraction: the four known error groups fixed; ten new holdout ads written before measuring (precision
  83.5 %, recall 83.9 %; target 85 % not reached). ESCO v1.2.1 (CC BY 4.0) bundled for matching across German and
  English only, never as a keyword of its own.
- English CV lines are checked in English; an English line next to a German name keeps its language.

## Unreleased: ATS Match (2026-12-05)

One setting, `ats_match`, off by default (HQ switches it on after Farzad tried it on real ads). Numbers in
`docs/EVAL.md`.

- The keywords of each ad are found on the person's computer (`jobfilter/keywords.py`): German and English sections,
  phrases instead of single words, must-have and nice-to-have by section and by cue, alternatives grouped, negations,
  benefits, legal text and title words never kept, compounds and ellipses written out. Own glossary of tools and
  skills; ESCO labels (CC BY 4.0) once `tools/build_esco.py` has built their table. simplemma and RapidFuzz (MIT) join
  the default install (about 31 MB). On 40 fictional ads (holdout of ten): precision 80.9 % (was 29.5 %), recall
  82.6 % (was 63.2 %), 29 keywords per ad (was 65).
- Each keyword is matched to the person's confirmed facts (`jobfilter/atsmatch.py`): exact, base form, glossary alias,
  ESCO concept, compound, spelling; never another tool, never basic knowledge for a must-have.
- After "Ich bewerbe mich" one Claude Haiku request writes the CV's skills and task bullets and the letter's parts
  from the backed keywords (`jobfilter/atswriter.py`); every line is checked, a refused line keeps the person's
  wording, the CV is never longer than the family CV. Without Claude Code today's path runs.
- A "Keywords" section per job in the app: the estimate before, the share of the ad's keywords in CV and letter after
  (a match estimate, never an ATS score), knock-outs apart, the keywords without a fact (must-haves first, in how many
  jobs), "I have this" (a checked fact on the person's word), "Not mine", build again, and the re-setup of the family
  CVs (finished in the guide chat: stage 13, "ATS re-setup").
- The tracker's sheet "Schlüsselwörter": per prepared job the ad, its keywords, those in CV and letter, those without
  a fact and the shares before and after; an older tracker is upgraded in place.
- Double-click "Measure ATS writing": four fictional applications through the person's own Claude Code (tokens per
  application, refused lines).

## Unreleased: Fast Setup (2026-12-04)

The setup is much shorter: three sittings to a first prepared application, each fact asked once, and what the
documents say read once in one list. Counted in questions with five fictional personas, not timed with a real person
(numbers in `docs/EVAL.md`).

- One fact store, `workspace/facts.yaml` (`tools/setup_facts.py`): a fact given once (an answer, the old CV, a profile,
  an accepted setting) is never asked again; stage 11 writes the profile, the answer bank, config.yaml and the intake
  from it.
- Confirm by exception (`tools/confirm_list.py`): what the documents say is one list read once and corrected; one by
  one come only numbers, conflicts between sources and facts without a source. Each tool and skill gets a proposed
  level (applied when a job or project line names it, basic when only a skills line does). A fact confirmed in the
  list is marked `confirmed_in: list`; a job, school or degree confirmed there is shown again only if it changes.
- The fast path (`START_HERE.md`): sitting 1 (stages 1 and 2), Claude alone (stages 3 to 9, no question), sitting 2
  (one box: `guide/09b_results.md`), sitting 3 (installation, stage 11, the first prepared application). Stories
  (stage 5b), fine tuning of a CV, another CV version and tool levels are optional and come later without redoing
  anything. The ledger is converted at the end of stage 2, and stage 7 checks the letter paragraphs against it.
- A second run starts from the files of an earlier setup (`tools/setup_facts.py reuse`): it copies what the new
  folder lacks (never overwriting a file), takes every fact the earlier setup settled and asks only what is missing.
- Boxes of questions until the first prepared application: 9, 6, 7, 7 and 7 for the five personas (before 95, 47, 68,
  57 and 78); repeated questions 0 (before 16 to 20 per persona). A second run asks no fact again.

## Unreleased: Tracker and Answers (2026-12-04)

Two settings, both off by default (guide stage 12 says how to switch them on). Numbers in `docs/EVAL.md`. Extension
2.5.0 (reload it in the browser's extension page).

- `tracker_texts`: the tracker keeps the full text of the job ad, of the CV that was sent (the tailored one) and of the
  cover letter for every application marked as sent, in the new sheet "Texte" (one row per application; texts over
  32,000 characters go on in "_Teil2" columns and read back exactly); the main sheet links each row there. An older
  tracker is upgraded with every row kept. Packages keep the whole ad in `stellenanzeige.txt`.
- `answer_review`: every answer the person typed or changed in a form (text, numbers, dates, dropdowns, radio groups,
  checkboxes, a field that appears after a choice or later) and every question that went to Claude, with Claude's
  answer (inserted, rejected with its text and reason, a suggestion, the panel chat), are listed on the Answer bank
  page after the application is sent: Save, edit and save, Drop. Saved answers fill similar questions on later forms
  before Claude is asked. Fictional form: 24 of 24 collected (before 16 of 24).
- Never collected, also with the setting off: health, ID and bank numbers, passwords and fields about another person
  join consent, marketing, data retention, gender, diversity and disability (before, health, ID number and IBAN
  answers were learned).
- Matching: two questions that each have a meaning word the other lacks never match ("... mit Python?" and
  "... mit SQL?"); the employer's own name and more German filler words do not count.

## Unreleased: Real Use Fixes 2 (2026-12-03)

Fixes from the second real application (a Greenhouse form embedded on a company careers page, English form). Every
fix is tested on a fictional copy of the real form's structure (`tests/fixtures/forms/greenhouse_embed_copy.html`).
Numbers in `docs/EVAL.md`.

- Cover letter: an upload input labelled only "Attach" takes the name of its upload group ("Cover Letter") or of the
  heading in front of it. The warning says why a letter went into no field (not in the form data yet, a field that
  refuses the file, or no field, with the upload fields seen). The letter that arrives after the fill is attached on
  the copy (frame of another origin, frame added late, widget re-rendered after attaching).
- Form answers are in the language of their question: an English form gets English answers, also in the panel chat
  (`answer_language` no longer forces German). An open question (an example, a situation, a view) may take up to
  150 words; a field's own limit wins; short questions keep 50 words. An opinion question about the employer is
  checked as such. The name check keeps ordinary words (sentence starts after a line break or list dash, German
  nouns after an article, other forms of words from the question and the ad) and still blocks invented employers,
  tools and numbers. List lines starting with "- " are no longer rejected as dashes.
- Phone: a form's own country control is set from the profile and only the national number is typed ("0151 ...");
  without such a control the full international number, as before. A control someone set to another country is left
  and the number stays with the person.
- Choice fields from the facts: "Which language(s) can you speak fluently?" (the CV data's languages at the level
  asked, never above it) and "How did you hear about us?" (the package's job board, a job-board option first). The
  old fallback that chose "Company website" for any source is gone: it was a guess.
- Never a consent, marketing, data-retention, gender, diversity or disability choice, whatever the control (select,
  radios, checkbox, search dropdown, short text field): such a field is "yours" in the panel, every writer refuses it,
  it is never learned, suggested or sent to Claude. The profile's disability answer is no longer written into forms;
  the salutation (Anrede) stays a profile field.
- Extension 2.4.0: reload it in edge://extensions (the app asks for it).

## Unreleased: Real Use Fixes (2026-12-02)

Fixes from the first real application (a Greenhouse form embedded on a company page). Numbers in `docs/EVAL.md`.

- The cover letter follows into its field when it is ready after the form was filled. Cause: the extension's
  background worker read its data with `XMLHttpRequest`, which a service worker does not have, so every fill it
  started (on page load, after "Ich bewerbe mich", on "letter ready") stopped silently since 1.0.0; only a fill from
  the panel worked. It now reads with `fetch` (own files only, never cached). A letter that becomes ready while a fill
  is running is attached right after it; a busy tab is waited for, not skipped. The CV already attached stays, a file
  the person attached is never replaced. Tested in a real Chromium with the unpacked extension on a fictional page
  (form inline, in a frame of another origin, and in a frame a script adds later).
- The notice after "letter ready" says what really happened: attached (with field and file name), not attached and
  why (your own file is in the field, wrong type, not in the form data yet), or no field for it on this form.
- The app keeps one request open while a letter is written (`/api/letter-wait`), so it tells the extension at once,
  also from a background tab whose timers the browser slows down.
- The panel and the app name every document of the package that no upload field on the page took, and say that
  this is expected when the form has no such field. The panel also shows the fields of a fill the background did.
- Extension 2.3.0: reload it in edge://extensions (the app asks for it).
- Tokens: measured on Farzad's PC with `Measure requests` (Claude Code 2.1.325), the alias "haiku" selects Claude
  Haiku 5.5, which always thinks first: 2,365 to 3,689 output tokens for a letter answer of about 900 characters,
  whatever `--thinking disabled`, `--effort low` or `MAX_THINKING_TOKENS=0` say. The model ID `claude-haiku-4-5`
  answered the same request with 262 and 284 (no thinking). The app now uses `claude-haiku-4-5` (Farzad's decision;
  `claude_model: "haiku"` in an existing config means the same), plain text instead of `--json-schema` everywhere
  (the schema cost a second turn, about 70 output and 600 input tokens), and only the opening, tasks and
  requirements of a long ad in a request (at most 3,000 characters; checks still use the whole ad).
- `Measure requests (Windows).bat` / `(Mac).command`: one small fictional request sent several ways shows where the
  output tokens of a Claude request go; every run is kept in `docs/benchmarks/requests_measured.json`.

## Unreleased: Setup for Everyone (2026-12-02)

Anyone can set the app up with Claude: any degree, any field, and the simplest CV. Numbers in `docs/EVAL.md`.

- Five fictional personas run through every guide command and the app in CI on Windows, macOS and Linux: the analyst,
  a school leaver with one mini-job, a nurse with one employer, a career changer without attachments, a humanities
  graduate without work experience. Their CVs and letters: 0 blocking findings, 0 analytics terms their data does not
  have, 13 of 13 invented sentences of their own fields blocked (measured, fictional).
- New job format `ausbildung` (Ausbildung, Azubi, duales Studium); a Volontariat counts as trainee; the keyword
  template no longer drops trainee titles and has a neutral `excluded_title_roles` group.
- Letters: subject and intro fit an Ausbildung or a Volontariat; the closing speaks of a "Abschluss", not a "Studium",
  unless the person is enrolled; proof paragraphs and stories from 40 words (a short history is never padded).
- Ads and CVs: truncated compounds ("Grund- und Behandlungspflege") and compound parts ("Wundversorgung" for "versorgt
  Wunden") are read for every field; a CV line that repeats a bullet is not added.
- Evidence: invented roles of other fields are blocked; `answers.example.yaml` no longer gives everyone Python.
- Profiles: LinkedIn and Xing from the PDF the person saves, GitHub from its public API; every difference with the CV
  is a question, an answer goes into the ledger with the profile as source (`tools/profiles.py`).
- Confirmation: every tool, method and skill is confirmed on its own (applied, basic or no), never one answer for a
  group; facts without a document are marked as resting on the person's word (`tools/confirm_items.py`).
- Field check: seeds, families and keywords come from the person's own field (`tools/field_check.py`).
- Plain language: 41 questions to the person, each short, without jargon and with an example answer; a sitting plan.
- Attachments: `attachment_index` on by default; a field that names several documents gets one PDF with all of them;
  every certificate field gets the certificates file. Form benchmark unchanged (70.4 %, 66.3 %); upload set 92.9 %.

## 2.0.0 (2026-11-30)

Version 1.0.0 was the tested application package copied into this repository on 2026-11-25. Version 2.0.0 adds the
evidence ledger, the CV for each job, stories from small real details, much wider form filling and the form agent,
and a guide a person without programming knowledge can follow with Claude on Windows or a Mac.

Every number comes from `docs/EVAL.md` and is marked: **measured** (run here or on Farzad's PC, the command is in
EVAL.md), **estimate** (worked out from request and answer sizes, no model involved) or **not measured**. Most
benchmarks use fictional ads, a fictional applicant and our own test sets; they show that each part works, not how it
does on real applications. What was not tested on real portals or with a real model is in `LIMITATIONS.md`.

### Numbers before and after

| Workstream | Measure | 1.0.0 | 2.0.0 | Kind |
|---|---|---|---|---|
| Form filling | fields handled on the 67 pinned third-party test pages | 29.3 % of 526 (58.9 % unknown) | 70.4 % of 679 (4.6 % unknown); 66.3 % of the 525 controls the standard filler finds | measured |
| Form filling | real German portal pages (Personio, softgarden, JOIN), fields recognised, read-only | 78.2 % of 55 (9 pages; the new extended mode before its fixes, 1.0 was not checked there) | 100 % of 55; holdout 90.9 % of 33 (3 pages, measured once); 86 of 88 on all twelve | measured (recognition only; nothing was filled on a real page) |
| Form filling | our synthetic German portal pages (14 pages and steps) | 53.8 % of 78 (standard mode) | 66.7 % of 75 (extended mode) | measured (own pages, not comparable with the row above) |
| Evidence | invented elements caught in 64 fictional sentences | 7 of 32 (21.9 %) | 32 of 32 (100 %), 3 of them sent to the person for confirmation | measured (own set; the checker was tuned on it) |
| Evidence | true sentences blocked | 0 of 32 | 0 of 32 | measured |
| Evidence | the 7 invented claims of HQ's fact-check test (`docs/PACKAGES.md`) | 3 of 7 | 7 of 7 | measured |
| CV tailoring | ad terms backed by evidence that appear in the CV, fictional persona, 5 ads | 90.9 % (family CV; lowest 0 %) | 100 % per tailored CV | measured |
| CV tailoring | the same on 9 harder German ads | 84.6 % (family CV; lowest 66.7 %) | 94.9 %; lowest CV 88.9 %, families 93.1 %, 93.3 %, 100 % | measured (ads written for the benchmark, matching tuned on them) |
| CV tailoring | blocking checker findings in a tailored CV; CVs longer than their family CV | | 0; 0 | measured |
| Stories | sentences of the experience bank traced to confirmed ledger entries | no bank | 55 of 55 | measured (fictional bank of four stories) |
| Stories | proof sentences in the letters traced to the bank | no ids | 80 of 80 | measured |
| Stories | invented details caught in stories (`tests/test_storybank.py`) | no bank | 12 of 12 | measured |
| Forms | form questions answered without a model call (24 fictional questions on 3 ads) | 9.1 % | 68.4 % | measured |
| Form agent | unrecognised fields of the test pages mapped right (14 fields) | no agent ("ask" everywhere: 64.3 %) | 13 of 14 (92.9 %), real Claude Haiku | measured (2026-11-30, Farzad's PC; small set) |
| Form agent | fields handled on the 67 pages with the agent on | 70.4 % (agent off) | 70.8 % of 679 | measured (the recorded real answers, replayed) |
| Form agent | input tokens per new form | | median 857, largest 944; the app's own request 239 and 348, the Claude Code command line adds about 600 | measured (target under 500: not met) |
| Form agent | requests and tokens for a form seen before | | 0 and 0 | measured |
| Tokens | output tokens per letter | about 5,200 (HQ figure, never re-measured) | about 450; 900 with the one correction; at most about 1,330 | estimate |
| Tokens | output tokens per application, letter and CV together | | about 708; worst 1,297; cap 1,731 | estimate (target under 3,000) |
| Tokens | the same on real applications | not measured | not measured: no usage log of the new app yet (`Measure tokens` double-click file) | not measured |
| Tokens | hook request to Claude Haiku, median | 6,712 characters | 4,808 characters | measured (request text, no model) |
| Tests | Linux | 507 passed, 7 skipped | 870 passed, 7 skipped (local, Python 3.13; 3.11 and 3.12 in CI) | measured |
| Tests | Windows and macOS (GitHub Actions) | 493 and 491 passed | 698 and 696 passed at ef6f383, the last counts in EVAL.md; the Release commits have not run on GitHub yet | measured |
| Default install | | Python and the browser extension | the same; python-docx (MIT) joined the Python packages | |

### What changed

- **Evidence ledger** (`Job App Docs/nachweise.yaml`, `jobfilter/ledger.py`, `jobfilter/evidence.py`): every fact
  with its source, tier (T1 applied, T2 basic knowledge, U unclear) and every number with its provenance. One checker
  is the gate for letters, form answers, proof paragraphs, stories and CVs; a detail the person has not confirmed is
  shown to them and never printed.
- **CV for each job** (`jobfilter/requirements.py`, `tailoring.py`, `cvbuild.py`): a requirement matrix from the
  German ad; the family CV built from the CV data and adapted (bullets, order, skills, profile) with confirmed facts
  only; every change listed in the CV dialog with the ad term it serves, each one can be undone. Optional rewording of
  CV lines by Claude Haiku after "Ich bewerbe mich", checked again.
- **Detail agent and experience bank** (guide stage 5b, `jobfilter/detail.py`, `storybank.py`, `storypick.py`):
  missing details asked one at a time in the guide chat and written into the ledger once confirmed; STAR stories,
  CV lines and form answers told only from confirmed entries; letters take the two stories that fit the job best and
  form questions are answered from the bank first.
- **Form filling** (`extension/entries.js`, `controls.js`, `portals.js`): work and education entries, skills,
  languages, date pickers, search dropdowns and uploads; adapters for Workday, Personio, softgarden, JOIN and SAP
  SuccessFactors; account walls left to the person.
- **Form agent** (`extension/agent.js`, `jobfilter/formagent.py`): fields the rules do not know are mapped once per
  new form by Claude Haiku (labels and key names only, never values), stored per portal and form, replayed without a
  model call; knock-out questions wait for the person in the panel.
- **Release**: date parts ("Tag", "Monat", "Jahr") take their owner from their group, a text field gets one spelling;
  the form agent and the knock-out box are on by default; no box is ticked on Lever or a page with a CAPTCHA widget,
  with the agent on or off; double-click measurements (`Measure form agent`, `Measure tokens`); the guide checked from
  zero with the fictional persona (`tools/persona_run.py`, also a CI job on three systems); flowcharts, privacy scan
  and third-party notices brought up to date.

### Settings in 2.0.0

`extended_form_filling`, `cv_from_data`, `cv_tailoring`, `cv_rephrase` and `form_agent` are on. `experience_bank` is
off in the code; guide stage 11 switches it on for a person whose bank prints OK.

## After 2.0.0 (2026-12-01)

- Form filling: a field about another person is never filled and never mapped. On a real application the app had
  written the applicant's own name and e-mail into the block for the employee who referred them, whose fields were
  labelled only "Vorname", "Nachname" and "E-Mail-Adresse". Blocks for a referring employee, referees, an emergency
  contact, a supervisor or a relative are now recognised by their own label, their group or the heading in front
  of them, shown as "yours" in the panel, and what the person types there is not remembered for other applications.
- Start files: the Windows start files keep Windows line endings in every copy (`.gitattributes`); with Unix
  line endings a real PC reported "The system cannot find the batch label specified - find_python" and then "Python
  3.11 or newer was not found" although Python was installed. Both start files now also look for Python outside
  the PATH (python.org, Microsoft Store, Python install manager, Homebrew, Anaconda, Miniconda, pyenv), print what they
  found when they find nothing, rebuild an environment whose Python was removed, and use this project's own
  environment (`JobAppAuto\venv`), so an older copy of the app keeps its own. CI starts them from a copy without
  line-ending conversion and with Python only in an install folder.
- Start files (Windows): they add the Windows tools to a shortened PATH; a real PC reported "'powershell' is not
  recognized", which made every start reinstall the environment.
- Start files (Mac): the same for a shortened PATH (system tools are always found).
- Setup: `tools/build_nachweise.py` reads an amount with a currency ("200.000 €"); before, one such amount made
  the whole evidence file invalid.

## After 2.0.0 (2026-12-02, Attachments)

- Attachments: the person puts every attachment into `Job App Docs/Attachements`; setup reads each file page by page
  and writes which pages are which document into `Job App Docs/anlagen.yaml` (`tools/attachments.py`). The categories
  are the same for everyone: Zeugnisse und Zertifikate, Arbeitszeugnisse, Weitere Unterlagen and Ausweis und
  Aufenthaltstitel; CV and letter are the app's own per job. Scanned and unclear pages are decided with the person,
  who confirms the list; only confirmed documents are ever sent. The confirmed documents are sources of the evidence
  ledger (stage 2); ID and residence documents never are, and `check_nachweise.py --attachments` refuses a fact taken
  from one.
- With the setting `attachment_index` (off in the code) forms get each category in its own field, or all in one PDF
  with education first when a form has one field, and an ID or residence document only in a field that explicitly asks
  for it, after the person allowed it for that document; never in a combined file. The panel names every category no
  field took. Measured on fictional documents and our own test pages only (`docs/EVAL.md`, "Attachments"); the form
  benchmark stays at 70.4 % and gets a separate set of upload pages.
- Tests: two filler tests used the start date 01/12/2026 and failed from 2026-12-02 on; they now use next year.
- Prepare: a real setup ended after 20 minutes with nothing prepared and no visible reason. Cause: the fact check
  refused every CV because a period inside a job (a project from 03/2025 to 04/2025) did not equal the job's own
  dates. A CV line may now name a period inside its station (letters stay strict). "Check setup" builds every
  family CV once and shows a refusal; Prepare stops after five refused CVs with nothing built and says why.
- Prepare (Windows, OneDrive): an empty temporary folder that could not be removed no longer stops Prepare after
  the packages are made, so the PDF step follows by itself again. A stopped step now shows its error line, not the
  last ordinary line.
- All steps (Windows with OneDrive, Dropbox or a virus scanner): removing a leftover temporary file or folder
  never stops a step any more, and moving a finished file waits a moment when Windows reports it as in use. This
  does not depend on GitHub projects or any other optional setting.
- From real applications (2026-12-03), extension 2.4.1: with a country code control the phone number is typed
  without its leading 0 ("176 ..." after "+49"). The setting `answer_language` decides again: "de" (default) writes
  every answer in formal German, also on an English form; "auto" answers in the language of each question; "en" is
  new. Measured with Claude Haiku 4.5 on the owner's PC: letter request 251 to 281 output tokens, open answers 108
  to 173; eight real requests used 1,758 output tokens (about 220 each).
