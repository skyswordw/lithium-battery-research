# Search Plan And Gates

## Researcher-Facing Plan

Before retrieval, turn the request into a draft 检索方案. Show the original question, inferred research purpose, scientific boundary, exact dates, scope questions, concept groups, journal scope, source coverage, seeds, limits, assumptions, unresolved questions, and estimated effort. After confirmation, call it the 已确认的检索范围.

## Internal Compatibility

Store the search plan in `search-protocol.json` as Search Protocol 1.2. Let `scripts/protocol.py` normalize values, compile queries, and calculate internal identities. Existing 1.0 and 1.1 runs remain readable and resumable without silently changing their meaning. Never edit compiled queries, `protocol_id`, or confirmation hashes manually.

## Confirmation Gate

- `quick`: create a draft first. Ask one to five material questions, normally three to five for a vague request. Let the researcher either accept all displayed defaults or revise declared options. Show remaining uncertainty and its recall/noise risk.
- `systematic`: require answers to every critical scope question, explicit resolved confirmation, and no unresolved boundary. Do not contact search endpoints before the gate passes.
- `import`: allow screening supplied files without public discovery. If discovery is also requested, apply the quick or systematic gate to that part.

Changing the scientific boundary, journal/source policy, or input files creates a different search plan. Invalidate the earlier confirmation and its saved progress.

Do not ask questions merely to reach a quota. Prefer system level, intervention route, adjacent-strategy exclusions, priority outcomes, and evidence requirements. Display date and mode defaults in the scope draft rather than spending question slots on them.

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
