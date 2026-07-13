# Protocol And Gates

## Protocol First

Translate the request into Search Protocol 1.0 before retrieval. Record the original question, scientific boundary, concept groups, sources, seeds, limits, policy versions, assumptions, and unresolved questions. Let `scripts/protocol.py` normalize values, compile queries, and calculate identity hashes.

Do not edit compiled queries or hashes manually. A protocol is runnable only when its current canonical hash matches `protocol_id` and the confirmation hash.

## Confirmation Gate

- `quick`: allow implicit confirmation after saving every assumption and unresolved question. Report the provisional boundary with the results.
- `systematic`: require explicit confirmation and no unresolved questions. Do not contact search endpoints before the gate passes.
- `import`: allow screening supplied files without public discovery. If discovery is also requested, apply the quick or systematic gate to that part.

Changing the scientific boundary, policy hashes, or input-file hashes creates a different protocol. Invalidate earlier confirmation and protocol-scoped checkpoints.

## Screening Order

1. Preserve source failures and partial results.
2. Normalize and merge metadata.
3. Deduplicate by DOI, then fuzzy title and first author.
4. Exclude historical warning-list and out-of-pool records.
5. Apply year, Research Article, publication-quality, and topic gates.
6. Explain every seed as retrieved, excluded, or missed.
7. Rank only after screening.
8. Download lawful OA files and queue other authorized access paths.

## Evidence Boundary

Use title, abstract, author keywords, and concepts for topic screening. Metadata does not establish detailed methods, numerical results, mechanisms, contributions, or limitations. Citation counts affect ordering only and are never scientific evidence.

## Completion States

- `complete`: required sources and gates completed.
- `complete-with-limitations`: a quick or legacy run retained usable partial results with disclosed source or protocol limits.
- `review-required`: seeds are missing or material human-review items remain.
- `incomplete`: required systematic sources or gates did not complete.

Never label a failed source as zero results.
