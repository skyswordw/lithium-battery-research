# Output Contract

New Reader workspaces use schema `1.1`; Reader continues to render and validate schema `1.0` records and syntheses.

```text
index.md
00-reader-intake.md
01-reading-queue.csv
02-evidence-ledger.csv
03-cross-paper-synthesis.md
04-human-check.md
synthesis.json
records/
papers/
assets/
```

`index.md` is the researcher entry point. It shows paper titles, conclusions, applicability, and status without exposing internal CSV/JSON details, record IDs, claim IDs, source-map block IDs, local paths, or internal filenames. Default evidence locations use paper title plus a human-readable section, page, figure, or table. Machine locators remain in compatibility/audit artifacts and may be shown only for an explicit traceability request.

## Record Schema 1.1

A record preserves the schema `1.0` metadata, PDF status, reading coverage, and nine framework dimensions. It adds:

- `reading_task`: `structured`, `bilingual`, `combined`, or `comparison`;
- `source_format`: `pdf-text`, `scanned-pdf`, `html`, `doi-arxiv`, or `pasted-text`;
- one canonical `source_map` containing `blocks`, `pages`, `figures`, `tables`, and `glossary`;
- `battery_context`, `system_context`, `test_conditions`, `intervention`, `model_validation`, `outcomes`, and `evidence_maturity`.

Each domain field is a list of values:

```json
{
  "value": "-20",
  "unit": "degC",
  "status": "reported",
  "source_ids": ["S014"]
}
```

Allowed statuses are `reported`, `derived`, `not-reported`, and `not-applicable`. Reported and derived values require source IDs. Derived values also require `formula`.

## Canonical Source Map

Use stable IDs across every rendered view:

- `S001`, `S002`, ... for substantive text;
- `C001`, `C002`, ... for captions;
- `F001`, `F002`, ... for figures;
- `T001`, `T002`, ... for tables.

Claims may use schema `1.0` locators for compatibility. New source-mapped work should add `source_ids` and domain observations must use them. The record source map is canonical; generated Markdown is a view, not another map.

## Researcher Views

Structured and combined paper analyses follow this order:

```text
Conclusion -> Applicability boundary -> Object and conditions
-> Method or model -> Quantitative results -> Evidence strength
-> Significance -> Source locations -> Missing items
```

Every comparison view includes `未报告与材料可用性` (or a semantically equivalent heading). For a multi-record input file, inspect every record rather than only the records that report the target metrics. List every record that is abstract-only, image-only/OCR-limited, missing, unreadable, or unavailable, and state the resulting evidence boundary. Do not let a complete table for the readable papers hide limitations elsewhere in the supplied material.

Bilingual and combined views preserve paragraph-level `Original` / `Chinese` pairs. Figures and tables appear near `placed_after`, with original and Chinese captions. Missing OCR, crops, translations, or placement evidence stays in `04-human-check.md`.

## Synthesis

Schema `1.1` comparisons add `comparability`, `incompatible_conditions`, and `ranking`. Comparability is one of:

- `comparable`
- `partially-comparable`
- `not-comparable`
- `insufficient-reporting`

Only fully comparable conditions may be ranked. Every synthesis statement still cites existing claim IDs through `supporting_claim_ids` or `contradicting_claim_ids`.
