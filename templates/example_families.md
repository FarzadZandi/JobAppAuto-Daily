# Example: a finished family taxonomy (fictional)

This is the kind of `families.md` stage 4 ends with, for the fictional analytics persona of this package
(Max Muster: `lebenslauf_daten.example.yaml`, `templates/example_persona/`). Every name and number is invented. Do not
copy its N: the number of families is a result of the person's evidence and market, never a preset. Evidence ids are
those of `nachweise.example.yaml`.

Version R1.0, frozen after the holdout check (kappa 0.78, accuracy 85 % on 40 holdout ads).

| Code | Family (DE / EN) | Example titles | Main ads | What this CV emphasises |
|---|---|---|---:|---|
| B01 | Datenanalyse und Reporting / Data Analytics and Reporting | Data Analyst, Reporting Analyst, Junior Datenanalyst, BI Analyst | 96 | SQL and Python on sales data, recurring reports, data quality |
| B02 | Projekt- und Geschäftsanalyse / Project and Business Analysis | Business Analyst, Projektanalyst, PMO Analyst | 71 | work with departments, key figures agreed with Controlling, ERP users |
| B03 | Prozessanalyse und Operational Excellence / Process Analysis | Prozessanalyst, Business Process Analyst, Operational Excellence Analyst | 48 | shorter processing times, fewer data errors, warehouse dashboards |

## B01 Datenanalyse und Reporting

- Core tasks: prepare and check data, build recurring reports, answer ad-hoc questions with SQL and Python.
- Recurring requirements: SQL (must), Python or R, Excel, a BI tool (Power BI is basic knowledge only: Grundkenntnisse
  line, never a proof).
- Strongest evidence: N01 (monthly sales data of 12 product groups with SQL and Python), N04 (monthly report export
  automated with Python, about 4 hours a week saved).
- Competence order: Datenanalyse, Reporting, Datenqualität, Programmierung, Statistik, Kommunikation.
- Neighbour: B02. Tie-break: "Reporting" or "Daten" in the title goes to B01.

## B02 Projekt- und Geschäftsanalyse

- Core tasks: collect requirements from departments, coordinate project steps, write status reports.
- Recurring requirements: structured work, stakeholder communication, MS Office, German B2 or better (SAP is basic
  knowledge only, N13).
- Strongest evidence: N03 (key figures for the sales reports agreed with Controlling), N09 (about 150 ERP users
  supported, master data for purchasing).
- Competence order: Anforderungsanalyse, Projektkoordination, Stakeholder, Reporting, Datenanalyse, Tools.
- Neighbours: B01, B03. Tie-break: "Projekt" or "PMO" in the title goes to B02.

## B03 Prozessanalyse und Operational Excellence

- Core tasks: map processes, measure lead times, propose and follow improvements.
- Recurring requirements: process modelling, Lean basics, data analysis, logistics or production context.
- Strongest evidence: N06 (monthly analysis for product management about 20 % faster), N10 (master data errors down
  15 %). N07 (dashboards for 3 warehouse sites) was team work: it supports, it is never told as an own result.
- Competence order: Prozessanalyse, Kennzahlen, Verbesserungsprojekte, Datenanalyse, Logistik, Kommunikation.
- Neighbour: B02. Tie-break: "Prozess" or "Operational Excellence" in the title goes to B03.

## Decisions (from `decision.md`)

- 11 candidate families were proposed; three passed every test of stage 4.
- "Controlling Analyst" was merged into B01: same profile, same top three proofs, same search words (overlap 0.74).
- "Logistikanalyst" was merged into B03: 9 ads only and the same proofs.
- B02 and B03 stay apart although they overlap at 0.58: the profile, the top three proofs, the competence order and
  the letter's proofs differ.
- Negatives dropped: Vertriebsleiter, Softwareentwickler, Pflegefachkraft (same words, other professions).
