# Ranking And Digest

Radar uses an internal 100-point ordering aid. It never presents a decimal score as scientific precision. Researcher-facing output shows only a priority band and concrete reasons.

| Dimension | Cap | Deterministic signal |
| --- | ---: | --- |
| Topic relevance | 40 | Finder relevance score or categorical fallback |
| Validation maturity | 20 | Available reading depth plus publication/quality checks |
| Metric completeness | 15 | Abstract-level quantitative values, units, and result language |
| Engineering relevance | 15 | Configured engineering terms in topical text |
| Seed relation | 10 | Finder seed similarity |

Every dimension is clamped to its cap and the total is recalculated from the clamped values. Journal tier, candidate zone, venue prestige, and citation count do not increase evidence strength or any Radar dimension.

## Digest Invariants

- Name every changed paper by title. Internal record IDs are for machine-readable compatibility artifacts and must not replace titles or appear in the default researcher digest.
- When a citation count changes, describe it as a bibliographic update and explicitly state that it is not stronger scientific evidence.
- When a highly cited review or prestigious-venue paper is outside the monitored article type, system level, or topic, explain that scope mismatch. Do not imply that it is weak research or admit it because it is prominent.
- For metadata-only records, explicitly state that methods, performance, and scientific conclusions have not been verified. Apply this boundary to the digest as a whole even when individual cards are concise.

## Calibration

After two or three real runs, review the selected and rejected candidates with the user:

- If nearly every digest item is high priority, tighten topic routes or engineering terms.
- If useful papers remain low priority, inspect missing abstracts, route coverage, and seed relations before changing caps.
- Do not change the fixed caps inside an existing state. A changed profile requires new state so historical ordering remains interpretable.
- Treat priority as reading order, not paper quality or truth.

## Reading Depth

- `metadata-only`: title and bibliographic fields only. Do not state a method or scientific result.
- `abstract-only`: methods and results may be described only as abstract-reported and pending full-text verification.
- `full-text-available`: a validated file may exist, but Radar still does not read it automatically. The card requests researcher-authorized targeted reading.

Each card includes why the paper is relevant, route/system level, method, supported result status, reading depth, limitations, and a concrete next step. When evidence is absent, say what is missing instead of filling the gap.
