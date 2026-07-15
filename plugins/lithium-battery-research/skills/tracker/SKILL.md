---
name: tracker
description: Run Lithium Battery Radar / 文献雷达 for deterministic, profile-bound monitoring of new and changed lithium-battery Research Articles, source-failure-aware candidate ranking, and Chinese research digests. Use for recurring public Finder searches or Finder-compatible snapshots. Do not use for automatic full-text reading, downloading, external messaging, or unapproved scheduling.
---

# Lithium Battery Radar / 文献雷达

Maintain append-preserving literature state and turn each Finder delta into a small, evidence-calibrated research digest.

## Load The Workflow

1. Read [manifest.yaml](manifest.yaml).
2. Read every file under `always_load`.
3. Load on-demand references for planning, ranking, scheduling, or provenance questions.

Finder owns discovery, journal-scope screening, warning-list exclusion, and within-run deduplication. Radar passes a confirmed Finder Search Protocol to `../finder/scripts/finder.py` unchanged. It does not reconstruct searches or treat a journal tier as scientific evidence.

## Plan A Radar

Create a deterministic draft from a confirmed Finder protocol:

```bash
python3 scripts/tracker.py plan \
  --protocol <finder-output>/search-protocol.json \
  --output-dir <radar-config-dir>
```

Review `radar-profile.json`, especially topic routes, system levels, cadence, lookback, engineering terms, and delivery. Change `status` from `draft` to `confirmed` only after the user accepts it. The draft defaults to 30 candidates and a five-paper digest.

## Run An Update

```bash
python3 scripts/tracker.py run \
  --protocol <finder-output>/search-protocol.json \
  --profile <radar-config-dir>/radar-profile.json \
  --state-dir <persistent-state-dir> \
  --output-dir <this-run-output-dir> \
  --as-of 2026-07-15
```

Radar binds a confirmed profile and Finder protocol identity to non-empty state. A later identity mismatch stops before discovery, output creation, or state mutation. Use a new state directory for a changed research boundary. Profile-less `run` and `validate` remain available for legacy workflows, including `--query`, repeated `--input`, and `--current-ledger`.

The run preserves the existing `00`-`05` artifacts and adds researcher-facing `index.md`. The index uses Chinese research language, integer priority bands and reasons, reading-depth labels, limitations, and next steps. Metadata-only records never assert a scientific result.

## Boundaries

- Radar ranks metadata already supplied by Finder; it never automatically invokes Reader or Downloader.
- Output is local Markdown and raw run material only. It does not update a curated knowledge base.
- No external messaging platform is in scope.
- Do not automatically create a Codex Automation. Create one only after explicit user authorization. After creation, verify that it is visible in the active environment, run it manually once, and confirm the expected local artifacts and source-failure wording. A create-success response alone is insufficient verification.
- A failed source is not evidence of zero new papers. Keep prior state and surface the partial or failed status.

Validate both state and run outputs:

```bash
python3 scripts/tracker.py validate \
  --state-dir <persistent-state-dir> \
  --output-dir <this-run-output-dir>
```
