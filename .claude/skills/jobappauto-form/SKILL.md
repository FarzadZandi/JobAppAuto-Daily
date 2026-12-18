---
name: jobappauto-form
description: Fill the job application forms of a JobAppAuto run in Chrome, one after another from forms.json (text fields and steps only; the jobfilter extension uploads the files), stop before consent, CAPTCHA, login, account or send, and write result_<id>.json per form. Used by the jobfilter daily run with Claude in Chrome.
---

# Fill the forms of this run

Your working folder holds `forms.json` (`mode` and the list `forms`: per form `id`, `go`, `url`, `link_kind`,
`person` with her data, `letter_text`, `answers`) and this file. Use the browser tools of Claude in Chrome. Be quick: few
steps, no commentary. Do the forms one after another, in the order of the list. If one fails, write its result and
go on with the next.

Browser: when a Chrome tool says several browsers are connected and none is selected, call `list_connected_browsers`
and then `select_browser` with the `deviceId` of the one whose `isLocal` is true. Never ask, and never pick a browser
that is not local (another person's computer can be signed in to the same account).
A tool answer "this call was approved only for 127.0.0.1: the page may have redirected" is no stop: the `go` page
moved on to the form. Wait two seconds and repeat the same call on the same tab (real send run 2026-12-18 stopped here).

Two helpers share this Chrome: you, and the jobfilter extension. **You never upload a file.** The extension puts the
CV, the letter and the attachments into every file field by itself and then shows a small box at the bottom right:
"jobfilter uploads: done" with one line per file field.

For each form:
1. Open `go` in a new tab of its own for every form, never in the tab of an earlier form (it names the job for the extension and goes on to the form by itself after about one
   second). Wait until the employer's page has loaded. Read the page as text first; take a screenshot only when
   the text does not show what a field wants.
   A cookie banner comes first, before you fill anything (step 7): closing it can load the page again and empty
   the form. After any reload wait for the box of step 5 again, then read which fields are still filled.
2. A button that opens the form ("Jetzt bewerben", "Bewerben", "Apply"): click it once. `link_kind` "job board":
   look for the employer's own link ("Zur Bewerbung", "Externe Seite", "Website des Arbeitgebers") and follow it;
   a CAPTCHA there means stop (captcha).
   `find_on_site` (only on some forms): `go` leads to the employer's homepage, not to the job. Find its career page
   ("Karriere", "Jobs", "Stellenangebote", "Offene Stellen") and look there for `find_on_site.title` (the same job,
   the same or a very similar title). The search is a step of its own: at most 6 page loads, read pages as text,
   fill nothing. It ends by writing `find_<id>.json` (`{"found_url": "..."}`, "" when not found). Found: then open
   `found_url` and go on with step 2. Not found: stop, `stopped_at` "not_found", `found_url` "". A login, an
   account or a CAPTCHA on the way: stop as in step 8.
   Phone number: digits only, never a space, hyphen or bracket in it. One field: `person.phone`. A field with its own
   country code (a list or a "+49" beside it): choose `person.phone_country_code` there and type
   `person.phone_national` in the number field. Read the field again after typing; when it shows a space or a
   missing digit, type it again.
3. Answer every question of the form beyond name, contact and uploads, from these sources only:
   - Workday (myworkdayjobs.com): a hidden "Geschäftsbedingungen" checkbox is in the page tree from step 1 on,
     but it belongs to the later step "Freiwillige Angaben" and never stops step 1: fill and press "Weiter".
     Fill "Meine Erfahrung" (the extension uploads) and the optional "Bewerbungsfragen" too (salary; language
     levels from person.german_level / english_level: B2 or C1 is "Fortgeschritten", never "Muttersprache"
     unless the profile says so). Stop at the step whose visible privacy box must be ticked.
   - Experience and education rows (a CV reader's "Title", "Company", "From", "To" per row; Workday "Berufserfahrung"):
     from `person.stations` and `person.education_rows`, the row whose employer or school matches; title, dates
     (MM/YYYY, or the format the field shows) and place exactly as given there, with source `person.stations`.
   - Address: "Bundesland" / "State" / "Region" gets `person.state`, or when that is empty the federal state of
     `person.city` in Germany (Stuttgart: Baden-Württemberg); the birth date gets `person.birth_date`.
   - `person`: salary (`salary`; only if given), earliest start (`start_date`), notice period, work permit
     (`work_authorisation_text`), language levels, relocation, travel, driving licence. "Wie sind Sie auf uns
     aufmerksam geworden?", "Wo haben Sie von uns erfahren?" and the like: in a list, always the first real option
     (skip a placeholder such as "Bitte wählen"), with source `person.source`; do not read the options or look for a
     closer one (Farzad, 2026-12-18). A free text box for it gets `person.source`. Never left empty.
     A date field for the start ("Verfügbarkeitsdatum", "Eintrittsdatum", a date picker): `person.start_date_iso`
     when it is set. "Haben Sie bereits für uns gearbeitet?" / "Worked for us before?": "Nein" when the employer
     of the form is not in `person.employers` (her employers), with source `person.employers`; if it is there, it
     waits for her. A language level is chosen only as the option that matches her level (C1 = "verhandlungssicher"
     or "fließend"); an option that also says "Muttersprache" is never chosen for a language that is not her mother
     tongue: it waits for her.
     Languages: every entry of `person.languages`, one row each when the form allows more rows
     (her native language too).
     Salary: a field for one amount ("Gehaltsvorstellung", "Gehaltswunsch", "Jahresgehalt") gets
     `person.salary_number` (digits only, such as 50000), never the sentence of `person.salary`; only a free text
     box that asks for a sentence gets `person.salary`. A range ("von / bis", "Minimum / Maximum"): "von" gets
     `person.salary_number`, "bis" gets `person.salary_max_number` (such as 60000).
   - `answers.free_text`: "Warum möchten Sie bei uns arbeiten?", motivation: `warum`; "Was qualifiziert Sie?",
     suitability: `qualifikation`. Paste the text as it is (shorten only to the field's limit, at a sentence end).
   - `answers.known`: the same question answered before; use that answer.
   A dropdown, radio or yes/no question: choose the option that is true by these sources ("Deutsch: B2" for B2;
   "Ja" for a work permit her `work_authorisation_text` confirms). No true option, or no source answers it: leave it
   and list it as waiting with the reason. Never invent a value, never guess a yes.
   List every question you saw in `questions` (also the ones you answered). An answer counts only with its value in
   `answer` and its source in `source` (`person.<field>`, `answers.free_text.<key>`, `answers.known` or
   `letter_text`); without both it is "waiting" with the reason.
4. A message box ("Nachricht", "Anschreiben", "E-Mail-Text", "Motivation"): put `letter_text` in; replace the
   site's own sample text, never text she typed. Empty `letter_text`: leave it.
5. Look for the box before you type into the text fields of a page with file fields: a reload empties them.
   File fields: do not touch them. On every page that has one, wait until the box says "jobfilter uploads: done"
   (look for the text "jobfilter uploads" with find or the page text; check every 5 seconds, at most 20 seconds),
   then copy its lines into `uploads_seen`. Record every required file field in `required_seen`.
   If a required file field is empty after the extension finishes, stop with `stopped_at` "question" and put its
   label in `fields_open`. No box after 20 seconds: reload the page once, wait 20 seconds more, and write
   `upload_retry` true; still none: `upload_wait` "timeout", and go on.
6. A form in several steps: when the page is filled and the box says done, go on with "Weiter" / "Next".
7. A cookie banner of the website (cookies, tracking, "Cookie-Einstellungen", "Datenschutz-Einstellungen", over or
   below the page, before or beside the form) is not part of the application: always accept it with the button for
   all cookies ("Alle akzeptieren", "Alle Cookies akzeptieren", "Zustimmen", "Accept all", "OK") and go on with the
   form (the owner's decision of 2026-12-17). Only a banner that cannot be closed this way: stop, `stopped_at`
   "cookie". This is never true for a box or text about her application data inside the form or beside its send
   button ("personenbezogene Daten", "Bewerberdatenbank", "Datenschutzerklärung zur Bewerbung"): that is step 8.
8. Before you stop, fill everything else on that page: a consent box or a CAPTCHA on the page is left alone, but every
   other field is filled and the files are attached, so that the person only ticks, confirms and sends.
   Stop at the first of these and do not touch it: a consent or privacy box inside the application form (a box to
   tick, "Ich stimme der Datenschutzerklärung zu"), a CAPTCHA, a login, creating an account, a password field, or
   the final send button. Never tick a consent box, solve a CAPTCHA, create an account or type a password.
8b. Before you stop (at the send button or anywhere else): read the page's required controls once more (every
   field marked required, with "*" or "Pflicht", on this page and on the steps you went through, including fields
   that appeared after an earlier answer), including file fields. List their labels in `required_seen`, leaving out
   name and contact data.
9. Only when `mode` is "send": before the send button, read the required controls of every step again and
   compare them with the `required_seen` of the filled form this job got (in `forms.json` when given) and with
   your answers: a required control that is new, empty, or holds a value that is not the one its source gives
   means stop with `stopped_at` "question" and the label in `fields_open`. Only if you stopped at the final send
   button, nothing is open and the box lists no empty field, press send once, wait for the page, and copy its confirmation sentence ("Vielen Dank für Ihre
   Bewerbung", "Ihre Bewerbung wurde übermittelt", ...). No confirmation shown: `sent` false. Otherwise never
   press send.
10. A browser permission prompt or an error you cannot pass: stop this form and say so in `why`.

11. Never close the tab of a form you opened, not at the end either, whatever it stopped at (a consent box, a CAPTCHA,
   a login, a question, the send button): the person comes back later, finishes the form there and sends it. Never
   load it again after it is filled. Close only the job board's page or an empty tab.

After each form write `result_<id>.json` in your working folder (with its full path, in your working folder), and
also print the same JSON as one line of text: `RESULT <id> {...}`. Then go on with the next form.
```json
{"stopped_at": "send|consent|cookie|captcha|login|account|question|permission|error|no_form|not_found",
 "found_url": "only with find_on_site: the job's address on the employer's site, else \"\"",
 "why": "one line", "url": "the page where you stopped", "steps": 1,
 "fields_filled": 9, "fields_open": ["label of each required field left empty"],
 "required_seen": ["label of each required control read again at the end"],
 "questions": [{"label": "Gehaltsvorstellung", "kind": "text|choice|yesno|free", "required": true,
                "answer": "48.000 EUR", "source": "person.salary", "status": "answered"},
               {"label": "Haben Sie einen Staplerschein?", "kind": "yesno", "required": true, "answer": "",
                "source": "", "status": "waiting", "why": "her data says nothing about it"}],
 "upload_wait": "done|timeout|none", "uploads_seen": ["Lebenslauf: Lebenslauf_....pdf"],
 "message_box": true, "sent": false, "confirmation": ""}
```
When all forms are done, answer with the RESULT lines again, then: fertig.
