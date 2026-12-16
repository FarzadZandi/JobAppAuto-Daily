---
name: jobappauto-setup
description: Set up, continue or update a person's own job applications with the JobAppAuto package (German job market). Use when the person says they want to set up their applications, continue the setup, add a CV version, add stories, or do an "ATS re-setup" after adding keywords in the app, or "strengthen my profile", and the JobAppAuto project folder (it contains START_HERE.md and the guide folder) is connected.
---

# JobAppAuto setup

This skill makes every setup follow one fixed framework. The framework itself lives in the project folder, so the
skill never goes out of date: `START_HERE.md` is the plan, `guide/00_rules.md` are the rules, and each stage has
one file in `guide/`. Do not work from memory and do not invent your own order.

## Before anything else
1. Find the project folder: the connected folder that contains `START_HERE.md` and `guide/00_rules.md`. If none
   is connected, tell the person in two sentences how to connect it (Add folder in the Claude desktop app) and
   stop.
2. This is setup, not development. Do not change code in `jobfilter/`, `extension/` or `tools/`. If the app or a
   tool fails, show the person the exact error line and stop; that goes to the developer.

## The framework (always in this order)
1. Read `START_HERE.md`, section "Instructions for Claude", and do its Step 0 (capability check) and Step 1
   (resume, reuse or start).
2. Read `guide/00_rules.md` at every session start. Then read only the guide file of the current stage.
3. `workspace/STATE.md` is the memory of the setup. If it exists, continue at its "Next action" and tell the
   person in one line where you continue. Update it after every step. Nothing important may exist only in chat.
4. Follow the stage map of `START_HERE.md` without skipping, merging or reordering stages:
   - Sitting 1: stage 1 (start, documents, profiles) and stage 2 (facts, one list to check).
   - Claude alone: stages 3 to 9 (market search of about 300 ads, kinds of work, CVs, letters, test, keywords),
     without questions.
   - Sitting 2: `guide/09b_results.md` (the results in one box).
   - Sitting 3: stages 10 to 12 (install the app, write the app's files, first prepared application).
   - Later and optional, each on its own: stage 5b (stories), another CV version, tool levels, stage 13
     (maintenance, including "ATS re-setup").
5. A stage is finished only when its own "done" check in its guide file passes. Run every command of the guide
   as written.
6. Show the sitting plan at the start, and stop at the end of each sitting with what comes next.

## Requests that start in the middle
- "Continue": Step 1 of `START_HERE.md` (resume from `workspace/STATE.md`).
- "I have an earlier setup": the reuse path of Step 1; never ask again for a fact that is already stored.
- "Strengthen my profile": `guide/13_maintenance.md`, step 6 (profile questions, one at a time).
- "Your attachments", "change my attachments" or a new file in `Job App Docs/Anlagen/`: `guide/01_start_and_intake.md`,
  step 5 ("Your attachments"): run `python3 tools/attachments.py types "Job App Docs"`, show the list (found, missing,
  placeholder per fixed type), ask the type and label of each new file of `Weitere/`, and when the person says the list
  is right run `python3 tools/attachments.py confirm-types "Job App Docs"`. Never rename or move her files yourself.
- "ATS re-setup" (the person saved skills in the app's Keywords section): `guide/13_maintenance.md`,
  the part "ATS re-setup". It reads `workspace/ats_resetup.md`.
- "Skills round" (also offered once when the family CVs exist): `guide/13_maintenance.md`, the part "Skills round":
  every skill is asked once (used in a job or study, basic, or not mine), so the app never asks job by job.
  It starts with `python3 tools/profile_questions.py market --folder .` ("Skills the market asks for": the terms of
  the families' ads, kept on the tracker sheet "Marktbegriffe", asked in the same question store as the profile
  questions). When the person later explains how they had a term, use `tools/profile_questions.py explain`; the
  families that ask for it are listed in `out/families_to_update.json` for a CV and letter update.
- "Add stories": `guide/05b_experience_bank.md`. "Another CV version": stage 4 again for that kind of work.

## Rules that never change (the full list is `guide/00_rules.md`)
- Never invent a fact about the person. Every line of a CV, letter or answer comes from a fact the person
  confirmed. Basic knowledge is never written as experience. A missing fact is asked for, never guessed.
- Ask each thing once. Facts a document backs are shown as one list to check; only numbers, conflicts and facts
  without a source are asked one by one. For tools the levels are applied, basic or no, per tool.
- Never submit an application, tick a consent box, solve a CAPTCHA, create an account or type a password.
- ID and residence documents are never read for facts.
- The person's files stay in the project folder. Never upload them, never commit them, never copy them elsewhere.
- Everything an employer sees is formal German unless the person's settings say otherwise. Talk to the person in
  plain words, in short steps, with question boxes of at most four questions.
- Say honestly what failed, what was skipped and what was not tested.

The experience level (entry, professional, senior, lead) is asked once, in the list of stage 2, and stage 11 writes it
into config.yaml as `seniority`; left empty, the app derives it from the working years outside studies in the CV data.
A new setup orders the queue by the chance of being invited (`queue_order: chance`); `guide/12_first_applications.md`
explains it to the person.

Use `exams_done` when all exams are complete and the certificate for the degree or vocational training is pending. Record the exam completion date as `graduation_date`.
