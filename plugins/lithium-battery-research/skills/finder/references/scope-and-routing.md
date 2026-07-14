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

Translate the question into `required`, `optional`, and `exclude` concept groups. Terms within a group use OR; required groups use AND; optional groups produce expansion queries; exclusions are applied during metadata screening. Record every group in the protocol and manifest.

## Search Modes

- `quick`: at most two queries and one page per source by default; save assumptions, show the scope draft, and execute only after the researcher accepts defaults or resolves questions.
- `systematic`: multiple queries and pages; run `plan`, resolve open questions, and execute only after `confirm --choice resolved`.
- `import`: screen supplied records offline by default. Public discovery runs only when configured as a T1/T2 protocol source.

## Journal Pool

- Default: strict and supplement tiers.
- `journal_pool_mode=strict-only`: exclude supplement records with an explicit reason.
- Match normalized journal title and ISSN/EISSN.
- Candidate labels are configured screening metadata, not current official ranking claims.

## Source Tiers

- T1: OpenAlex discovery plus Crossref DOI and metadata checks.
- T2: optional Semantic Scholar and publisher metadata.
- T3: user-supplied WoS, Scopus, CSV, RIS, or BibTeX exports.
- Manual: institution-authorized or anti-automation access that requires user control.

Preflight configured public sources, use finite retries for 429/timeouts/5xx, checkpoint completed pages under `protocol_id`, and preserve partial results. Record status, availability, hits, unique additions, structured failure, and fallback use per source.

## Recall And Stopping

Use seed papers to detect query, year, pool, source-coverage, or type-screening misses. Expand with citation links when required. A declining count of unique additions can suggest saturation, but never proves complete recall.

## Evidence Boundary

Title, abstract, author keywords, and controlled concepts support topic screening only. Finder must not infer detailed methods, numeric results, mechanisms, or limitations from metadata. Do not query CNKI or use scraped sources as sole metadata evidence.
