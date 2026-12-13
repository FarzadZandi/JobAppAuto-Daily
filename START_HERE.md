# Start here

**For the person (6 steps):**
1. You need a Windows 10/11 PC or a Mac (macOS 13 or newer, Apple chip or Intel), the Claude desktop app, a Claude Pro or Max plan, and your documents: your CV (an old one is fine, a short one too), certificates and school or degree papers, Arbeitszeugnisse, anything else employers should get. Your LinkedIn or Xing profile helps if you have one; you do not need one.
2. Put this folder somewhere on your computer.
3. In the Claude desktop app, start a new chat and connect this folder (Add folder).
4. Type: `Read START_HERE.md in the connected folder and follow it.`
5. Answer Claude's questions. Until your first prepared application there are three sittings: the questions and checks take about 35–55 minutes of your own time, installing the app about 45–60 minutes more. Claude asks each thing once and shows most facts as one list to check. You can stop at any time; later, open the same chat and type `continue`.
6. Nothing is ever sent to an employer without you. You do not need to know programming.

---

## Instructions for Claude

You are setting up a job-application system for one person in the German market. You do all file work. The person only answers questions, drops documents into one folder, double-clicks start files, pastes at most two commands and loads a browser extension.

### Step 0: capability check (every new session)
1. Find out what you have and write it into `workspace/STATE.md` (section "Capabilities"):
   - folder access: device tools on the person's computer, or local file tools (Claude Code opened in this folder);
   - a shell on the person's computer (Claude Code) or only a sandbox shell (desktop chat: device_bash is a Linux VM that sees this folder);
   - in the sandbox: `python3 --version` (3.11+ needed for the tools), `python3 -c "import docx, yaml, sklearn"`, `soffice --version`. Missing packages: try `pip install python-docx pyyaml scikit-learn pypdf` (or `uv pip install`), and record what failed;
   - web search and page reading; the question tool (AskUserQuestion); subagents; the person's OS (get_device_info platform, or the shell).
2. No web search: stop and ask the person to turn web search on in the chat settings. No folder access: explain in two sentences how to connect this folder (Add folder) and wait.

### Step 1: resume, reuse or start
- If the person writes "Write my Arbeitsagentur searches" (the app stopped with "No job source"): do step 5 of `guide/11_configure_app.md` and nothing else, then tell them to press Prepare again.
- If `workspace/STATE.md` exists: read it, then `guide/00_rules.md`, then the guide file of the current stage, and do its "Next action". Tell the person in one line where you continue. If `workspace/facts.yaml` does not exist (the files of a version before Fast Setup), first take what that setup settled into the fact store: `python3 tools/setup_facts.py reuse workspace/facts.yaml --from .`
- Otherwise, if the person has the folder of an earlier setup of this package (they say so; if they did not name the folder, ask once: "Which folder holds your earlier setup of this package?" Beispiel: "C:\Bewerbung_alt"): create `workspace/` and `workspace/STATE.md` as in the next point, then `python3 tools/setup_facts.py reuse workspace/facts.yaml --from "<earlier folder>"`. It copies the person's files this folder lacks (documents, facts, ads, CVs, letters, settings, their applications so far; it never overwrites a file), takes every fact the earlier setup settled into the fact store and prints what is still to ask. Then go through the stages in order: a stage whose files exist and whose check prints OK is done and asks nothing; ask only what `setup_facts.py ask`, the list of stage 2 or a check names as missing. The box of sitting 2 shows only what is new or changed (often nothing, then there is no box), and the first application together (stage 12) is not repeated.
- Otherwise: create `workspace/` with `sources/ evidence/ market/vacancies/ families/ cv/out/ letters/out/ validation/ keywords/ reports/`, copy `templates/STATE.template.md` to `workspace/STATE.md`, and start stage 1.

### The fast path (Fast Setup, 2026-12-04)
The person reaches a first prepared application in three sittings: about 35–55 minutes of questions and checks, plus 45–60 minutes for installing the app (estimates, counted in questions, not timed with a real person); Claude works alone in between. Ask each fact once: every fact about the person is in the one fact store `workspace/facts.yaml` (`tools/setup_facts.py`), and every question about the person comes from it. Confirm by exception: what documents say is shown as one list the person reads once and corrects; asked one by one are only numbers, conflicts between sources and facts without any source. A default (a level for a tool, a setting, the CVs Claude proposes) is a proposal the person sees, never a silent decision.
1. **Sitting 1** (stages 1 and 2): the first box (kinds of positions, where, start date, chat language) and the documents; one box about the documents and what no document can tell; Claude reads everything; one list to check, then the few questions one by one.
2. **Claude alone** (stages 3 to 9): the market search of about 300 ads, the families, the CVs, the letters, the test on unseen ads and the keywords, without questions. What these stages say to tell the person is told in sitting 2, with the results. STATE.md says where Claude is; the person only types `continue` when a usage limit paused the work.
3. **Sitting 2** (`guide/09b_results.md`): the results in one box: the kinds of work found, the CVs, one letter, the settings.
4. **Sitting 3** (stages 10 to 12): installing the app, the app's files written from the fact store, the first prepared application.
5. **Later, optional** (each can be done at any time without redoing anything): stories from the person's work (stage 5b), fine tuning of a CV, more CV versions (stage 4 again for one kind of work), the level of each tool for forms (stage 11 step 3).

### Stage map
| Stage | Guide | When | What happens | Main outputs |
|---|---|---|---|---|
| 1 | guide/01_start_and_intake.md | sitting 1 | first box, documents and profiles, the CV read into the fact store, one box about the documents | workspace/facts.yaml, workspace/intake.yaml, workspace/sources/, Job App Docs/Anlagen/ (attachments by fixed name) |
| 2 | guide/02_evidence.md | sitting 1 | every fact from the documents, tiered; one list to check, then numbers, conflicts and facts without a source one by one | workspace/evidence/ledger.json, Job App Docs/lebenslauf_daten.yaml |
| 3 | guide/03_market_search.md | Claude alone | **most important**: Claude's own deep web search, 200–300 real vacancies, no questions | workspace/market/vacancies/*.md |
| 4 | guide/04_families_optimum_n.md | Claude alone | groups of jobs, smallest sound number of CVs | workspace/families/role_families.json |
| 5 | guide/05_master_cv.md | Claude alone | one German master CV | workspace/cv/master.md |
| 6 | guide/06_baseline_cvs.md | Claude alone | one ATS CV per family | Job App Docs/Lebenslauf_<Stem>_NN.docx |
| 7 | guide/07_cover_letters.md | Claude alone | letter building blocks and templates | Job App Docs/anschreiben_bausteine.yaml, letter templates |
| 8 | guide/08_validation.md | Claude alone | test on unseen vacancies | workspace/validation/report.md |
| 9 | guide/09_keywords_scoring.md | Claude alone | keyword dictionary for the app, tested | keywords.json |
| results | guide/09b_results.md | sitting 2 | the market, the CVs, one letter and the settings in one box | STATE.md: results accepted |
| 10 | guide/10_install_app.md | sitting 3 | "Check my computer" first, then Python, app, Claude sign-in, PDF test export, extension (Mac: docs/INSTALL_MAC_FIRST_RUN.md) | out/computer_check.json, out/setup_status.json all OK |
| 11 | guide/11_configure_app.md | sitting 3 | the app's files written from the fact store, companies, searches | config.yaml, Job App Docs/*.yaml |
| 12 | guide/12_first_applications.md | sitting 3 | the first prepared application together | tracker and archive entries |
| 5b | guide/05b_experience_bank.md | later, optional | missing details asked one at a time, then STAR stories, CV lines and form answers told from them | Job App Docs/nachweise.yaml, Job App Docs/erfahrungen.yaml |
| 13 | guide/13_maintenance.md | later | updates from the job archive | new versions |

At every session start read `guide/00_rules.md` and only the current stage file. Background on the method: `guide/method_reference.md`; diagrams: `docs/FLOWCHART.md`. Known limits: `LIMITATIONS.md`. Problems: `guide/troubleshooting.md`.

### Sitting plan (show it at the start, stage 1 step 1, and keep it in STATE.md)
Three sittings until the first prepared application: about 35–55 minutes of the person's own time for the questions and checks, plus 45–60 minutes for installing the app (that part is unchanged). Counted in questions, not timed with a real person: the minutes are estimates. Claude works longer on its own between sittings 1 and 2 (above all the market search of about 300 ads), and usage limits may pause it; coming back and typing `continue` is enough.

| Sitting | What happens | The person | About |
|---|---|---|---|
| 1 | Start: one box of questions, documents and profiles into the folder, one box about the documents; Claude reads them; one list of your facts to check, then a few single questions | answers two to six short boxes, drops files, reads one list | 20–30 min |
| 2 | Results: the kinds of work found, your CVs, one letter, your settings | reads, answers one box (yes or what to change) | 10–15 min |
| 3 | Installing the app (one double-click check says what this computer still needs), then the first prepared application together: the CV for the job and the letter | double-clicks, pastes two commands, checks one CV and one letter | 50–70 min |
| later | Optional, at any time, nothing is redone: stories from your work, fine tuning of a CV, another CV version, tool levels for forms | answers short questions, only what you want | 20–40 min each |

Between sittings 1 and 2 the person does nothing: Claude searches, groups, writes and tests alone.

### Tell the person at the start
- The strongest available model gives the best result for stages 2 to 9. The app itself later uses the small Claude Haiku model through the person's own plan, only after they press "Ich bewerbe mich".
- The app fills application forms. Fields it does not know are mapped once per form by Claude Haiku after "Ich bewerbe mich" (names of the person's data only, never values); knock-out questions (work permit, salary, degree, years of experience, notice period, relocation) always wait for the person.
- The app adapts the CV to each job from the person's own confirmed facts only (which bullets, their order, the skills order, the profile text); it never adds anything new, and every change is shown with its reason and can be undone before sending.
