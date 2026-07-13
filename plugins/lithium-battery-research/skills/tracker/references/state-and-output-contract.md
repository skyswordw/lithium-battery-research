# State And Output Contract

## Persistent State

`tracker-state.json` stores schema version, protocol ID/hash, profile hashes, record identity metadata, and deterministic run summaries. `paper-ledger.csv` uses Finder's ledger schema and is the cumulative source of paper metadata.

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
```

Both delta CSV files use Finder's ledger columns unchanged. New-paper output contains current `include` records. Updated-paper output also retains a previously included record when a metadata conflict changes it to `human-review`, because that transition requires attention. The cumulative state ledger retains excluded and human-review records for audit. Weekly means the seven-day window ending on `as_of`; monthly means the calendar month containing `as_of`.

## Failure Semantics

`ok` means all requested acquisition paths completed. `partial` means usable records exist but at least one source or import failed. `failed` means the current acquisition produced no usable records and reported an error. In all cases, keep the prior cumulative ledger intact and expose the failure in `05-source-status.json` and both reports.
