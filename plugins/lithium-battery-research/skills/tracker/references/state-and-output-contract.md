# State And Output Contract

## Persistent State

`tracker-state.json` remains schema v1 and stores Finder identity, optional Radar profile identity, record identity metadata, and deterministic run summaries. `paper-ledger.csv` uses Finder's ledger schema and is the cumulative source of paper metadata.

- Preserve records that disappear from one search response.
- Match by normalized DOI, then normalized title plus first author.
- Set `first_seen` only once; update `last_seen` only when the record appears in the current snapshot.
- Exclude retrieval timestamps, local full-text paths, and transient source errors from metadata fingerprints.
- Store protocol/query/input hashes, never credentials, raw query text, or the research question.

## Run Output

Every run writes:

```text
00-run-summary.md
01-new-papers.csv
02-updated-papers.csv
03-weekly-report.md
04-monthly-report.md
05-source-status.json
index.md
```

Both delta CSV files use Finder's columns unchanged. New-paper output contains current `include` records. Updated-paper output also retains a previously included record when a metadata conflict changes it to `human-review`, because that transition requires attention. Cumulative state retains excluded and human-review records for audit. Weekly means the seven-day window ending on `as_of`; monthly means the calendar month containing `as_of`.

`index.md` is the researcher-facing Chinese digest. It must not expose protocol IDs, hashes, internal record IDs, local paths, fixture/internal filenames, JSON field paths, machine-only status keys, or cumulative-storage terminology. It names every new or changed paper by title, expresses status changes in research language, uses priority bands rather than decimal scores, labels reading depth, and refuses to infer scientific results from metadata-only rows.

If the run contains citation-count changes or excluded high-attention records, `index.md` must say that citation count and venue prominence are not evidence strength; it must attribute exclusion to document type or research scope. A metadata-only digest must also state that methods, performance, and scientific conclusions remain unverified.

## Failure Semantics

`ok` means all requested acquisition paths completed. `partial` means usable records exist but at least one source or import failed. `failed` means the current acquisition produced no usable records and reported an error. In all cases, keep the prior cumulative ledger intact and expose the failure in `05-source-status.json` and both reports.

Every partial or failed researcher-facing report must state that a source failure is not equivalent to zero results and that existing records were preserved.
