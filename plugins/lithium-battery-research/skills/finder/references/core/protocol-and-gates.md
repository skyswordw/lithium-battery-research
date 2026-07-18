# Search Plan And Gates

## Researcher-Facing Plan

Before retrieval, turn the request into a non-executable Research Brief 1.0 and a draft 检索方案. The brief may cover only object/system, chemistry/material, operating condition, intervention/mechanism, outcome, evidence requirement, and exclusions. The Router supplies stated dimensions and dynamically composed `scope_questions`; the script validates them. Select a question only when the missing dimension can change retrieval or inclusion, use the researcher's language, never re-ask a supplied fact, and stop at five questions.

The researcher-facing plan shows only the original question and boundary-changing scope, assumptions and risks, exact dates, journal scope, source coverage, and estimated cost. Do not show concept groups, compiled queries, protocol or pack identities, hashes, internal paths, or source-tier shorthand. Never mention or link the saved plan file, output directory, or another local path during scope confirmation; render the useful plan content directly. After confirmation, call it the 已确认的检索范围.

## Internal Compatibility

Store execution state as Search Protocol 1.2. Let `scripts/research_brief.py` validate and resolve the scientific brief, then let `scripts/protocol.py` compile queries and calculate internal identities. Bind selected terminology pack versions and hashes so semantic changes invalidate confirmation. Existing 1.0, 1.1, and 1.2 artifacts remain readable and resumable without silently changing their meaning. Never edit compiled queries, identities, or confirmation hashes manually.

## Confirmation Gate

- `quick`: create a draft first. Ask zero to five material questions. Let the researcher either accept all displayed defaults or revise declared options. Show remaining uncertainty and its recall/noise risk.
- `systematic`: require answers to every critical scope question, explicit resolved confirmation, and no unresolved boundary. Do not contact search endpoints before the gate passes.
- `import`: allow screening supplied files without public discovery. If discovery is also requested, apply the quick or systematic gate to that part.

Changing the scientific boundary, journal/source policy, or input files creates a different search plan. Invalidate the earlier confirmation and its saved progress.

Do not ask questions merely to reach a quota. Dates, journal scope, source coverage, and cost are displayed plan fields, never scientific question slots.

Before confirmation, network calls must be zero. Cost estimates use request units: short is at most 6, medium is 7-30, and long is above 30. Any requested citation expansion or downstream Skill makes the proposed workflow long and requires a separate consent step. Show search mode, source coverage, journal range, dates, and cost in the draft without consuming the three-to-five scientific-question budget.

Finder confirmation authorizes Finder only. After completion, generate `workflow-consent.json` only for researcher-approved downstream stages. Internally bind consent to the current confirmed scope and paper-list contents; never store researcher identity or raw replies.

## Screening Order

1. Preserve source failures and partial results.
2. Normalize and merge metadata.
3. Deduplicate by DOI, then fuzzy title and first author.
4. Exclude historical warning-list matches and retracted papers as independent hard gates.
5. Apply the confirmed journal scope: exclude out-of-profile records only for a hard filter; retain and rank them for `ranking-only`.
6. Apply year, Research Article, publication-quality, and topic gates.
7. Explain every seed as retrieved, excluded, or missed.
8. Rank only after screening, without treating journal tier or citations as evidence strength.
9. Prepare separately authorized downstream handoffs; do not acquire or read full text automatically.

## Evidence Boundary

Use title, abstract, author keywords, and concepts for topic screening. Metadata does not establish detailed methods, numerical results, mechanisms, contributions, or limitations. Citation counts affect ordering only and are never scientific evidence.

## Completion States

- `complete`: required sources and gates completed.
- `complete-with-limitations`: a quick or legacy run retained usable partial results with disclosed source or search-scope limits.
- `review-required`: seeds are missing or material human-review items remain.
- `incomplete`: required systematic sources or gates did not complete.

A systematic public-source run without WoS or Scopus imports may finish only as `complete-with-limitations`; describe it as a limited systematic search, not complete database recall. Never label a failed source as zero results.
