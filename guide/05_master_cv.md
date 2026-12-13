# Stage 5: master CV (version M1.0)

Inputs: ledger, `role_families.json`, `templates/master_cv.structure.md`. Output: `workspace/cv/master.md`, `workspace/cv/master_audit.md`.

1. Write the German master CV (Baukasten): Teil A Stammlebenslauf (every employer, role, date, degree, project, publication, language; gaps under "Studien- und Berufsunterbrechung"), Teil B one profile per family (60–90 words), Teil C bullet pool per family (Handlung, Methode, Ergebnis; each bullet with its evidence ID), Teil D up to 6–8 ordered competence categories per family with tools inline (fewer when the evidence has fewer; a person without tools has none inline), Teil E evidence tiers, Grundkenntnisse (T2) and open issues. The master is a superset and is never trimmed.
2. Audit (subagent or cold): every claim has an evidence ID, dates and employers match the ledger, T2 never appears as applied work, no causal claim without evidence. Output `master_audit.md`; fix every finding.
3. Do not ask the person about Teil A again: every job, school, degree and date comes from the facts they confirmed in stage 2. A difference the audit found (a date or title that does not match the confirmed facts) is fixed to the confirmed fact, without a question: conflicts between sources were settled in stage 2. Record M1.0.
