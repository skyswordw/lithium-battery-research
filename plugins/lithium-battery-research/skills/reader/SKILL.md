---
name: reader
description: Read and compare lithium-battery Research Articles from Finder ledgers and available PDFs with traceable evidence. Use when Codex needs to extract methods, models, inputs and outputs, objectives, computation, data, evidence, contributions, or limitations from full papers; distinguish metadata, abstract, and full-text support; or build a cross-paper synthesis without inventing claims. Do not use when only discovery, screening, downloading, or citation formatting is needed.
---

# Reader

Analyze supplied Research Articles with a fixed evidence framework. Treat missing or inaccessible text as a gap, never as permission to infer.

Accept Finder `schema_version=2.0` ledgers and unversioned legacy v0.1 ledgers at the input boundary. Reject unknown versioned ledgers rather than guessing their fields. When Downloader was used, join its minimal `download-mapping.csv` by `record_id` and consume only Nature Downloader PDF success statuses.

## Prepare The Workspace

Read [evidence-policy.md](references/evidence-policy.md) before interpreting a paper. Read [output-contract.md](references/output-contract.md) before editing records.

From a Finder output directory, run:

```bash
python3 scripts/reader.py prepare \
  --finder-dir <finder-output-dir> \
  --download-mapping <download-output-dir>/download-mapping.csv \
  --output-dir <reader-output-dir>
```

Finder must first create a `workflow-consent.json` that explicitly approves `reader`. Preparation validates that the consent still matches the confirmed search scope, current paper list, and eligible Finder completion state. Never treat search confirmation as reading consent.

Omit `--download-mapping` when Finder already has local full-text paths. Use repeated `--pdf <path>` values for PDFs supplied by the user, including a strict-publisher file downloaded from an open Chrome handoff tab or attached in chat. Preparation does not copy or alter PDFs. It creates one structured JSON record per paper under `records/`.

## Read Each Paper

Inspect the actual PDF and fill its JSON record. For every scientific claim:

1. write only what the inspected source supports;
2. assign `abstract` or `full_text` evidence scope;
3. provide a section, page, figure, table, or supplement locator;
4. distinguish direct, inferred, and contradictory support;
5. record uncertainty in `unknowns` instead of completing gaps from domain knowledge.

Cover these dimensions in order:

```text
Problem -> Representation -> Input/Output -> Objective -> Computation
-> Data -> Evidence -> Delta -> Limitation
```

Metadata may establish title, DOI, journal, or year. It cannot support a scientific finding. Abstract-only evidence must remain labeled and must not be described as full-text verification.

## Render And Validate

Render paper notes, the evidence ledger, synthesis, and human-check list:

```bash
python3 scripts/reader.py render --output-dir <reader-output-dir>
```

Fill `synthesis.json` only with claim IDs already present in the paper records, then render again. Validate the completed workspace:

```bash
python3 scripts/reader.py validate --output-dir <reader-output-dir>
```

Use `--allow-incomplete` only during an active reading pass. Do not present incomplete output as a finished analysis.

## Quality Gates

- Every completed paper covers all nine dimensions, including explicit unknowns or non-reporting.
- Every scientific claim has a non-metadata evidence scope and a source locator.
- Inferred claims are labeled and never assigned high confidence.
- Cross-paper statements cite existing claim IDs; disagreement remains visible.
- Missing, invalid, or inaccessible PDFs remain blocked in `04-human-check.md`.
- The final response states which papers were full-text verified, abstract-only, partial, or blocked.
