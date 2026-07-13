# Output Contract

A Reader workspace contains:

```text
00-reader-intake.md
01-reading-queue.csv
02-evidence-ledger.csv
03-cross-paper-synthesis.md
04-human-check.md
synthesis.json
records/
papers/
```

## Reading Queue

`01-reading-queue.csv` records:

```text
paper_id,title,doi,journal,year,finder_decision,pdf_status,source_pdf,record_path,analysis_status
```

`pdf_status` is `available`, `missing`, or `invalid`. Reader includes Finder rows whose decision is `include`; other Finder decisions remain in Finder's own audit trail.

## Paper Record

Each `records/<paper-id>.json` contains bibliographic metadata, source PDF status, reading coverage, and all nine framework dimensions. A dimension has:

```json
{
  "summary": "Concise answer or explicit unresolved status",
  "claims": [
    {
      "claim_id": "p-...-problem-01",
      "statement": "One checkable scientific statement",
      "evidence_scope": "full_text",
      "support": "direct",
      "locator": {
        "section": "Methods",
        "page": "5",
        "figure": "",
        "table": "",
        "supplement": ""
      },
      "excerpt": "",
      "confidence": "high",
      "notes": ""
    }
  ],
  "unknowns": []
}
```

Scientific claims accept only `abstract` or `full_text` evidence scopes. Abstract claims must use `Abstract` as a section locator. Full-text claims need at least one non-empty locator. `inferred` claims cannot use high confidence.

## Evidence Ledger

`02-evidence-ledger.csv` is generated from records:

```text
paper_id,dimension,claim_id,statement,evidence_scope,support,locator,excerpt,confidence,notes
```

Do not edit it directly. Edit JSON records and rerun `render`.

## Synthesis

`synthesis.json` contains `comparisons` and `gaps`. Each comparison statement must cite one or more existing claim IDs in `supporting_claim_ids` or `contradicting_claim_ids`. Rendering refuses dangling references.

`03-cross-paper-synthesis.md`, `04-human-check.md`, and `papers/*.md` are generated views. Regenerate them after changing records or synthesis.
