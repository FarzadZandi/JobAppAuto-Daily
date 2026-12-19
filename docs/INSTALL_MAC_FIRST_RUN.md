# First install on a Mac: Track B, the daily applications (Thursday 17 Dec list, release 11)

For the person installing Anahita's app on a Mac with an Apple chip, current macOS, Google Chrome, Microsoft Word and
a paid Claude plan (Pro or Max). Nothing of Track B has run on a real Mac before this install. It was built and tested
on Windows (her PC) and Linux (the test suite), with the Mac lines checked by reading and by running the Mac start files
on Linux from a folder path with spaces. Each step says what it should show; when it shows something else, the two
most likely causes and their fix follow. Allow about 60 minutes for the install and about 60 more for her answers.
Keep the Mac's login password at hand.

This list is for release 11 (repository FarzadZandi/JobAppAuto-Daily). Sending is
switched off in this release: the app prepares everything, fills the forms and attaches the files; Anahita looks at each
form and presses Send herself. A yes on her phone marks a job "approved, send it yourself". Leave it off for the first
week.

Bring along: the migration zip from the PC (`_migration/JobAppAuto_Anahita_migration_2026-12-15e.zip`, by USB stick or
AirDrop, never by e-mail or GitHub) and her real documents as PDF.

The folder can be anywhere in the home folder; a path with spaces is fine. Not in Desktop, Documents, iCloud Drive or
OneDrive: Chrome and Word then ask for folder access again and again, and a sync program can hold files while the app
writes them. Nothing in the app assumes OneDrive.

## Install order

| # | Do this | It should show | If not: the two most likely failures and their fix |
|---|---|---|---|
| 1 | Copy the package folder (GitHub: Code > Download ZIP, double-click the ZIP) to the home folder (Finder > Go > Home) | a folder with `Check my computer (Mac).command`, `Start jobfilter (Mac).command`, `Run daily (Mac).command`, `extension` | a) It sits in Downloads or iCloud: move it to the home folder. b) Only a ZIP: double-click the ZIP once more. |
| 2 | Double-click `Check my computer (Mac).command` | a Terminal window with "jobfilter computer check, macOS ... on arm64" and OK or MISSING lines | a) "cannot be opened": macOS 13/14: right-click, Open, Open. macOS 15 or newer: Done, then System Settings > Privacy & Security > Open Anyway, password. b) "no access privileges" (the run bit was lost): in Terminal type `bash ` (with a space), drag the file into the window, Enter. |
| 3 | If "MISSING Python": install Python 3.13 from python.org/downloads/macos, then double-click `Install Certificates.command` in Applications > Python 3.13; run the check again | `OK  Python: Python 3.13...` | a) Still too old: the Terminal's own `python3` is Apple's 3.9; finish the python.org installer. b) Later "CERTIFICATE_VERIFY_FAILED" in the job search: the certificates step was skipped. |
| 4 | Answer `y` when the check offers to install the app's packages | "Installing the app's packages", then `OK  app packages` | a) No internet or a captive Wi-Fi: connect, run again. b) "runs as administrator (sudo)": close, double-click again; never `sudo`. |
| 5 | Open Microsoft Word once by hand, sign in, close every window it shows, quit Word (Cmd+Q) | Word opens and closes without questions | a) Word asks to activate: sign in with the Microsoft account that has the licence. b) A "What's new" or template window: close it, quit with Cmd+Q. |
| 6 | Install Claude Code: in Terminal paste `curl -fsSL https://claude.ai/install.sh \| bash`, then `~/.local/bin/claude auth login`; sign in with her paid Claude account in the browser. Then `~/.local/bin/claude update` | "Login successful"; `~/.local/bin/claude --version` shows 2.1.325 or newer | a) "command not found: claude": use the full path `~/.local/bin/claude`. b) Signed in with an API or Console account: `~/.local/bin/claude auth logout`, log in again and choose the Claude account (Pro or Max). Never an API key. |
| 7 | Run `Check my computer (Mac).command` again; answer `y` to the one Claude test request | `OK  Claude Code: ... signed in with your Claude plan`; `OK  PDF engine: Microsoft Word for Mac ...; test export with Word` | a) "Terminal wants to control Microsoft Word" was refused (-1743): System Settings > Privacy & Security > Automation > Terminal > Microsoft Word on. b) "Grant File Access" in Word: click Grant once; the app copies each document into Word's own folder, so it asks only once. |
| 8 | Install Google Chrome. In Chrome install **Claude in Chrome** from the Chrome Web Store and sign in to it with the same Claude account as in step 6. Then in Terminal: `~/.local/bin/claude -p --chrome "Open example.org in a new tab and reply with the page title only."` | Chrome opens a tab with example.org; Terminal prints "Example Domain" | a) "Claude in Chrome is not connected" or no tab: Chrome must be open with the extension signed in; quit and reopen Chrome, run again. b) A permission card in Chrome ("Allow Claude to use this site"): allow it for 127.0.0.1 once; the forms of real employers ask per site and the app reports it under FOR HER ("Chrome asked for a permission"). |
| 9 | In Chrome open `chrome://extensions`, switch on Developer mode (top right), Load unpacked, choose the `extension` folder of the package; pin the icon. Same Chrome profile as Claude in Chrome | the jobfilter icon, version 2.18.0 or newer | a) "Manifest file is missing": you chose the package folder; choose `extension` inside it. b) After an app update the version is old: press the reload arrow on the jobfilter card (only the person does this). |
| 10 | Double-click `Start jobfilter (Mac).command` (approve once, as in step 2) | "First-start setup check" lines, then the app in its own Chrome window at 127.0.0.1:8791 | a) No window opens: open `http://127.0.0.1:8791` in Chrome. b) "another program uses port 8791": quit it or restart the Mac. |
| 10a | Her setup from the PC: quit the app, unzip the migration package and copy its contents over the package folder (see its `READ_ME_FIRST.md`, section a), start the app again | My search shows her three CV versions and her search list | a) The app shows an empty setup: the files went into a subfolder; copy the contents, not the folder. b) A file is refused as read-only: quit the app first. |
| 10b | "Confirm before the first run": go through the first section of `READ_ME_FIRST.md` with Anahita (relocation, travel, licence, work permit, start date, notice period, languages, LinkedIn address, salary). She says yes or corrects each one in My search | every answer is hers; the salary question S01 is answered or left open on purpose | a) No salary yet: fine, jobs that ask for one wait under FOR HER. b) She changes travel or relocation: more jobs come in on the next run. |
| 10c | Her profile questions: the first 15 marked questions in `Profile questions.md` (My search > Strengthen my profile). For each yes she names the job it belongs to and one sentence in her own words | each answer is saved; a yes shows under that job in her experience library | a) "could not be saved": give HQ the exact line. b) She is unsure: "no" or leave it open; nothing is guessed for her. |
| 11 | Her attachments: put her documents as PDF into `Job App Docs/Anlagen/` under exactly these names: `Unterlagen_gesamt.pdf` (required: all ordinary documents in one PDF, education first), optionally `Zeugnisse.pdf`, `Arbeitszeugnisse.pdf`, `Zertifikate.pdf`, `Aufenthaltstitel_Ausweis.pdf` (only for fields that ask for it), other files in `Weitere/`. Then in the app: My search > Change > Your attachments > **Confirm this list** | each type "found (pages, size)" and "Confirmed." | a) "placeholder": the file still says PLATZHALTER; replace it with the real document. b) "could not be saved": another program holds anlagen.yaml; close it and press the button again (the app now says so instead of failing silently). |
| 12 | Double-click `Check setup (Mac).command` | all required lines OK, "your attachments" OK | It names the one thing to fix; the setup chat reads `out/setup_status.json`. |
| 13 | Double-click `Send rehearsal (Mac).command` (Chrome open, the jobfilter window closed). It runs her whole "yes" path on a local test employer with fictional data; nothing leaves the Mac | after about a minute: `yes: OK`, `yes_error_page: OK`, `no: OK`, `later: OK`, `no_answer: OK`; the report is in `out/send_rehearsal.md` | a) `yes: not counted ...` with "unavailable": Claude in Chrome is not connected (step 8). b) "the jobfilter extension did not answer": the extension is not loaded in that Chrome profile, or is older than 2.18.0 (step 9). With sending off nothing is submitted in any case; if the lines differ from these because sending is off, note what it shows for HQ and go on. |
| 14 | Switch the runs on: in My search set "every N hours" to 5 (the migration package has it paused at 0). Then the scheduled task: in the Claude desktop app, signed in with her own Claude account, a scheduled task in this folder every 5 hours with the prompt "Run my applications" (skill `jobappauto-daily`). It runs `bash "./Run daily (Mac).command" auto`, which does a run only when one is due | the first firing prints `"due": true`, later ones `"due": false` until 5 hours passed | a) Nothing happens at night: the Mac was asleep. System Settings > Battery (or Energy) > prevent automatic sleeping when the display is off, on power. b) `"error": "Start jobfilter (Mac).command has not been run on this Mac yet"`: step 10 was skipped. |
| 15 | First run by hand: double-click `Run daily (Mac).command` | lists in the app and in `Today.md`: READY (asked on her phone; her yes means "approved, send it yourself"), FOR HER, NEXT, NOT FOR YOU TODAY. She opens a READY job, checks the filled form and the attached files, and presses Send herself | a) `Claude is signed out`: `~/.local/bin/claude auth login`, then run again. b) Every form "unavailable": Chrome was closed; it must stay open (a window may be minimised). |

## Lines that were never run on a Mac

Each was read for the Mac or run on Linux with the Mac path simulated. Report to HQ what differed.

- `Start jobfilter (Mac).command`: the Python search (python.org, Homebrew, pyenv, conda), the environment in
  `~/Library/Application Support/JobAppAuto/venv`, `nohup ... jobfilter.window`.
- `Run daily (Mac).command auto` started by the Claude desktop app's scheduled task (a shortened PATH is extended in
  the file; ran on Linux from a path with spaces).
- `Send rehearsal (Mac).command`, `Check setup (Mac).command`, `Check my computer (Mac).command` on macOS (Gatekeeper on
  the first double-click; the run bit is kept by git and by the clean package).
- Finding Claude Code: `~/.local/bin/claude`, `/opt/homebrew/bin/claude`, `/usr/local/bin/claude`, npm, volta, bun,
  pnpm and nvm folders (`jobfilter/osutil.py`, `claude_candidates`).
- `claude -p --chrome` on macOS: Claude in Chrome's connection to Claude Code, and the lean form session
  (`--strict-mcp-config`, `--setting-sources project`, `ENABLE_CLAUDEAI_MCP_SERVERS=false`). On her PC it loaded 22
  tools and Claude in Chrome. If a Mac's Claude Code drops Claude in Chrome that way, the app notices it in the
  session's tool list, runs the session again without it once and remembers that (`form_work/lean_refused.json`).
- The working folders `~/Library/Application Support/JobAppAuto/writer_work` and `form_work`.
- Word for Mac: the AppleScript export, the copy into Word's container, the Automation question, page breaks of the CV
  and letter PDFs (`jobfilter/officepdf.py`).
- The app window in Chrome on a Mac, and the jobfilter extension loaded there (uploads from its own `data/files`).
- Opening an e-mail draft (.eml) in Apple Mail ("Send Again", Shift+Cmd+D); the tracker in Excel for Mac or Numbers.
- Saving her attachment list where a file cannot be replaced: on the Mac's own disk this does not happen; the in-place
  fallback was tested on Linux only.

## What to do when a step fails

Stop at the first step that does not show what it should, and give HQ (or the setup chat) the step number, the exact
line on the screen and `out/setup_status.json`. Never work around a step: no API key in place of the sign-in, no
`sudo`, no consent box ticked, no password typed by Claude.
