---
name: tracker
description: Track new and changed lithium-battery Research Articles across repeated public OpenAlex/Crossref searches or imported Finder-compatible results. Use for incremental literature monitoring, deduplication against a prior paper ledger, deterministic tracking state, source-failure-aware updates, and weekly or monthly delta reports. Do not use for CNKI, credentialed retrieval, full-paper analysis, or manuscript writing.
---

# Tracker

Maintain an append-preserving literature ledger and report only what is new or materially changed.

## Reuse Finder

Use Finder for public discovery, imports, journal-pool screening, warning-list exclusion, and within-run deduplication. Tracker invokes `../finder/scripts/finder.py` with the shared profiles and `--skip-download`; it does not reimplement those policies.

Read [state-and-output-contract.md](references/state-and-output-contract.md) before changing an existing tracker state.

## Run An Update

Resolve paths from this skill directory. Set `--as-of` explicitly for reproducible scheduled runs.

```bash
python3 scripts/tracker.py run \
  --query "low-temperature lithium-ion battery heating" \
  --state-dir <persistent-state-dir> \
  --output-dir <this-run-output-dir> \
  --journal-profile ../../shared/journal-pool.csv \
  --warning-profile ../../shared/warning-journals.csv \
  --from-year 2021 \
  --to-year 2026 \
  --as-of 2026-07-13
```

Add repeated `--input <path>` values for CSV, TSV, RIS, BibTeX, or WoS/Scopus exports. To track an already completed Finder run without searching again, use `--current-ledger <finder-output>/02-paper-ledger.csv` by itself.

The persistent state contains no credentials or raw query text. Never add CNKI, browser sessions, cookies, API keys, or institutional login state. Use Downloader when full-text access is required.

## Interpret Results

- `01-new-papers.csv` contains records not matched in the prior state.
- `02-updated-papers.csv` contains prior included records whose stable metadata fingerprint changed, including changes that now require human review.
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
