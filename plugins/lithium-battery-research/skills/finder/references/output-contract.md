# Research Output Contract

## Fixed Outputs

Every completed v0.4.6 run contains nine result files, Search Protocol and run-state control files, a non-executable Research Brief 1.0 for new tasks, and the paper directory:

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
research-brief.json
run-state.json
papers/
```

Systematic runs may also contain `checkpoints/` and `09-candidate-review.html`. Applying review decisions adds `10-review-decisions.csv`, containing only the internal search ID, record ID, decision, and reason. Separately approved downstream work adds `workflow-consent.json`, containing only stage names and internal identities bound to the confirmed search scope and paper-list contents.

## Researcher-Facing Names

Use research language in plans, summaries, HTML, and next-step prompts:

| Internal compatibility term or value | Researcher-facing Chinese | Researcher-facing English |
|---|---|---|
| `02-paper-ledger.csv` / paper ledger | 论文清单 | paper list |
| screening ledger | 文献筛选记录 | screening record |
| `decision=include` | 纳入论文 | included papers |
| `decision=human-review` / human-review queue | 待确认论文 | papers to confirm |
| `download-mapping.csv` | 全文文件对应表 | full-text file map |
| acquisition/download ledger | 全文获取记录 | full-text acquisition record |

Do not use administrative ledger language as the default name of a research deliverable. Internal filenames, schema keys, and code identifiers remain unchanged for compatibility.

## Paper List Compatibility

`02-paper-ledger.csv` is governed by `../../shared/paper-ledger.schema.json`. Keep its `x-csv-field-order` unchanged. Every v2 row uses `schema_version=2.0` and a canonical decision:

```text
include / exclude / human-review
```

The paper list preserves bibliographic identity, abstract and topical metadata, journal profile and candidate labels, warning status, relevance evidence, publication-quality alerts, screening decision, source role and provenance, ranking signals, OA state, and full-text state.

Reader and Tracker accept v2. They may read an unversioned v0.1 file at an input boundary, but all newly written paper lists use v2.

## Implementation Compatibility

- `research-brief.json`: non-executable scientific dimensions, declared questions, assumptions, risks, and selected terminology pack identities. It contains no sources, queries, journal policy, dates, pagination, cost, or confirmation.
- `search-protocol.json`: canonical research purpose, scientific boundary, scope review, exact date interpretation, cost plan, journal scope, compiled queries, source strategy and roles, seeds, input hashes, policy hashes, terminology identities, and Finder-only confirmation.
- `run-state.json`: protocol-bound lifecycle, completion state, limitations, review reasons, errors, and deterministic transition history.
- `06-search-manifest.json`: protocol hash, queries, concept groups, dates, pagination, limit, ranking, seed list, input hashes, request fingerprints, journal-profile hashes, code version, per-round additions, decision counts, completion, and stopping reason.
- `07-source-status.json`: source role/status, availability, hits, unique additions, structured failures, and fallback use. A failed source is not a zero-result source.
- `08-recall-report.md`: whether supplied seed papers were retrieved, excluded, or missed and which boundary should be checked.

## Access And Review

- `03-download-queue.csv`: candidate full-text tasks for a separately approved Downloader run.
- `04-human-check.md`: 待确认论文, including document-type uncertainty, DOI/title/journal conflicts, and quality alerts.
- `05-tryout-feedback.md`: five independently authorized next actions plus missed-paper and false-positive feedback.
- `09-candidate-review.html`: optional offline review page that exports anonymous decision edits.
- `10-review-decisions.csv`: optional applied-decision audit without reviewer identity.

Never put credentials, cookies, institutional sessions, or credential-bearing URLs in any output.
Never put researcher identity or raw confirmation text in workflow consent.

## Completion Summary

Tell the researcher:

1. how many papers were found, included, and left for confirmation;
2. the leading exclusion reasons;
3. which sources failed, were disabled, or were not provided;
4. whether the result supports quick orientation, enhanced discovery, or a limited systematic search;
5. which journal preset and profile version were applied;
6. why retrieval stopped.

Then offer these choices without executing any of them:

1. Expand sources or add seed papers to continue gap checking.
2. Narrow to core Top journals or experimental studies.
3. Acquire full text.
4. Begin structured reading.
5. Add citations to an existing manuscript.

Each downstream action requires separate approval. Finder confirmation never authorizes Downloader, Reader, or Citation.
