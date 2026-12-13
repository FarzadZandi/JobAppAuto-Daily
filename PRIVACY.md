# Privacy

Candidate sources, generated documents, application records, and configuration stay local in `workspace/`, `Job App Docs/`, `Bewerbungen/`, and ignored root files. The setup chat reads only material the person connects. At application time Claude Haiku receives job text, relevant CV and letter excerpts, and answer-bank facts through the person's own Claude Code sign-in. Never publish private folders. Run `python tools/check_privacy.py <folder>` before sharing.

## The browser extension (Track B, extension_mode: uploads)

The app's own extension reads its files (the form data and the PDFs) from its own folder. It makes exactly one call
outside itself: after it has put the files into a form's file fields, it sends a short report (which file went into
which field, which field stayed empty) to the jobfilter app on this computer, at `http://127.0.0.1:<port>/ext/upload-report`
(or `localhost`). Any other address is rejected in the code; nothing goes to the internet. The report holds the field
labels and the file names, no file content. The app keeps it in the package (`upload_report.json`).

Claude in Chrome, the second extension, works through the person's own Claude sign-in, under Anthropic's terms; it
reads the form pages it fills and the form data of the job (her contact details, the letter text).
