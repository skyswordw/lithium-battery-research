# Upstream Capability Audit

This audit records the retained boundaries for Citation, Finder, Reader, and Radar. v0.4.4 adopts Nature Reader workflow material and Nature Literature Pipeline interaction patterns without creating second execution backends.

Use the [product boundary](product-boundary.md) as the governing test: if removing lithium-specific configuration leaves behavior essentially unchanged, treat the capability as general infrastructure and prefer a mature pinned upstream implementation.

## Audit Basis

- Citation provenance: `Yuan1z0825/nature-skills`, `skills/nature-citation`, commit `5d2ba1dee1c087be6de8f4a8aad4b27f04974be9`, matching the current third-party notice.
- Reader and literature-pipeline adaptation snapshot: `Yuan1z0825/nature-skills`, commit `3f03388dc4c183ec0acc92176fcbf3f9b504041e`.
- A comparison snapshot is not an adoption decision. Any future reuse must pin its own source commit, license, retained files, and local changes.

## Citation Matrix

| Capability | Current lithium Skill | Nature Citation | Classification |
|---|---|---|---|
| Stable claim segmentation | Retained with stable segment IDs | Provided | Shared infrastructure |
| Query construction | Retained and adapted for the configured journal profile | Provided | Shared infrastructure |
| Crossref discovery and metadata | Retained | Provided | Shared infrastructure |
| Conservative support grading | Retained; metadata remains candidate-only | Provided | Shared research-quality rule |
| RIS, EndNote, Zotero RDF export | Retained | Provided | Shared infrastructure |
| Long-text batching | Retained as section batches above about ten segments | Provided | Shared infrastructure |
| Review artifacts | JSON and Markdown maps retained | Richer upstream review/report flow | Partial retention; audit before change |
| Chinese operating mode | Not preserved as a distinct core fragment | Provided | Reuse gap, not lithium-specific |
| Journal scope | Shared 43 strict and 8 supplement lithium-battery journals | Nature/CNS family scope | Lithium-specific differentiation |
| Finder paper-list contract and downstream consent | Supported | Not a Nature Citation concern | Plugin integration differentiation |
| Battery-context evidence limits | Chemistry, cell format, temperature, duty cycle, and validation context | Generic claim support | Lithium-specific differentiation |

The present Citation script duplicates several upstream foundations. A future revision should first build a file-and-function retention map, then decide whether to resync the upstream router, Chinese mode, review artifacts, and script before applying only the journal-profile and Finder adapters. Do not replace the lithium journal policy or evidence-context rules with the Nature/CNS whitelist.

## Finder Matrix

| Capability | Current lithium Finder | Nature Academic Search | Classification |
|---|---|---|---|
| Multi-source routing and failure disclosure | Role-based discovery, verification, fallback, citation expansion, and import states | T1/T2/T3 routing across broader scholarly sources | Overlapping infrastructure |
| Query construction | Search Protocol concept groups and deterministic compilation | General academic query strategy | Overlapping infrastructure |
| Deduplication and metadata merge | DOI plus fuzzy title/author, conflict review, publisher-version preference | General dedup engine | Overlapping infrastructure |
| Import formats | CSV/TSV/RIS/BibTeX and WoS/Scopus exports | Citation-file conversion and reference management | Partial overlap |
| Preflight, retry, and degradation | Deterministic public-API runtime and checkpoints | Script/MCP readiness and fallback rules | Overlapping infrastructure |
| Scope confirmation | Draft, revise, confirm, cost gate, deterministic search identity | No equivalent research-boundary workflow | Lithium workflow differentiation |
| Journal and warning policy | Versioned core-top, core-engineering, broad-ranked, and custom scopes; static candidate labels; historical warning exclusion | General source selection | Lithium-specific differentiation |
| Topic and article screening | Battery concepts, article type, evidence level, relevance, human review | General result presentation | Lithium-specific differentiation |
| Seed recall and gap accounting | Explicit retrieved/excluded/missed state | Related-paper and citation workflows | Lithium workflow differentiation |
| Reproducible paper list and resume | Search Protocol 1.2, paper schema v2, checkpoints, completion states | General search results and MCP workflows | Plugin contract differentiation |
| PubMed/MeSH and broad biomedical search | Out of current scope | Provided | Upstream-only, adopt only if requirements expand |
| Citation-impact and strict-other-citation audit | Out of Finder scope | Provided | Separate workflow, not a Finder gap |

A future Finder revision should reuse only demonstrably better generic components, such as source adapters, converters, or dedup test cases. It should not replace the search-scope confirmation gate, battery topic routes, journal/warning policy, seed accounting, or paper-list contract. An MCP server remains optional rather than a prerequisite.

## Reader Matrix

| Capability | Current lithium Reader | Nature Reader | Classification |
|---|---|---|---|
| Source acquisition boundary | Finder paper list, local PDFs, Downloader file map | DOI/arXiv, HTML, pasted text, PDF variants | Complementary boundaries |
| Selectable and scanned PDFs | Basic local PDF/readability path | Explicit source fragments and OCR routing | Upstream infrastructure advantage |
| Whole-document source map | Evidence locators in structured records | Page/section source mapping | Overlapping infrastructure |
| Figure and table extraction | Not a primary capability | Dedicated extraction and placement workflow | Upstream-only presentation capability |
| Grounding and uncertainty | Claim scope, locators, direct/inferred/contradictory support | Strong grounding rules | Shared research-quality rule |
| Paper analysis schema | Nine dimensions from problem through limitation | General full-paper reading workflow | Lithium research differentiation |
| Cross-paper synthesis | Claim-ID-linked structured synthesis | Reader-oriented narrative output | Lithium workflow differentiation |
| Finder and Downloader integration | Paper schema v2, consent, minimal mapping | Not provided | Plugin integration differentiation |
| Output validation | Machine-readable records, evidence records, synthesis validation | Human-readable book/report contract | Complementary outputs |

The v0.4.4 combination boundary is: pinned Nature Reader workflows for source-type detection, OCR routing, figures, source maps, bilingual reading, and grounded follow-up; one lithium Reader engine for Finder/Downloader intake, evidence validation, condition-aware battery fields, and cross-paper comparability. There is no second Reader entry point.

## Radar Matrix

Nature Literature Pipeline contributes monitoring-profile, digest, reading-depth, calibration, scheduling-verification, and raw-archive interaction patterns. It does not provide a deterministic executable state engine or unit tests. The local Tracker therefore remains the single engine for identity, idempotence, source-failure semantics, atomic state, and deltas, while the user-facing Skill is presented as Lithium Battery Radar. Product-specific Hermes, messaging, knowledge-base, CNKI, team, and filesystem examples are not retained.

## Follow-Up Order

1. Audit Citation first because it already declares an upstream adaptation and currently duplicates the upstream execution core.
2. Audit Reader next around source ingestion and presentation, while keeping the lithium evidence contract authoritative.
3. Audit Finder last and only at the generic infrastructure layer; its confirmed search scope, policy, and paper-list contract are intentional domain behavior.
4. For each revision, freeze a baseline, write a retention matrix at file and test level, pin a commit, preserve the upstream license, and require behavior parity before adding lithium-specific adapters.
