---
name: jobappauto-daily
description: Run the person's daily job applications with JobAppAuto (search, cheap check, letters, forms by Claude in Chrome, one question per job, then send). Use for the scheduled task and when the person says "run my applications".
---

# Daily applications

Work in the JobAppAuto folder. Spend few tokens: the app does the work; you start it, ask once, pass on her answers. Never tick a consent box, solve a CAPTCHA, type a password or create an account.

1. Run and wait (it ends by itself). Scheduled task: `auto` (runs only when due); by hand: `run`.
   Mac: `bash "./Run daily (Mac).command" auto`   Windows: `"Run daily (Windows).bat" auto`
   If it prints `"due": false`, stop at once: no message.
   If `signed_out` is set: one notification with that sentence, then stop.
   The app checks each job cheaply, writes letters and has Claude in Chrome fill the forms itself (one session
   per run). It prints one JSON line: `ask` (the READY jobs), `sent`, `for_her`, `failed`, `next` and
   `not_today` (counts), `emails`, `counts`, `browser_help`, `today` (Today.md). Read nothing else.
2. Do not fill forms yourself. Name `browser_help` entries in step 6.
3. If `ask` is empty: one short notification with the counts, `emails` and Today.md. Stop. E-mails are never
   asked: she sends them herself.
4. If `salary_note`: add "Gehalt vorläufig."
   Ask her once, by one notification to her phone, in plain German: one numbered line per `ask` job (this run's),
   "<Nr>. <Arbeitgeber>: <Stelle> (Anschreiben: <letter>)", then
   "Antworten pro Nummer: ja / nein / später, oder: alle ja / alle nein". Add the `counts` sentences, `emails`
   ("5 E-Mails bereit: öffnen und senden"), the FOR HER count and Today.md.
   Each job is asked once, ever; never ask again about a job of an earlier run.
5. Pass on her answers, in this run only (job names: a word of the employer, or the id). A yes makes the app send
   that form once through Claude in Chrome; it counts as sent only with the page's confirmation:
   `... answer yes <names>`, `... answer no <names>`, `... answer later <names>`, or `... answer yes all` /
   `... answer no all`. Before you end, always run `... answer rest` (no answer means later).
6. End with one short message: what was sent (with the page's confirmation), what waits for her at the Mac
   (FOR HER, e-mail drafts to open and send), and the Today.md path.
