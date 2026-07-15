---
name: tracker
description: Track new and changed lithium-battery Research Articles across repeated public searches or imported Finder-compatible results. Use for incremental literature monitoring, deduplication against a prior paper list, deterministic tracking state, source-failure-aware updates, and weekly or monthly delta reports. Do not use for CNKI, credentialed retrieval, full-paper analysis, or manuscript writing.
---

# Tracker

Maintain an append-preserving literature ledger and report only what is new or materially changed.

## Reuse Finder

Use Finder for public discovery, imports, journal-scope screening, warning-list exclusion, and within-run deduplication. Tracker passes Finder's confirmed search-plan file to `../finder/scripts/finder.py` unchanged and does not reimplement its queries or policies.

Read [state-and-output-contract.md](references/state-and-output-contract.md) before changing an existing tracker state.

## Run An Update

Resolve paths from this skill directory. Set `--as-of` explicitly for reproducible scheduled runs.

```bash
python3 scripts/tracker.py run \
  --protocol <finder-output>/search-protocol.json \
  --state-dir <persistent-state-dir> \
  --output-dir <this-run-output-dir> \
  --as-of 2026-07-13
```

Use legacy `--query` or repeated `--input` values only for v0.2-compatible tracking runs. `--protocol` mode rejects scientific CLI overrides. To track an already completed Finder run without searching again, use `--current-ledger <finder-output>/02-paper-ledger.csv` by itself.

The persistent state records the internal `protocol_id` and confirmed-search hash, but contains no credentials or raw research-question text. Never add CNKI, browser sessions, cookies, API keys, or institutional login state. Use Downloader when full-text access is required.

## Interpret Results

- `01-new-papers.csv` contains records not matched in the prior state.
- `02-updated-papers.csv` contains previously included papers whose stable metadata fingerprint changed, including changes that now require human review.
- Weekly and monthly reports include changes accumulated in the corresponding state window, not only the latest run.
- DOI is the primary identity. Without a DOI, use normalized title plus first author.
- A failed source does not remove prior records. Tracker reads Finder's v2 source-status artifact; inspect `05-source-status.json` before treating a quiet report as evidence that no papers appeared.
- Ranking labels remain configured 2025 CAS major-zone candidates, not official institutional verification.

Validate both state and run outputs before handing them off:

```bash
python3 scripts/tracker.py validate \
  --state-dir <persistent-state-dir> \
  --output-dir <this-run-output-dir>
```
