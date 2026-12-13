# Offline tools

- `build_cv_docx.py input.yaml output.docx`: build an ATS-safe German CV and text twin.
- `build_letter_template.py profile.yaml output.docx`: build the app-compatible letter template.
- `build_family_letters.py baukasten.yaml out/`: build human family letters.
- `validate_bank.py bank.yaml --keywords keywords.json [--ledger nachweise.yaml --cv-data lebenslauf_daten.yaml]`:
  validate two proof paragraphs per family, with the ledger also against the facts.
- `check_cv_data.py lebenslauf_daten.yaml [--profile file] [--answers file]`: check the CV data for forms.
- `check_nachweise.py nachweise.yaml --cv-data lebenslauf_daten.yaml [--answers file] [--tier2 names]`: check the
  evidence ledger (station ids, T2 tools, sources, provenance of every number).
- `build_nachweise.py ledger.json --cv-data lebenslauf_daten.yaml --out nachweise.yaml [--answers file]`: convert the
  confirmed stage 2 ledger into the app's evidence ledger.
- `cv_selection.py Bxx.yaml --cv-data lebenslauf_daten.yaml --profile file --out lebenslauf_auswahl/Bxx.yaml`: write a
  family's CV selection from its family CV and check that the CV built from data is the same (cv_from_data).
  It keeps the photo of the family DOCX in `Job App Docs/` (`*_NN.docx`, or `--docx FILE`); it refuses a family
  CV the app would refuse for every job and says what is wrong, where, and the one thing to do.
- `search_urls.py --intake intake.yaml --families families.md --out urls.txt`: write the Arbeitsagentur searches
  (one per CV version and main title, with the person's region, radius and kinds of positions) that Prepare reads.
- `family_proposal.py role_families.json --out proposal.json [--vacancies DIR]`: propose the CV versions, one line
  of reason and the number of ads each, merging families that would lead with the same proofs; one question to
  confirm.
- `confirm_list.py level ledger.json --item NAME --answer applied|basic|no`: the level of a tool no document gives
  (stage 2, one question each).
- `ats_check.py vacancies/ cv.txt ledger.json out.md`: report supported term coverage.
- `topic_check.py vacancies/ out.md`: lexical NMF cross-check; code 2 without scikit-learn.
- `family_overlap.py vacancies/ out-prefix`: family overlap Markdown and CSV.
- `agreement.py labels.csv column_a column_b`: accuracy, kappa, and confusion matrix.
- `corpus_stats.py vacancies/`: corpus counts and duplicates.
- `check_privacy.py folder --profile file --answers file --config file`: runtime private-data scan.
- `build_esco.py --de ESCO-de.zip --en ESCO-en.zip [--version v1.2.1]`: build the app's small ESCO table
  (`jobfilter/data/esco_skills.tsv.gz`: ids, kinds, German and English labels) from the official ESCO CSV downloads
  (CC BY 4.0; attribution in THIRD_PARTY_NOTICES.md). No network.

## Benchmarks (`tools/bench/`, results in `docs/EVAL.md`)

- `form_fixtures.py [--out FILE.json] [--standard]`: run the extension's form filler on third-party test pages
  (fetched at pinned commits, never stored), plus the separate set "german"; needs Playwright and Chromium.
- `report.py RESULT [--base FILE.json]`: the numbers for the CI summary; exit code 1 below the floor (69.0 % of all
  fields, 65.0 % of the 525 controls).
- `../realcheck/`: the read-only check of real application forms (structural copy, hash check, replay); see its
  README. The copies stay outside the repository.
- `cv_coverage.py [--persona DIR] [--out FILE.json]`: CV keyword coverage per family on the fictional persona.
- `ats_extraction.py [--extractor baseline|ats] [--tuning] [--write]`: ATS Match keyword extraction on the 40 fictional
  ads of `ats/` (gold lists, ten held out): precision, recall, keywords per ad, cues, languages, degree, years.
- `ats_writing.py [--set all|tuning|holdout] [--claude] [--write]`: ATS Match end to end on the fictional persona with a
  German and an English CV: backed must-haves in the CV, the letter's top three, shares in CV and letter, refused
  lines, unsupported claims, changed numbers, stuffing. A stand-in answers unless `--claude` (real requests).
- `fact_check.py [--set FILE.yaml] [--out FILE.json] [--verbose]`: the evidence checker on 64 German sentences about
  the fictional persona, before (old checks) and after; exit code 1 below the targets.
- `offline_board.py --board BOARD.json -- <jobfilter arguments>`: run a jobfilter command (Prepare's `run`) with
  fictional ads answering the public Arbeitsagentur search and detail pages; no network request. An ad may carry its
  publication day ("posted") and "remote": true; a home-office search (arbeitszeit=ho) lists remote ads.
- `first_prepare.py --root ROOT --data DIR/<persona> --persona ID`: jobs at the first Prepare for one version of
  the code on a finished persona setup (`persona_run.py --keep DIR`).
- `setup_anyone.py --root ROOT --data DIR/inside-sales --persona tools/personas/inside-sales/persona.yaml`: tool
  levels, CV build messages, CV fields kept, pdftotext order and profile sources for one version of the code.
- `cv_output.py`: the CV fields kept and the pdftotext reading order of a built CV (used by the two above and
  the persona run).
- `usage_summary.py [--usage out/usage.jsonl] [--timings out/timings.jsonl] [--since YYYY-MM-DD]`: tokens and
  time per letter and per step from the app's own logs; costs no tokens.
