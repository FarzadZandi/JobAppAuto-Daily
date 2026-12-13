# Third-party notices

JobAppAuto is licensed under the Apache License 2.0 (see `LICENSE` and `NOTICE`). This file lists all
third-party material the project uses. Rules (`docs/dev/CHAT_RULES.md`): MIT and Apache-2.0 code may be adapted
with attribution here; GPL and unlicensed repositories are read for ideas only (no code, no test pages).

## Adapted into this repository

| Repository | Commit | Files (theirs → ours) | License |
|---|---|---|---|

None yet. Add one row per source in the same commit as the adapted code, and keep the source's copyright line
and license text in the header of each adapted file.

## Design ideas, no code copied

| Repository | Commit | Idea | Our files | License |
|---|---|---|---|---|
| https://github.com/duanyiyao/application-assistant | `e795a42bfe058c65f1530bbf68c9a1f09dea7f1d` | entry sections found by their heading or Workday `data-automation-id`; repeatable records and editor dialogs; "Other" school plus free text | `extension/entries.js` | MIT |
| https://github.com/strelov1/freehire | `2a781b3997e28f0155bfb421d27318a0ae62ae46` | public structure of the Personio and softgarden application forms (field names, German labels, document categories), read in `extension/lib/fixtures/personio-de.html` and `softgarden-de.html`; our own synthetic pages, no markup copied | `tests/fixtures/forms/portal_personio.html`, `portal_softgarden.html`, `extension/portals.js` | MIT |
| https://github.com/leansii/vouch-skills | `f8ca9dfe44ff7ce048197e63c7e611aaf5ad3462` | provenance tag per number (verifiable, estimate, from-cv, cannot-confirm) and their order of caution, read in `skills/vouch/references/provenance.md` and `scripts/vouch_common.py`; numbers glued to letters are names and years are dates. Our rules differ where HQ set them: from-cv numbers may be printed, an estimate only with rund, etwa or circa. Own code, German number formats, no code copied | `jobfilter/ledger.py`, `jobfilter/evidence.py`, `jobfilter/germantext.py`, `nachweise.example.yaml`, `templates/evidence_ledger.schema.json` | MIT |
| https://github.com/career-ops-hq/career-ops | `c48d426bcaf344edb41f3c87c4e32faee31deb71` | the person's own allow list and forbidden phrases for the fact check (`config/cv-facts.json`: allow_facts, forbidden_phrases) | `allow_list` and `forbidden_phrases` in `answers.example.yaml`, `jobfilter/evidence.py` | MIT |
| https://github.com/ndf14685/resume-as-code | `efe916b4d921879ac01596b74dc6816ee0b06ea5` | requirement matrix with priority, weight and mentions, strongest priority wins (`src/resume_as_code/jdspec.py`); experience ranking with rank decay, bullet bands high, medium and low, floors and trimming to a total (`src/resume_as_code/matching.py`). Our matrix reads German ads with its own rules (their lexicon is English and IT-specific); own code, no code copied | `jobfilter/requirements.py`, `jobfilter/tailoring.py` | MIT |
| https://github.com/varunr89/resume-tailoring-skill | `9a4a0f20f5983d1b533627b8c5191acd1ca0cd89` | weighted matching of experience to requirements: direct 40, transferable 30, adjacent 20, impact 10, confidence bands (`matching-strategies.md`). Our criteria are rules on German words, compounds and tools; its reframing strategies that raise scale ("Led ...") are not used. Own code, no code copied | `jobfilter/tailoring.py` | MIT |
| https://github.com/leansii/vouch-skills | `f8ca9dfe44ff7ce048197e63c7e611aaf5ad3462` | record workflow for one achievement (`skills/vouch/references/record-guide.md`): the person's long account first, then questions only for what is missing (the own part against the team's, scale, before and after), every number with its tag, no gap filled with plausible text. Our questions are one at a time, at most four follow-ups, over seven facets and in German ledger statements; own code, no code copied | `jobfilter/detail.py`, `tools/detail_agent.py`, `guide/05b_experience_bank.md` | MIT |
| https://github.com/varunr89/resume-tailoring-skill | `9a4a0f20f5983d1b533627b8c5191acd1ca0cd89` | branching discovery questions for a gap of the target jobs (`branching-questions.md`): direct, indirect, adjacent, learning or none, and the number of target jobs that ask for it decides the order. Ours: four answers (done, similar, only learned, no), only the ads' must-have tools and concepts, "only learned" becomes basic knowledge (T2), "no" is never asked again; own code, no code copied | `jobfilter/detail.py` | MIT |
| https://github.com/mcmespinaa/job-application-toolkit | `6de21fa6273af75c62916dda8194a6f061069c8f` | experience bank layout (`plugins/job-application/templates/00_master/experience-bank.md`): drop-in pieces kept with their source, no invented metrics, facts kept consistent, and a visible marker for what only the person can supply (`[FILL IN]`). Ours: per experience a STAR story, CV bullets and two form answers in German, every sentence with the ledger ids it retells, `[FEHLT: ...]` as the marker; own code, no code copied | `jobfilter/storybank.py`, `erfahrungen.example.yaml`, `templates/experience_bank.schema.json` | MIT |
| https://github.com/shbernal/atsfill | `a8ae113dde776424f3da3e2c8519a8b4d54df152` | public structure of the Personio, JOIN and SAP SuccessFactors flows (wizard steps, account pages, element ids), read in `docs/adapters/personio.md`, `join.md` and `successfactors.md`; our own synthetic pages and adapters, no code copied | `tests/fixtures/forms/portal_join.html`, `portal_successfactors.html`, `extension/portals.js` | MIT |
| https://github.com/skkhub/AI-form-filler-crx | `7f3c873b08d2a30b3f4f5efa0bd0c181b03aa8be` | the model returns structured field mappings, never code, and the mapping is kept per form and replayed without a model call (read in the extension's sources, about 1,700 lines). Ours: one plain-text request of key names per new form through Claude Code, every pair checked, a store per portal and form signature; own code, no code copied | `jobfilter/formagent.py`, `extension/agent.js` | MIT (an Apache-2.0 license file is in the repository too) |
| https://github.com/deepak0x/ai-form-filler | `59b45781432f296ace565c003dc02f18df4c4a3e` | one Claude Code request per form with the list of its fields. Its auto-submit option is the reason no code is taken; own code, no code copied | `jobfilter/formagent.py` | MIT |
| https://github.com/career-ops-hq/career-ops | `c48d426bcaf344edb41f3c87c4e32faee31deb71` | a knock-out question scan before any answer (work permit, salary, degree, years) and the portal quirk that ticking Lever's checkboxes can trigger a CAPTCHA, so they stay with the person. Ours: German and English rules on the label, the person's stored answer only on "Use this"; own code, no code copied | `extension/agent.js`, `jobfilter/formagent.py`, `extension/filler.js` | MIT |

## Read or compared, nothing used

Checked in the package search (`docs/PACKAGES.md`, 2026-11-25 to 2026-11-29); no code, markup or idea of these is in
the project. GPL, AGPL and unlicensed repositories were read for ideas only, as the rules say.

| Repository | License | Why nothing was used |
|---|---|---|
| https://github.com/NgoBenny/job-application-copilot-public | MIT | its test pages are fetched at run time (below); no code adapted (Form Filling chat) |
| https://github.com/ritsth/job-autofill-extension | MIT | no code adapted (Form Filling chat) |
| https://github.com/tonybolivar/autograph | GPL-3.0 | not used |
| https://github.com/narendranathe/tailor-resume | Apache-2.0 | compared only: its German "gaps" are stop words, which our tests check we avoid |
| https://github.com/ledq/resumery | MIT | not used |
| https://github.com/yanliudesign/behavior-question-skill | no license file | not used (license unclear) |
| https://github.com/skyvern-ai/skyvern, https://github.com/sh78ba/Interviewa | AGPL-3.0 | rejected: license, CAPTCHA solving, interview simulation |
| browser-use, Stagehand, Pydantic AI | various | rejected for the form agent (a browser agent is not needed; `docs/PACKAGES.md`) |

## Python packages

Installed by the start files from `pyproject.toml`; none of them is copied into this repository.

| Package | Part of | License |
|---|---|---|
| requests | default install | Apache-2.0 |
| beautifulsoup4 | default install | MIT |
| lxml | default install | BSD-3-Clause |
| openpyxl | default install | MIT |
| PyYAML | default install | MIT |
| countrystatecity-countries | default install (German city names for distances, read at run time; no data from it is stored in this repository) | ODbL-1.0 (a database license: share-alike applies only to a distributed copy or derivative of the database) |
| geopy | default install | MIT |
| pypdf | default install | BSD-3-Clause |
| Pillow | default install | MIT-CMU |
| python-docx | default install (see below) | MIT |
| pytest | `dev` extra (tests) | MIT |
| scikit-learn | `tools` extra (guide stage 4 topic check) | BSD-3-Clause |
| playwright | installed only for the browser tests and the benchmarks (CI, `tools/bench`) | Apache-2.0 |

## Python packages added to the default install by this project

Installed by the start files from `pyproject.toml` (`dependencies`); not copied into this repository.

| Package | Since | Used for | License | Its dependencies |
|---|---|---|---|---|
| python-docx >= 1.1 (https://github.com/python-openxml/python-docx) | 2026-11-29, CV Tailoring step 5 (before: the optional `tools` extra) | writing each job's CV as DOCX from the CV data (`jobfilter/cvbuild.py`, `cv_from_data`) | MIT | lxml (BSD-3-Clause, already in the default install), typing_extensions (PSF-2.0, already installed with beautifulsoup4) |
| simplemma >= 1.1 (https://github.com/adbar/simplemma) | 2026-12-05, ATS Match step 2 | base forms of German and English words in the keyword extractor and matcher (`jobfilter/keywords.py`); about 19 MB installed | MIT | none |
| RapidFuzz >= 3.0 (https://github.com/rapidfuzz/RapidFuzz) | 2026-12-05, ATS Match step 2 | spelling variants when keywords are matched to the person's facts (`jobfilter/atsmatch.py`); about 12 MB installed | MIT | none |

## Data

| Data | Version | Used for | License and attribution |
|---|---|---|---|
| ESCO, the European Skills, Competences, Qualifications and Occupations classification (https://esco.ec.europa.eu) | ESCO v1.2.1 (classification, CSV, German and English), bundled as `jobfilter/data/esco_skills.tsv.gz` (13,523 concepts, 1.24 MB) since the chat "ATS Match 2" (2026-12-08) | the skill and knowledge labels in German and English, joined by concept id, used for matching only: they give a keyword its concept id and connect a German and an English term of one skill; they never make a keyword of their own (`jobfilter/esco.py`, `jobfilter/keywords.py`). Only id, kind, preferred and alternative labels are kept (`tools/build_esco.py`); the downloads are not stored in the repository | CC BY 4.0. Attribution: "ESCO classification, European Commission"; this project selected columns and joined the German and English files. The European Commission does not endorse this project |
| Own glossary of tools, abbreviations and skills (`jobfilter/data/glossary.yaml`) | 2026-12-05 | the keyword extractor | own content, Apache-2.0 (no third-party list copied) |
| Fictional job ads with gold lists (`tools/bench/ats`) | 2026-12-05 | the keyword benchmark | own content, Apache-2.0; BERUFENET, KldB, GOJA and the Swiss job-ad data are not used or bundled (licences) |
| Advance widths of the Carlito font (https://github.com/googlefonts/carlito), regular and bold, for 216 characters (`jobfilter/textwidth.py`) | Carlito as shipped by Debian (`fonts-crosextra-carlito` 20230309-2), measured 2026-12-11 | the CV renderer's line layout: where a station too long for the line beside its dates breaks (Carlito has the widths of Calibri). Numbers only: no font file, no glyph, no font program is part of the package | the font: SIL Open Font License 1.1, Copyright 2010-2013 by tyPoland Lukasz Dziedzic with Reserved Font Name "Carlito"; the widths are measurements of it (HQ to confirm that measured widths count as data, not as font software) |

## Used at run time, not stored

`tools/bench/form_fixtures.py` fetches these test pages at a pinned commit into a temporary folder and opens
them in a headless browser with all network requests blocked. They are never copied into this repository.

| Repository | Commit | Files | License |
|---|---|---|---|
| https://github.com/duanyiyao/application-assistant | `e795a42bfe058c65f1530bbf68c9a1f09dea7f1d` | `tests/fixtures/**/*.html` (46 pages) | MIT |
| https://github.com/NgoBenny/job-application-copilot-public | `e10570a6102dfc928956abab984fc8eefc953808` | `**/*.html` outside `node_modules` and `dist` (21 pages) | MIT |
| https://github.com/strelov1/freehire | `2a781b3997e28f0155bfb421d27318a0ae62ae46` | `extension/lib/fixtures/personio-de.html` and `softgarden-de.html` (2 pages, the separate set "german"; only these two files are fetched) | MIT |
