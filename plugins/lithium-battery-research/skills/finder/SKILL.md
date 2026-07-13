---
name: finder
description: Find, import, screen, deduplicate, and lawfully acquire lithium-battery Research Articles. Use for focused literature searches, OpenAlex discovery, Crossref metadata checks, CSV/RIS/BibTeX or WoS/Scopus exports, configured journal-pool filtering, historical CAS warning-list exclusion, Research Article screening, open-access PDF retrieval, and institutional download queues. Do not use for full-paper interpretation or manuscript writing.
---

# Finder

Build a traceable paper ledger and lawful full-text acquisition queue. Keep detailed full-paper analysis outside this skill.

## Load The Policies

Read [scope-and-routing.md](references/scope-and-routing.md) before searching. Use the plugin's neutral shared profiles:

- `../../shared/journal-pool.csv`
- `../../shared/warning-journals.csv`

Treat the bundled ranking labels as configured 2025 major-zone candidates, not official institutional verification.

## Choose The Input Path

- For a research question, search OpenAlex and use Crossref to check DOI metadata.
- For supplied records, import CSV, TSV, RIS, BibTeX, or WoS/Scopus tabular exports.
- For a combined request, merge discovery results and imports before deduplication.
- Do not use CNKI, scrape Google Scholar, store login state, or bypass access controls.

## Run Finder

Use the deterministic CLI. Resolve paths from this skill directory.

```bash
python3 scripts/finder.py run \
  --query "low-temperature lithium-ion battery heating" \
  --output-dir <output-dir> \
  --journal-profile ../../shared/journal-pool.csv \
  --warning-profile ../../shared/warning-journals.csv \
  --from-year 2021 \
  --to-year 2026
```

Add repeated `--input <path>` values for supplied exports. Add `--strict-only` only when the user excludes the supplement pool. Use `--skip-download` when the user wants metadata screening without OA acquisition.

The CLI must apply this order:

1. normalize identifiers and metadata;
2. merge and deduplicate by DOI, then normalized title plus first author;
3. exclude historical warning-list journals;
4. apply journal pool, date, and document-type rules;
5. record unclear cases as `maybe` for human review;
6. download only legitimate OA PDFs and queue institutional items.

## Produce The Contract

Read [output-contract.md](references/output-contract.md). A complete run produces:

```text
00-intake.md
01-search-plan.md
02-paper-ledger.csv
03-download-queue.csv
04-human-check.md
05-tryout-feedback.md
papers/
```

Validate before returning:

```bash
python3 scripts/finder.py validate --output-dir <output-dir>
```

Copy [tryout-feedback-template.md](assets/tryout-feedback-template.md) when the CLI has not already populated the feedback file.

## Quality Gates

- Every record has a source and a screening decision with a reason when not included.
- Review, Perspective, Editorial, Conference Paper, retracted work, and unclear types are never silently included.
- Warning-list matches are excluded before ranking or topic relevance.
- API failures remain visible without discarding valid records from other sources.
- Downloaded files have a PDF signature, plausible size, and source metadata linkage.
- Paywalled or institution-only records remain in the download queue.
- No paper is analyzed beyond metadata or title/abstract evidence.
