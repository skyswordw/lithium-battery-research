---
name: finder
description: Find, import, screen, deduplicate, rank, and lawfully acquire lithium-battery Research Articles with a versioned paper ledger. Use for quick or systematic OpenAlex/Crossref searches, optional Semantic Scholar fallback, CSV/RIS/BibTeX or WoS/Scopus exports, seed-paper recall checks, topic relevance screening, configured journal-pool and warning-list filtering, source-failure-aware retrieval, and OA download queues. Do not use for full-paper interpretation or manuscript writing.
---

# Finder

Build a reproducible paper ledger. Keep detailed full-paper analysis outside this Skill.

## Confirm The Search

Read [scope-and-routing.md](references/scope-and-routing.md). Before a systematic search, confirm:

- the research question and topic boundaries;
- included and excluded study types;
- year range and strict-only versus both journal tiers;
- known seed papers and desired ordering;
- quick orientation or systematic retrieval.

Use `quick` for an initial map. Use `systematic` only after the user confirms the boundary. Treat the bundled 2025 major-zone labels as configured candidates, not official institutional verification.

## Choose The Input Path

- Search public metadata with repeated `--query` values.
- Import CSV, TSV, RIS, BibTeX, or WoS/Scopus tabular exports with repeated `--input` values.
- When imports and queries are supplied together, the query screens topic relevance. Add `--search-with-import` only when public discovery should also run.
- Add one to three `--seed-doi` values or a `--seed-file` to test recall.
- Do not use CNKI, scrape Google Scholar, store login state, or bypass access controls.

## Run Finder

Resolve paths from this Skill directory.

```bash
python3 scripts/finder.py run \
  --mode quick \
  --query "low-temperature lithium-ion battery heating" \
  --output-dir <output-dir> \
  --journal-profile ../../shared/journal-pool.csv \
  --warning-profile ../../shared/warning-journals.csv \
  --from-year 2021 \
  --to-year 2026
```

For a confirmed systematic search:

```bash
python3 scripts/finder.py run \
  --mode systematic \
  --confirm-scope \
  --query "low-temperature lithium-ion battery heating" \
  --query "cold-start battery pack preheating" \
  --seed-doi <known-doi> \
  --expand-citations \
  --citation-rounds 2 \
  --ranking composite \
  --output-dir <output-dir> \
  --journal-profile ../../shared/journal-pool.csv \
  --warning-profile ../../shared/warning-journals.csv
```

Use `--mailto <contact-email>` for OpenAlex/Crossref polite-pool requests. Use `--semantic-scholar` only when T2 expansion is useful. Completed pages are checkpointed under the output directory and reused after interruption.

Use `--review-html` to generate the review page for a quick run. Systematic runs and runs with more than 30 records generate it by default. The page filters by year, journal, topic, relevance, and decision and exports selected CSV, RIS, or BibTeX records locally in the browser.

## Apply The Gates

Apply this order:

1. preflight public sources and retain partial-source failures;
2. normalize and merge metadata;
3. deduplicate by DOI, then fuzzy title and first-author similarity;
4. exclude historical warning-list matches and out-of-pool records;
5. apply year, Research Article, retraction/correction, and topic-relevance rules;
6. check seed recall and explain misses;
7. rank by relevance, latest, citations, composite, or seed similarity;
8. download only lawful OA PDFs and queue all other access paths.

Citation count affects ordering only. It is never evidence that a paper supports a scientific claim.

## Produce The Contract

Read [output-contract.md](references/output-contract.md). The public ledger uses `schema_version=2.0` and only these decisions:

```text
include / exclude / human-review
```

Validate every run:

```bash
python3 scripts/finder.py validate --output-dir <output-dir>
```

## Quality Gates

- Use title, abstract, author keywords, and concepts as topic evidence.
- Exclude low-relevance records; route unclear evidence to human review.
- Exclude retracted work. Retain corrections and expressions of concern only with an alert.
- Never equate Crossref `journal-article` with a confirmed Research Article.
- Preserve DOI, title, or journal conflicts for human review.
- Distinguish source failure from zero results.
- Validate PDF signature, size, and DOI/title identity before marking a full text acquired.
- Route institution-only and anti-automation pages to the `downloader` Skill or a human task.
