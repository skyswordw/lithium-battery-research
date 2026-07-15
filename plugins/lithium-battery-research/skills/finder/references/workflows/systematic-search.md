# Systematic Search

**Purpose:** Execute a reproducible search after the researcher confirms the complete scope.

1. Capture research purpose, chemistry or materials, system level, operating condition, intervention, outcome, evidence type, study design, inclusion and exclusion rules, exact dates, journal scope, source strategy and roles, seeds, ranking, pagination, and stopping rule.
2. Mark unknown material boundaries as `unresolved_questions`; do not replace uncertainty with silent defaults.
3. Run `finder.py plan` and present the normalized boundary, three to five material questions when needed, journal preset, source roles and coverage limit, compiled queries, request limits, and expected duration.
4. Apply answers with `finder.py revise`. Run `finder.py confirm --choice resolved` only after every critical question is answered and the researcher confirms the boundary and cost. The command must refuse defaults and unresolved questions.
5. Run `finder.py run`. Do not contact search endpoints when the confirmation gate fails.
6. Resume only with the unchanged confirmed scope. Treat a changed journal profile or input file as a new run that needs confirmation.
7. Validate with `--completion`; report source failures, unique additions, recall misses, papers to confirm, journal scope, coverage level, and stopping reason.

A required-source failure makes the run incomplete. A systematic run without a complete confirmed scope must not claim systematic completion. Without WoS/Scopus imports, label a valid public-source result `complete-with-limitations` and explain that it does not establish complete database recall.
