# Troubleshooting

Always start from `out/setup_status.json` (the `problems` list) and give the person one action at a time.

| Symptom | Fix |
|---|---|
| "Python 3.11 or newer was not found" (Windows) | The start file looks in the Python launcher, the PATH and the usual install folders (python.org, Microsoft Store, Python install manager, Anaconda, Miniconda, pyenv). If the person has Python, read the lines it printed under "What this computer has": a version below 3.11 needs a newer Python; nothing listed means Python is not installed. Install Python 3.12 or 3.13 from python.org with "Add python.exe to PATH" and start the start file again. |
| "The system cannot find the batch label specified" (Windows) | The start file lost its Windows line endings (an old copy, or an editor saved it). Take the file again from the repository; `.gitattributes` keeps the endings in every new copy. |
| Mac: Python too old / not found | The start file looks in python.org, Homebrew, pyenv, Anaconda and Miniconda installs. Install Python 3.12 or 3.13 from python.org (macOS installer); the python3 that comes with macOS is too old. |
| Mac: "you do not have the necessary access privileges" on double-click | A ZIP download lost the file's run permission. In Terminal: `chmod +x ` then drag the `.command` file into the window and press Enter. Then double-click it again. |
| Two copies of the app on one computer | Each copy uses its own environment (`%LOCALAPPDATA%\JobAppAuto\venv`, `~/Library/Application Support/JobAppAuto/venv`); an older copy of jobfilter keeps `...\jobfilter\venv`. |
| Environment could not be prepared | Run the start file again; if it repeats, delete the folder `%LOCALAPPDATA%\JobAppAuto\venv` (Windows) or `~/Library/Application Support/JobAppAuto/venv` (Mac) with the person's permission and start again. |
| "claude is not recognized" | Close and reopen PowerShell or Terminal. The program is in `%USERPROFILE%\.local\bin` (Windows) or `~/.local/bin` (Mac). |
| Claude not signed in | `claude auth login`, sign in with the Pro or Max account, then `claude auth status`. |
| Extension does not load | Developer mode on, "Load unpacked", choose the `extension` folder (not a file inside it). After app updates click "Reload". |
| No PDF engine | Install Word (Windows or Mac) or LibreOffice (both); with LibreOffice also Carlito (same widths as Calibri), or the CVs change their page breaks. |
| Tracker cannot be written | Close the Excel file; OneDrive may lock it for a moment, the app retries. |
| Mac: "cannot be opened" or "not opened" on double-click | macOS 13 and 14: right-click the file, Open, Open. macOS 15 and newer: Done, then System Settings > Privacy & Security > "Open Anyway" (once per file). Or in Terminal: `bash `, drag the file in, Enter. |
| Mac: PDF test export says Terminal may not control Word (-1743) | System Settings > Privacy & Security > Automation > Terminal: switch on Microsoft Word; run the check again. |
| Mac: PDF test export times out | Word is showing a window (sign-in, What's new): open Word, close it, quit Word, run the check again. Fallback: LibreOffice plus the Carlito font. |
| Mac: job search "CERTIFICATE_VERIFY_FAILED" | Applications > Python 3.x > double-click `Install Certificates.command`. |
| Mac: e-mail draft opens read-only in Apple Mail | Message > Send Again (Shift+Cmd+D) makes it an editable new message with the attachments. |
| A web page is blocked during the market search | Use another source; never work around a block. |
| Usage limit reached | Update STATE.md, tell the person to come back later and type `continue`. |
