---
name: jobappauto-form
description: Fill the job application forms of a JobAppAuto run in Chrome, one after another from forms.json (text fields and steps only; the jobfilter extension uploads the files), stop before consent, CAPTCHA, login, account or send, and write result_<id>.json per form. Used by the jobfilter daily run with Claude in Chrome.
---

# Fill the forms of this run

Your working folder holds `forms.json` (`mode` and the list `forms`: per form `id`, `go`, `url`, `link_kind`,
`person` with her data, `letter_text`, `answers`) and this file. Use the browser tools of Claude in Chrome. Be quick: few
steps, no commentary. Do the forms one after another, in the order of the list. If one fails, write its result and
go on with the next.

Two helpers share this Chrome: you, and the jobfilter extension. **You never upload a file.** The extension puts the
CV, the letter and the attachments into every file field by itself and then shows a small box at the bottom right:
"jobfilter uploads: done" with one line per file field.

For each form:
1. Open `go` in one tab (it names the job for the extension and goes on to the form by itself after about one
   second). Wait until the employer's page has loaded. Read the page as text first; take a screenshot only when
   the text does not show what a field wants.
2. A button that opens the form ("Jetzt bewerben", "Bewerben", "Apply"): click it once. `link_kind` "job board":
   look for the employer's own link ("Zur Bewerbung", "Externe Seite", "Website des Arbeitgebers") and follow it;
   a CAPTCHA there means stop (captcha).
   `find_on_site` (only on some forms): `go` leads to the employer's homepage, not to the job. Find its career page
   ("Karriere", "Jobs", "Stellenangebote", "Offene Stellen") and look there for `find_on_site.title` (the same job,
   the same or a very similar title). The search is a step of its own: at most 6 page loads, read pages as text,
   fill nothing. It ends by writing `find_<id>.json` (`{"found_url": "..."}`, "" when not found). Found: then open
   `found_url` and go on with step 2. Not found: stop, `stopped_at` "not_found", `found_url` "". A login, an
   account or a CAPTCHA on the way: stop as in step 8.
3. Answer every question of the form beyond name, contact and uploads, from these sources only:
   - `person`: salary (`salary`; only if given), earliest start (`start_date`), notice period, work permit
     (`work_authorisation_text`), language levels, relocation, travel, driving licence. "Wie sind Sie auf uns
     aufmerksam geworden?" and the like: `person.source` (in a list: the closest option, such as "Jobbörse",
     "Agentur für Arbeit", "Online-Stellenbörse" or "Website"). This is a fact of the job, never left empty while
     `person.source` is set; a required one is answered with the closest option ("Internet", "Jobportal").
     A date field for the start ("Verfügbarkeitsdatum", "Eintrittsdatum", a date picker): `person.start_date_iso`
     when it is set. Languages: every entry of `person.languages`, one row each when the form allows more rows
     (her native language too).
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
5. File fields: do not touch them. On every page that has one, wait until the box says "jobfilter uploads: done"
   (look for the text "jobfilter uploads" with find or the page text; check every 5 seconds, at most 20 seconds),
   then copy its lines into `uploads_seen`. Record every required file field in `required_seen`.
   If a required file field is empty after the extension finishes, stop with `stopped_at` "question" and put its
   label in `fields_open`. No box after 20 seconds: reload the page once, wait 20 seconds more, and write
   `upload_retry` true; still none: `upload_wait` "timeout", and go on.
6. A form in several steps: when the page is filled and the box says done, go on with "Weiter" / "Next".
7. A cookie banner of the website (cookies, tracking, "Cookie-Einstellungen", "Datenschutz-Einstellungen", over or
   below the page, before or beside the form) is not part of the application: choose the option that allows only
   the necessary cookies ("Nur notwendige", "Nur erforderliche", "Alle ablehnen", "Ablehnen", "Reject all", or
   "Einstellungen" and then save with nothing extra switched on) and go on with the form. If it offers only
   "Alle akzeptieren" / "Accept all", stop: `stopped_at` "cookie".
8. Stop at the first of these and do not touch it: a consent or privacy box inside the application form (a box to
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
