# Stage 13: maintenance from the job archive

Every 25 applications or once a month (the person asks "update my CVs" or you see it in STATE.md):

1. Read `Bewerbungen/Stellenarchiv/index.csv` and the full ads of applied and skipped jobs (`Bewerbungen/Stellenarchiv/<year>/`). Compare applied, skipped and dropped jobs, results per family (tracker column "Ergebnis"), recurring requirements, new titles.
2. Run `tools/ats_check.py` with the archive folder as vacancy input (the archived files carry `primary_family`; copy them to a temporary folder with `claude_family` set to that value) to find requirements the CVs do not cover. Only T1-supported terms may be added.
3. Write a proposal to `workspace/reports/maintenance_<date>.md`: what changes, which version (E evidence, R families, M master, B CVs, C letters, K keywords). Ask the person to approve each change. Never rewrite past tracker rows.
4. After changes re-run `ats_check.py`, `validate_bank.py` and the stage 9 test. Every 3 to 6 months repeat a light stage 3 (about 50 new vacancies) to see whether the market moved.
5. **ATS re-setup** (when the person says "ATS re-setup", after they saved skills with "Used it here" or "I know it (basic)" in the app's Keywords section; the app adds them to every family CV by itself): read `workspace/ats_resetup.md`. For each fact listed, with the person: decide whether it belongs in a letter story or proof paragraph; if yes, follow stage 5b for that experience only (one question at a time, nothing beyond what the fact and the person's answers say), and stage 7 for the paragraph bank. A fact marked basic (T2) is never told as experience. Then note in STATE.md that the re-setup is done; the app's next packages use the new facts.

6. **Strengthen my profile** (when the person says "strengthen my profile", or after the app's letters asked
   questions; Track B with writer B): run the tool `tools/profile_questions.py` with `collect --folder .`. It lists,
   in `Profile questions.md`, what the ads ask for and her files do not answer, merged and ranked by how many ads
   ask (at most 12). Ask the person one question at a time, in German, as written there. For each:
   - yes: ask for the one detail the question names and which of her jobs it was; write it as one formal German
     sentence in her words, read it back, and only after her okay run the tool with
     `answer Qnn yes --station <station id> --statement "<Satz>"`. It becomes a confirmed fact (source: her answer,
     with the date) and the letters use it as experience from then on.
   - no: run the tool with `answer Qnn no`. It is never asked again, and the letters write it only as something
     she wants to learn.
   Never add a number, tool, employer or certificate she did not say. Note the answers in STATE.md.
   (The tool has its own tests, tests/test_profile_questions.py; the persona run does not run it.)

## Skills round (once after the family CVs exist, and whenever the person says "skills round")
The person should not have to pick keywords job by job. Do this once, so the app already knows their skills:
1. Run `python3 tools/profile_questions.py market --folder .`. It collects the skills, tools, methods and tasks the ads of the person's families ask for ("Skills the market asks for", `out/market_skills.json`), keeps each in the tracker on the sheet "Marktbegriffe" (term in the ad's words, family, number of ads, first and last seen, the person's status, the station, in how many CVs and letters it was used), and adds each term their files do not back as one question to `Job App Docs/profile_questions.yaml`. That file is the one question store of the setup and the app (profile enrichment included): no term is asked twice, and a term already answered or marked "Not mine" is never asked again. The daily run does the same after every run.
2. Show them as one list in boxes of four and ask per skill, one click each: "Used in a job or study" (then which one, offered as choices), "I know it (basic: course or self-study)" or "Not mine". Ask nothing else; never suggest claiming a skill.
3. Store each answer of a market question with `python3 tools/profile_questions.py answer P<nn> used --station <station id> --statement "<German sentence>"`, `... answer P<nn> basic` or `... answer P<nn> no`. A "used" without a station is used only as general experience. Families that ask for the term are listed in `out/families_to_update.json`: rebuild their CVs and letters (stages 4 and 6 for those families only), then clear their entries. Write other answers as a confirmed fact on the person's word (`tools/detail_agent.py` or the app's Keywords window does the same): applied facts with their job or study, basic ones on the Grundkenntnisse list (`tier2_skills`), "Not mine" in `Job App Docs/ats_not_mine.yaml`. Basic knowledge is never written as experience.
4. Later, whenever the person explains how they had a term ("I did that at <employer>", "I know it from a course"), store it with `python3 tools/profile_questions.py explain "<term in the ad's words>" used|basic|no --station <id> --statement "<sentence>"`: it goes into their files like an answer, and the families that ask for the term are marked for the update of step 3.
5. Run the checks of stage 11 again. From then on the app's Keywords window only shows skills that are new in an ad.
