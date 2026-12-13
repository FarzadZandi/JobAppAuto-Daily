# Candidate packages: check and benchmark (2026-11-25)

Source: the three GPT web search reports in `Websearch results/`. All 30 listed repositories plus career-ops were
cloned and checked on 2026-11-25. All exist; licenses and last commits come from the clones.
Rule for reuse: MIT and Apache-2.0 code may be adapted with attribution; GPL and unlicensed repositories are read
for ideas only, no code is copied.

## Headline findings

1. No candidate works on German job ads out of the box. Their keyword and requirement logic is English and mostly
   IT-specific. We reuse designs and rules and keep our own German term handling (`tools/vacancy_io.py`).
2. `career-ops-hq/career-ops` (MIT, commit 2026-11-25) was ranked last in one report but is the strongest overall
   reference: Claude Code based, German modes (`modes/de/`), CV tailoring, application answers, a code check that
   blocks facts not in the CV, ATS vendor detection, and it never submits. It needs Node.js 22.
3. Form filling: our extension handles 33 % of 698 fields on 86 third-party test pages; 51 % stay unknown. The
   unknown fields are almost all repeating work-experience and education entries, skills and languages.

## Workstream 1: CV adapted to each position

| Repository | License | Last commit | Tests run here | German ad test | Verdict |
|---|---|---|---|---|---|
| ndf14685/resume-as-code | MIT | 2026-09-14 | 225 passed | fails: analyst ad classed as "devops" and rejected as "not a job posting" | adopt design: requirement matrix (must/nice), bullet budget per station, gates, check of the rendered file |
| leansii/vouch-skills | MIT | 2026-11-24 | 44 passed | runs, but German filler words are counted as keywords | adopt: provenance tags for numbers (verifiable, estimate, from-cv, cannot-confirm) and the verify step |
| narendranathe/tailor-resume | Apache-2.0 | 2026-08-14 | 25 passed (scorer) | fails: top "gaps" are von, gute, der, sehr | ideas only: weighted score |
| varunr89/resume-tailoring-skill | MIT | 2026-02-28 | prompts only | language-neutral | adopt: weighted matching (direct 40, transferable 30, adjacent 20, impact 10) with confidence shown |
| ledq/resumery | MIT | 2026-10-05 | none | not run | ideas: draft, review, independent re-verify |
| career-ops-hq/career-ops | MIT | 2026-11-27 | fact check run (see benchmark below) | German modes are prompts for its own workflow | ideas: German market rules in `modes/de/`, allow and forbid lists |
| ayushanand27/ats-checker, notcoderhuman/resume-intelligence, amanattar/resume-tailoring-skill, routsiddharth/resume-tailor, nuin/resume-tailor, ki11e6/resume-jd-tailor | MIT | 2026 | not run | not run | nothing the six above do not cover better |

Decision: build tailoring in our Python app. Family choice stays with our keyword scorer. Per job: requirement
matrix from the ad (German), bullet and skills selection with a budget, optional Haiku rephrasing, then the
evidence check with provenance tags.

## Workstream 2: story-telling from little real detail

| Repository | License | Last commit | Verdict |
|---|---|---|---|
| varunr89/resume-tailoring-skill | MIT | 2026-02-28 | adopt: branching follow-up questions (direct, indirect, adjacent, learning, none) driven by gaps to the ad |
| yanliudesign/behavior-question-skill | no license file (README says MIT) | 2026-09-27 | ideas only until the license is clear: four-layer questioning, one question at a time, confirm every number, story bank; the text is Chinese |
| leansii/vouch-skills | MIT | 2026-11-24 | adopt: record workflow (long answer first, then at most 3–4 questions, tag every number, show before saving) |
| mcmespinaa/job-application-toolkit | MIT | 2026-08-05 | adopt: experience bank layout and `[FILL IN]` handling |
| jerimiahmertz/star-mm-framework, Meharshitraj/resume-star-coach | none | 2026 | ideas only (no license) |
| Paramchoudhary/ResumeSkills | MIT | 2026-06-19 | rejected for facts: it encourages estimated metrics; bullet patterns only |
| sdshah09/brag-document-skill, EshaRana17/claude-job-application-skill, 0xelitesystem/star-method-builder | MIT | 2026 | nothing beyond the above |

Decision: a detail agent in the setup chat and in the app. It asks one question at a time, stores confirmed
details in the evidence ledger with a provenance tag, then writes STAR stories, bullets and form answers.
Unconfirmed details are shown to the person and never printed.

## Workstream 3: form filling learned from others

Benchmark: our `extension/filler.js` run with Playwright on the candidates' own test pages (their pages were not
copied into this repository).

| Test pages from | Pages | Fields | Filled or already correct | Unknown | Left to the person |
|---|---:|---:|---:|---:|---:|
| duanyiyao/application-assistant (Workday, iCIMS, Indeed) | 46 | 440 | 111 | 282 | 42 |
| NgoBenny/job-application-copilot-public (Workday, Greenhouse, Ashby) | 21 | 86 | 43 | 28 | 12 |
| 17nbist/jobApplier | 8 | 102 | 31 | 34 | 29 |
| Thesirloc/job-autofill | 11 | 70 | 48 | 9 | 2 |
| Total | 86 | 698 | 233 (33 %) | 353 (51 %) | 85 |

Reproducible baseline on the two MIT sources only (pinned commits, `python tools/bench/form_fixtures.py`):
67 pages, 526 fields, 29.3 % handled, 58.9 % unknown. Results: `docs/benchmarks/form_fixtures.json`.

Most frequent unknown fields: job title, company, location, role description, school, field of study, degree,
month and year of start and end, "I currently work here", skills, language and fluency. Upload fields count as
unknown here only because the run had no application package.

| Repository | License | Last commit | Size | Verdict |
|---|---|---|---|---|
| duanyiyao/application-assistant | MIT | 2026-08-06 | 28,000 lines, 48 test pages | adopt: Workday controls (date pickers, search dropdowns, repeating education and work entries, drop-zone uploads); their test pages become our regression set |
| NgoBenny/job-application-copilot-public | MIT | 2026-10-23 | 9,300 lines, 81 test files | adopt: adapter contract, per-field approval, check after filling |
| ritsth/job-autofill-extension | MIT | 2026-11-24 | 15,600 lines, 46 test files | adopt: shared controls and page-change watcher |
| tonybolivar/autograph | GPL-3.0 | 2026-05-14 | 21 adapters | ideas only (GPL); its SuccessFactors and SmartRecruiters adapters are about 75 lines each |
| ranjeet867/ApplyPilot | MIT | 2026-05-19 | no tests | caution: one automatic click on a submit button (`src/content/jobPage.ts` line 1510); Personio and join.com are page detection only, no form handlers |
| 17nbist/jobApplier, Thesirloc/job-autofill, samibutt77 | none | 2026 | | benchmark pages only, no code |
| muhammad-saadd/applyai, Shahazeer, Kaitzz | MIT | 2026 | | nothing beyond the above |

None of the candidates contains German field names (Vorname, Anschreiben, Lebenslauf). None has handlers for
softgarden, join.com, d.vinci or rexx. German portals remain our own work.

Decision: first fill repeating work-experience and education entries, skills and languages from the CV data
(biggest gain), then Workday controls after the application-assistant design, then the adapter contract.

## Workstream 4: agents (report of 2026-11-27)

| Repository | License | Last commit | Checked how | Verdict |
|---|---|---|---|---|
| career-ops-hq/career-ops | MIT | 2026-11-27 | read; fact check run on German test CVs (below) | adopt rules: knock-out question scan before any answer, per-portal quirks (Lever checkboxes can trigger a CAPTCHA, so they stay with the person; re-rendering dropdowns), duplicate-application check. Its form filling runs inside the coding assistant with a large model, too token-heavy for our Haiku budget |
| skkhub/AI-form-filler-crx | MIT | 2026-10-14 | read (1,700 lines) | adopt design: the model returns structured fill actions, never code; the mapping is cached per form and replayed without a model call |
| deepak0x/ai-form-filler | MIT | 2026-07-19 | read (980 lines) | ideas only: one Claude Code call per form with the field list; contains an auto-submit option, so no code is taken |
| anthropics/claude-quickstarts (browser demo), browserbase/stagehand, browser-use/browser-use | MIT | 2026-11 | read | rejected as default: screenshot and click loops, token-heavy, need an API key and act autonomously. Possible later as an optional helper |
| pydantic/pydantic-ai, langchain-ai/langgraph | MIT | 2026-11 | read | rejected: a framework dependency for something our app does with one Claude call and a JSON schema |
| skyvern-ai/skyvern | AGPL-3.0 | 2026-11-27 | read | rejected: license and CAPTCHA solving |
| simular-ai/Agent-S | Apache-2.0 | 2026-11-27 | read | rejected: controls the whole desktop |
| sh78ba/Interviewa | AGPL-3.0 | 2026-07-26 | read | rejected: license, interview simulation |

Decision, form agent: a small "field mapper" inside our extension and app. For fields the rules do not
recognise, one Haiku call per form gets a compact list (label, type, options, section) and the names of the
profile and CV fields, never their values. It returns field-to-key pairs or "ask the person". The mapping is
cached per portal and form, so the same form costs no tokens the second time. Values are filled locally. It never
clicks a button. Expected input: about 4 unknown fields per test page, a few hundred tokens per new form.

Decision, detail agent: no framework. In the setup chat Claude asks the questions itself; in the app one Haiku
call with a JSON schema proposes the next question. Rules from varunr89 and vouch-skills (workstream 2).

## Fact-check benchmark (German test CV with invented claims)

Invented in the test text: employer "Beispiel AG" (real: GmbH), title "Senior Data Scientist", tools SAP and
Snowflake, "35 %", "40 Produktgruppen", "Team von 12 Analysten" (12 exists in the source in another context).

| Checker | 35 % | 40 | SAP (basic knowledge) | Snowflake | Employer | Title | 12 in wrong context |
|---|---|---|---|---|---|---|---|
| Our current check (`jobfilter/hooks.py`) | caught | caught | caught | missed | missed | missed | missed |
| career-ops `verify-cv-facts.mjs` | caught | missed | missed | missed | missed | missed | missed |

career-ops states that its wording checks cover only English and Chinese. vouch-skills needs its own corpus
format and was not run on this text. Result: the Evidence Core is built on our checker and adds what is missing:
employers, titles and tools must exist in the ledger; a number counts only next to the fact it belongs to;
provenance tags from vouch-skills; allow and forbid lists as in career-ops.

## Final selection

| Workstream | Built on | Adapted from (MIT) | Ideas only |
|---|---|---|---|
| Form filling | our extension | application-assistant (Workday controls, test pages), job-application-copilot (adapter contract, per-field approval, check after filling), ritsth (shared controls, page watcher) | autograph (GPL), career-ops portal quirks |
| Form agent | our extension and app | AI-form-filler-crx (structured actions, cache per form) | ai-form-filler, career-ops knock-out scan |
| Evidence core | our checker | vouch-skills (provenance tags, verify step) | career-ops (allow and forbid lists) |
| CV tailoring | our scorer and CV builder | resume-as-code (requirement matrix, bullet budget, gates), varunr89 (weighted matching) | tailor-resume, resumery, career-ops German modes |
| Story agent | our ledger | varunr89 (branching questions), vouch-skills (record workflow), job-application-toolkit (experience bank) | behavior-question-skill (no license file) |

No package is taken whole: none handles German ads or German forms, and the agent frameworks are too heavy for
the default install.

## Open points

- yanliudesign/behavior-question-skill: license file missing; ideas only.
- Haiku accuracy of the field mapper is not measured yet (needs a signed-in Claude Code); measured in the Form
  Agent chat on the third-party test pages.
