# Output Contract

## Paper Ledger

`02-paper-ledger.csv` uses these public fields:

```text
title,doi,issn,journal,year,journal_tier,cas_zone_candidate,warning_status,document_type,topic_tags,decision,decision_reason,source,oa_status,fulltext_status,fulltext_path
```

Use `included`, `excluded`, or `maybe` for `decision`. Preserve multiple metadata sources in `source`. Leave unknown values empty rather than guessing.

## Download Queue

`03-download-queue.csv` contains records that need OA retry or user-authorized institutional retrieval. Keep the DOI, title, journal, access route, URL when available, reason, and status.

## Human Check

`04-human-check.md` lists unresolved ranking matches, document types, DOI/title conflicts, suspicious download content, incomplete metadata, and source failures. Do not hide these issues in prose.

## Run Notes

- `00-intake.md`: query, inputs, date range, pool mode, assumptions.
- `01-search-plan.md`: English query blocks, sources, filters, retrieval date, failures.
- `05-tryout-feedback.md`: user corrections for scope, misses, false positives, and useful output fields.
