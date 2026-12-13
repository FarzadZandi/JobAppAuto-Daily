# Job application package for Germany

Version 2.0.0 (2026-11-30); what changed, with before and after numbers: `CHANGELOG.md`. Tested automatically on Windows, macOS and Linux (Python 3.11 and 3.12), including the Windows and Mac start files and a full run of a fictional applicant through the guide and the app.

This package helps one person derive evidence-based CV families, build German ATS CVs and cover-letter templates, filter jobs, adapt the CV to each job, write letters from short true stories, fill forms, and archive application records. It never submits an application, accepts consent, solves a CAPTCHA, or enters a password.

You need Windows 10/11 or macOS, Python 3.11 or newer, the Claude desktop app with a Pro or Max plan, and your CVs and supporting documents. Until the first prepared application there are three sittings: about 35–55 minutes of your own time for the questions and checks, plus 45–60 minutes for installing the app (estimates, not timed with a real person).

1. Put this folder on your computer.
2. In the Claude desktop app, start a chat and connect this folder.
3. Type: `Read START_HERE.md in the connected folder and follow it.`
4. Answer the questions and add documents when asked.
5. To resume, return to the same chat and type `continue`.

## How it works

### 1. Replication: from this repository to a working setup

Part 1 runs in one Claude chat (Claude does the research and writing; the person answers and approves): every fact goes into an evidence ledger, each fact is asked once, and what the documents say is shown as one list to check. The market search, the CVs and the letters need no question; the person sees them together in sitting 2. Stories from the person's work (details asked one at a time, told only from confirmed facts) come later and are optional. Part 2 installs and configures the app on the person's computer. Details: `START_HERE.md` and `guide/`.

```mermaid
flowchart TD
    subgraph GET["Get the package"]
        direction TB
        G1["Download or clone this repository"]
        G2["Claude desktop app: new chat,<br/>connect the folder"]
        G3["Type: Read START_HERE.md<br/>and follow it"]
        G1 --> G2 --> G3
    end

    subgraph CHAT["Part 1, one Claude chat: sitting 1, then Claude alone, then sitting 2"]
        direction TB
        C0["Capability check: folder, shell, Python tools,<br/>web search, OS; resume from workspace/STATE.md"]
        S1["Sitting 1, stage 1: one box of questions,<br/>documents and profiles into the folder"]
        S1d["The CV read into the fact store,<br/>one box about the documents;<br/>each fact is asked once"]
        S2["2 Evidence ledger: every fact with its source,<br/>T1 applied, T2 basic, U unclear;<br/>every number with its provenance"]
        S2l["2 One list read once and corrected;<br/>one by one only numbers, conflicts<br/>and facts without a source"]
        S3["3 Market search done by Claude itself,<br/>without questions: 200-300 real ads,<br/>40 holdout, 25 negatives"]
        S4["4 Families: proposals, topic model,<br/>overlap and coverage tests"]
        S4q{"Smallest N that passes all tests,<br/>holdout kappa at least 0.7?"}
        S5["5 Master CV, Teil A to E"]
        S6["6 One ATS CV per family<br/>and the CV data for forms"]
        S7["7 Letter blocks: paragraph bank,<br/>app template, one template per CV"]
        S8["8 Validation on the holdout ads"]
        S8q{"Families stable?"}
        S9["9 keywords.json for the app,<br/>tested with score-folder"]
        R2["Sitting 2, one box: the kinds of work found,<br/>the CVs, one letter, the settings"]
        C0 --> S1 --> S1d --> S2 --> S2l --> S3 --> S4 --> S4q
        S4q -- "no: merge or split by rule" --> S4
        S4q -- "yes" --> S5 --> S6 --> S7 --> S8 --> S8q
        S8q -- "no" --> S4
        S8q -- "yes" --> S9 --> R2
    end

    subgraph APP["Part 2, sitting 3 on the person's computer: install and configure"]
        direction TB
        S10["10 Install: Python 3.11+, start file,<br/>Claude Code sign-in, browser extension"]
        S10q{"out/setup_status.json<br/>all OK?"}
        S10f["Next single fix from<br/>guide/troubleshooting.md"]
        S11["11 Configure: files written from the fact store,<br/>company feeds, searches, attachments"]
        S11e["11 The app's facts: Evidence ledger nachweise.yaml,<br/>one CV selection file per family,<br/>form agent on"]
        S10 --> S10q
        S10q -- "no" --> S10f --> S10
        S10q -- "yes" --> S11 --> S11e
    end

    subgraph LATER["Later, optional: at any time, nothing is redone"]
        direction TB
        L1["5b Detail agent: one question at a time<br/>for what an experience lacks;<br/>confirmed answers go into the ledger"]
        L2["5b Experience bank: STAR story, CV lines,<br/>50 and 150 word answers;<br/>on in the app when it prints OK"]
        L3["Fine tuning of a CV, another CV version,<br/>tool levels for forms"]
        L1 --> L2
    end

    G3 --> C0
    R2 --> S10
    S11e --> R(["12 First prepared application together,<br/>then daily use"])
    R -.-> L1
    R -.-> L3
```

### 2. Job application: daily use

Finding and scoring jobs, building each job's CV and choosing its stories use no Claude tokens. Claude Haiku runs only after the person presses "Ich bewerbe mich", through the person's own Claude plan: the letter's opening and fit paragraph, optional rewording of CV lines, and one request per new form for the fields the rules do not know (a form seen before costs nothing). Every generated line is checked against the evidence ledger.

```mermaid
flowchart TD
    subgraph FIND["Prepare: find and score jobs, no Claude tokens"]
        direction TB
        F1["Arbeitsagentur searches<br/>urls.txt"]
        F2["Company career feeds<br/>Greenhouse, Lever, Ashby, SmartRecruiters"]
        F3["Manual links<br/>XING, LinkedIn, StepStone alerts"]
        F4["Authorised CSV import"]
        F5["Skip jobs already seen<br/>seen.sqlite"]
        F6["Score with keywords.json: formats,<br/>exclusions, title gate, CV family"]
        F7{"Band"}
        F8["Requirement matrix from the ad:<br/>tasks, must, nice, tools"]
        F9["CV for this job: built from the CV data,<br/>bullets, order, skills and profile adapted;<br/>every change listed with its ad term"]
        F10["Two stories of the experience bank<br/>that serve the ad best: proof paragraphs"]
        F11{"Evidence checker:<br/>every line against the ledger"}
        F12["Package per job: CV, letter brief,<br/>full ad, form data"]
        F1 --> F5
        F2 --> F5
        F3 --> F5
        F4 --> F5
        F5 --> F6 --> F7
        F7 -- "PRIORITY, REVIEW,<br/>DE REQUIRED" --> F8 --> F9 --> F10 --> F11
        F11 -- "passes" --> F12
        F11 -- "unconfirmed detail" --> F13["Shown to the person,<br/>never printed"]
        F7 -- "DROP" --> F14[("Stellenarchiv: dropped or expired,<br/>index line only")]
    end

    subgraph APPLY["Apply: one job at a time"]
        direction TB
        A1["Queue in the app: PRIORITY first,<br/>Arbeitsagentur CAPTCHA jobs last"]
        A2["Apply next: opens one form<br/>or prepares an e-mail application"]
        A3["Extension fills known fields: profile, answer bank,<br/>work and education entries, skills, languages;<br/>uploads the CV, letter slot waits"]
        A3k["Knock-out questions (work permit, salary,<br/>degree, years, notice, relocation)<br/>wait in the panel: Use this"]
        A3m["A form seen before: stored mapping<br/>fills the other fields, 0 tokens"]
        A4["CV dialog: family CV and this job's CV<br/>side by side; undo any change"]
        A4k["ATS Match (setting ats_match): keywords of the ad<br/>found locally, matched to confirmed facts;<br/>Keywords section: estimate, keywords without a fact,<br/>I have this / Not mine, build again"]
        A4q{"Person decides"}
        A5["Green button: Ich bewerbe mich"]
        A6["Claude Haiku on the person's own plan:<br/>letter opening and fit paragraph;<br/>optional rewording of CV lines;<br/>with ats_match one request: skills, task bullets<br/>and letter from the backed keywords"]
        A6m["Form agent: one Haiku request per new form<br/>maps unknown fields to key names, never values"]
        A6c{"Evidence checker"}
        A7["Letter DOCX and PDF: template<br/>plus the two stories"]
        A8["Extension attaches the letter, fills the mapped fields;<br/>the person checks the form agent's fields<br/>and corrects them in the panel"]
        A9["Person checks every field and submits,<br/>or sends the e-mail draft"]
        A1 --> A2 --> A3 --> A3k --> A3m --> A4 --> A4k --> A4q
        A4q -- "apply" --> A5 --> A6 --> A6c
        A5 --> A6m --> A8
        A6c -- "passes" --> A7 --> A8 --> A9
        A6c -- "fails: one correction,<br/>then the standard sentences" --> A7
    end

    subgraph RECORD["Record and learn"]
        direction TB
        R1["Marked submitted"]
        R2["Answer bank learns the typed answers"]
        R3["Tracker row with CV version and letter text<br/>Bewerbungs_Tracker.xlsx; with ats_match the sheet<br/>Schlüsselwörter: ad, keywords, shares before and after"]
        R4[("Stellenarchiv: applied, full ad")]
        R5[("Stellenarchiv: skipped, full ad")]
        R1 --> R2
        R1 --> R3
        R1 --> R4
    end

    F12 --> A1
    A4q -- "skip" --> R5
    A9 --> R1
    R1 -.->|"next job"| A1
```

Never automated: submitting, consent boxes, CAPTCHAs, passwords, salary, visa and sponsorship answers.

The maintenance loop (updating CVs from the job archive) is in [docs/FLOWCHART.md](docs/FLOWCHART.md).

## Measuring on your own computer

Two double-click files print their result in plain words and write a small result file (counts and field names only,
never your texts): `Measure form agent` (about 10 short Claude Haiku requests on fictional test pages, through your own
Claude Code sign-in) and `Measure tokens` (the token counts of your applications from the app's usage log). Each
exists for Windows (`.bat`) and Mac (`.command`). How every number is measured: `docs/EVAL.md`; what is not tested:
`LIMITATIONS.md`.

## Privacy and license

Read `PRIVACY.md` before sharing files. Licensed under the Apache License 2.0 (see `LICENSE` and `NOTICE`).
Third-party material is listed in `THIRD_PARTY_NOTICES.md`.
