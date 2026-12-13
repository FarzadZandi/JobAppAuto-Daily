# Results: one box in sitting 2 (fast path)

Claude did stages 3 to 9 alone. Now the person sees what came out and answers one box of four questions; nothing in it asks for a fact again. On a second run that started from an earlier setup (START_HERE.md, step 1), show only what is new or changed: the settings still open (`python3 tools/setup_facts.py settings workspace/facts.yaml`), a kind of work, CV or letter made anew; when nothing is, there is no box. The facts were confirmed in stage 2, and every setting is a proposal from the one fact store (`workspace/facts.yaml`) that the person sees here, never a silent decision.

1. **Show the results**, each as a short plain table or as the file itself:
   - the kinds of work found: per CV version its one-line reason, example titles, the number of ads and what its CV puts first (from `workspace/families/proposal.json` and `workspace/families/families.md`), with the number of ads read in total, and every merge of stage 4 with its reason ("Key Account Management would lead with the same proofs as the inside-sales CV, so it joins it");
   - the CVs (`Job App Docs/Lebenslauf_<Stem>_NN.docx`, or the PDF next to it when LibreOffice made one);
   - one finished letter: the example letter of the CV version with the most ads (`workspace/letters/out`); the others the person reads with each application before sending (stage 12);
   - the settings with their proposals: `python3 tools/setup_facts.py settings workspace/facts.yaml` (photo in the CV, other languages, driving licence, travel, sectors, what employers must not see, salary and notice period left to the person, birth date and nationality not stored, a sentence about the languages for ads that demand fluent German).
2. **Ask the box** (question tool, four questions):
   - "These are the kinds of work I found, each with its own CV. Is one missing or one too many?" (Ja, so passt es / Ändern; Beispiel: "Ändern: Stellen im Einkauf bitte auch"); with a proposal of stage 4, ask its own question (`question` in `workspace/families/proposal.json`): one click confirms the versions and the merges
   - "Is every line of your CVs right?" (Ja / Ändern; Beispiel: "Ändern: die Ausbildung bitte vor den Minijob")
   - "Is every sentence of this letter true, and does it sound like you?" (Ja / Ändern; Beispiel: "Ändern: den zweiten Absatz bitte einfacher")
   - "Are these settings right?" (Ja / Ändern; Beispiel: "Ändern: Führerschein Klasse B")
3. **Apply the answers.**
   - The settings: `python3 tools/setup_facts.py settings workspace/facts.yaml --accept`, with `--change "<key>=<value>"` for each setting the person changed.
   - A kind of work missing: add its seeds and search for it (stage 3), then let it into the families (stage 4). One too many: merge it into its neighbour or drop it (stage 4 step 8). Then build only the CVs and letters of the versions that changed (stages 6 and 7); the others stay as they are.
   - A change to a CV or the letter: change that CV's lines or the letter block (stage 6 or 7) and build it again. A line no confirmed fact backs is never added here: it goes to stage 2 step 6 as one question first.
   - Show only what changed, once more: "Is it right now?" (Ja / Ändern; Beispiel: "Ja")
4. Record R1.0 in STATE.md (results accepted, the date) and go on with stage 10. Tell the person in two sentences what comes next: installing the app (sitting 3, about 30 minutes) and the first prepared application together. Everything else is optional and can come later without redoing anything (START_HERE.md, the fast path).
