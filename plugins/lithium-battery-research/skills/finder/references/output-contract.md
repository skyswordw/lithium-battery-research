# Output Contract

## Fixed Outputs

Every completed v0.3 run contains nine researcher-facing result files, two machine-readable control files, and the paper directory:

```text
00-intake.md
01-search-plan.md
02-paper-ledger.csv
03-download-queue.csv
04-human-check.md
05-tryout-feedback.md
06-search-manifest.json
07-source-status.json
08-recall-report.md
search-protocol.json
run-state.json
papers/
```

Systematic runs may also contain `checkpoints/` and `09-candidate-review.html`. Applying review decisions adds `10-review-decisions.csv`, containing only protocol ID, record ID, decision, and reason. Separately approved downstream work adds `workflow-consent.json`, containing only stage names and hashes bound to the current protocol and ledger.

## Paper Ledger

`02-paper-ledger.csv` is governed by `../../shared/paper-ledger.schema.json`. Keep its `x-csv-field-order` unchanged. Every v2 row uses `schema_version=2.0` and a canonical decision:

```text
include / exclude / human-review
```

The ledger preserves bibliographic identity, abstract and topical metadata, journal pool and candidate-zone labels, warning status, relevance evidence, publication-quality alerts, screening decision, source tier and provenance, ranking signals, OA state, and full-text state.

Reader and Tracker accept v2. They may read an unversioned v0.1 ledger at an input boundary, but all newly written ledgers use v2.

## Reproducibility

- `search-protocol.json`: canonical scientific boundary, scope review, exact date interpretation, cost plan, compiled queries, source roles, seeds, input hashes, policy hashes, and Finder-only confirmation.
- `run-state.json`: protocol-bound lifecycle, completion state, limitations, review reasons, errors, and deterministic transition history.
- `06-search-manifest.json`: protocol hash, queries, concept groups, dates, pagination, limit, ranking, seed list, input hashes, request fingerprints, profile hashes, code version, per-round additions, decision counts, completion, and stopping reason.
- `07-source-status.json`: source role/status, availability, hits, unique additions, structured failures, and fallback use. A failed source is not a zero-result source.
- `08-recall-report.md`: whether supplied seed papers were retrieved, excluded, or missed and which boundary should be checked.

## Access And Review

- `03-download-queue.csv`: OA retry or user-authorized institutional/manual retrieval tasks.
- `04-human-check.md`: document-type uncertainty, DOI/title/journal conflicts, quality alerts, and download identity checks.
- `05-tryout-feedback.md`: three next actions plus missed-paper and false-positive feedback.
- `09-candidate-review.html`: optional offline review page that exports anonymous decision edits.
- `10-review-decisions.csv`: optional applied-decision audit without reviewer identity.

Never put credentials, cookies, institutional sessions, or credential-bearing URLs in any output.
Never put researcher identity or raw confirmation text in workflow consent.
