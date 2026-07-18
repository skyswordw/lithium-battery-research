---
name: reader
description: Read and compare lithium-battery Research Articles from Finder ledgers and supplied sources with traceable evidence, canonical source maps, structured battery context, and optional paragraph-level bilingual views. Use for full-paper interpretation, methods or model extraction, quantitative outcomes, evidence maturity, applicability boundaries, or cross-paper comparison. Do not use for discovery, downloading, or citation formatting alone.
---

# Reader Router

Reader has one Skill and one backend: [scripts/reader.py](scripts/reader.py). This file only routes the requested reading task and source format. Do not implement PDF extraction or OCR here.

## Route The Request

1. Read [manifest.yaml](manifest.yaml).
2. Load every `always_load` entry.
3. Select one `reading_task`: `structured` (default), `bilingual`, `combined`, or `comparison`.
4. Select the applicable `source_format`: `pdf-text` (default), `scanned-pdf`, `html`, `doi-arxiv`, or `pasted-text`. A DOI/arXiv source may route again after resolution.
5. Load only the fragments selected by those axes. Load on-demand references when their condition applies.

The pinned Nature Reader material supplies source routing, source-map-first reading, OCR draft semantics, figure placement, grounding, output, and terminology guidance. The local task fragment and evidence contract take precedence where lithium-battery schema fields or Finder/Downloader boundaries are more specific.

## Prepare, Render, Validate

Finder handoff still requires explicit Reader consent. Downloader mappings and repeated manual `--pdf` inputs remain supported.

```bash
python3 scripts/reader.py prepare \
  --finder-dir <finder-output-dir> \
  --download-mapping <download-output-dir>/download-mapping.csv \
  --task structured \
  --source-format pdf-text \
  --output-dir <reader-output-dir>

python3 scripts/reader.py render --output-dir <reader-output-dir>
python3 scripts/reader.py validate --output-dir <reader-output-dir>
```

New workspaces use Reader schema `1.1`. Existing `1.0` records and syntheses remain readable. Use `--allow-incomplete` only during an active reading pass.

## Non-Negotiable Gates

- Treat absent or inaccessible text as missing evidence.
- Keep one canonical `source_map` per record with stable `S`, `C`, `F`, and `T` IDs.
- Keep record IDs, source-map block IDs, JSON field paths, local paths, and internal filenames out of the default researcher view. Present evidence locations as paper title plus human-readable section, page, figure, or table; expose machine locators only when the user asks for an audit or exact trace.
- Link reported and derived domain values to source IDs; derived values include a formula.
- Do not rank papers whose conditions are not fully comparable.
- In every comparison view, include a short material-availability section that names abstract-only, image-only/OCR-limited, missing, or unavailable inputs and states what each limitation prevents Reader from concluding. For a multi-record source bundle, inventory every supplied record, including records without the requested measurement; do not silently narrow the availability check to the records with target values.
- For bilingual or combined tasks, keep paragraph-level `Original` / `Chinese` pairs and bilingual captions, with figures near first substantive mention.
- Report manual OCR, crop, figure-placement, and incomplete-translation checks instead of inventing backend results.
