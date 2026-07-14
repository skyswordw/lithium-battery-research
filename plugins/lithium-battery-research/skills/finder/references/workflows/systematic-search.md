# Systematic Search

**Purpose:** Execute a reproducible, confirmed retrieval protocol.

1. Capture chemistry or materials, system level, operating condition, intervention, outcome, evidence type, study design, inclusion and exclusion rules, years, journal-pool mode, source roles, seeds, ranking, pagination, and stopping rule.
2. Mark unknown material boundaries as `unresolved_questions`; do not replace uncertainty with silent defaults.
3. Run `finder.py plan` and present the normalized boundary, three to five material questions when needed, compiled queries, source/request limits, and expected duration.
4. Apply answers with `finder.py revise`. Run `finder.py confirm --choice resolved` only after every critical question is answered and the researcher confirms the boundary and cost. The command must refuse defaults and unresolved questions.
5. Run `finder.py run`. Do not contact search endpoints when the confirmation gate fails.
6. Resume only with the unchanged protocol. Treat changed profile or input hashes as a new run.
7. Validate with `--completion`; report source failures, recall misses, review items, and stopping reason.

A required-source failure makes the run incomplete. A systematic run without a complete protocol must not claim systematic completion.
