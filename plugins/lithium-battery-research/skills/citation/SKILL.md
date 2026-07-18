---
name: citation
description: Add defensible citations from the configured lithium-battery journal pool to manuscript text. Use when Codex needs to segment claims, search Crossref metadata, map candidate papers to claims, grade support conservatively, or export EndNote tagged text, RIS, or Zotero RDF. Use the strict pool alone when requested; otherwise search both strict and supplement tiers.
---

> Modified from the pinned `nature-citation` source by Lithium Battery Research
> Maintainers. Changes add lithium-battery scope and Finder integration.

# Citation

Turn manuscript claims into a reviewable citation map and one reference-manager export. Never treat metadata relevance as evidence that a paper supports a claim.

## Load The Core

Read these files before running a citation task:

- [principles.md](static/core/principles.md)
- [workflow.md](static/core/workflow.md)

Read [search-and-support.md](references/search-and-support.md) when translating claims into queries or grading evidence. Read [export-formats.md](references/export-formats.md) when the user specifies EndNote, RIS, or Zotero.

## Use The Shared Scope

Load `../../shared/journal-pool.csv`. The default scope includes active `strict` and `supplement` journals. Use `--strict-only` only when the user explicitly excludes the supplement tier.

Treat `cas_zone_candidate` as a configured candidate label. Do not restate it as an independently verified official ranking.

## Run The Script

Resolve paths from this skill directory:

```bash
python3 scripts/citation.py \
  --text "Low temperature increases lithium-ion battery impedance." \
  --journal-profile ../../shared/journal-pool.csv \
  --outdir <output-dir> \
  --format ris \
  --with-artifacts
```

Use `--text-file` for a manuscript, repeated `--claim` for prepared claim units, or repeated `--doi` when the references are already known. Add `--from-year` and `--to-year` for date limits. See [script-usage.md](references/script-usage.md) for the full interface and long-text batching guidance.

When Citation follows Finder, use `--finder-dir <finder-output-dir>`. Finder must first create a `workflow-consent.json` that explicitly approves `citation`; the script validates the current protocol, paper-ledger hash, and completion state before any Crossref request. Search confirmation alone never authorizes citation work.

## Apply The Evidence Gate

- Preserve stable segment IDs such as `S001`.
- Search scientific concepts, not decorative wording.
- Verify the journal against the shared profile by normalized title or ISSN.
- Deduplicate by DOI, then normalized title and journal.
- Label script-discovered records `metadata-only candidate`.
- Upgrade support only after checking the abstract, publisher page, or full text against the exact claim.
- Record contradictory or narrowing evidence instead of forcing a positive citation.
- Never invent authors, DOI, dates, pages, abstracts, or support.

Return the export path first, followed by the segment-to-reference map and unresolved evidence gaps.
