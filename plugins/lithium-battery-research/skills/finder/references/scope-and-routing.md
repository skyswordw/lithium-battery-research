# Scope And Routing

## Topic Routes

Use one or two primary routes per search:

1. materials and chemistry: electrodes, electrolytes, separators, interfaces, solid-state batteries;
2. electrochemical characterization: EIS, GITT, HPPC, degradation diagnostics, operando methods;
3. modeling and identification: equivalent-circuit, electrochemical, electro-thermal, reduced-order models;
4. battery management: SOC, SOH, SOP, balancing, charging, estimation, control;
5. thermal management: cooling, heating, propagation, pack thermal design;
6. low-temperature operation: charging, lithium plating, power capability, preheating;
7. safety: internal short circuit, thermal runaway, detection, propagation, mitigation;
8. aging and lifetime: mechanisms, accelerated tests, prediction, uncertainty, second life.

Translate the question into auditable concept groups. Finder adds lithium-battery, cold-condition, and thermal-process synonyms only when the query activates those concepts. Record every group in the search manifest.

## Search Modes

- `quick`: one initial result page by default; suitable for orientation and boundary refinement.
- `systematic`: multiple queries and pages with explicit `--confirm-scope`; suitable for reproducible retrieval.
- Imports plus a query screen imported records without network discovery unless `--search-with-import` is set.

## Journal Pool

- Default: strict and supplement tiers.
- `--strict-only`: exclude supplement records with an explicit reason.
- Match normalized journal title and ISSN/EISSN.
- Candidate labels are configured screening metadata, not current official ranking claims.

## Source Tiers

- T1: OpenAlex discovery plus Crossref DOI and metadata checks.
- T2: optional Semantic Scholar and publisher metadata.
- T3: user-supplied WoS, Scopus, CSV, RIS, or BibTeX exports.
- Manual: institution-authorized or anti-automation access that requires user control.

Preflight T1, use finite retries for 429/timeouts/5xx, checkpoint completed pages, and preserve partial results. Record availability, hits, unique additions, failure reason, and fallback use per source.

## Recall And Stopping

Use seed papers to detect query, year, pool, source-coverage, or type-screening misses. Expand with citation links when required. A declining count of unique additions can suggest saturation, but never proves complete recall.

## Evidence Boundary

Title, abstract, author keywords, and controlled concepts support topic screening only. Finder must not infer detailed methods, numeric results, mechanisms, or limitations from metadata. Do not query CNKI or use scraped sources as sole metadata evidence.
