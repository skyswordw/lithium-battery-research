# Scope And Routing

## Topic Routes

Use one or two routes per search:

1. materials and chemistry: cathodes, anodes, electrolytes, separators, interfaces, solid-state batteries;
2. electrochemical characterization: EIS, GITT, HPPC, degradation diagnostics, operando methods;
3. modeling and parameter identification: equivalent-circuit, electrochemical, electro-thermal, reduced-order models;
4. battery management: SOC, SOH, SOP, balancing, fast charging, estimation, control;
5. thermal management: cooling, heating, propagation, pack thermal design;
6. low-temperature operation: charging, lithium plating, power capability, preheating;
7. safety: internal short circuit, thermal runaway, detection, propagation, mitigation;
8. aging and lifetime: mechanisms, accelerated tests, prediction, uncertainty, second life.

## Journal Pool Modes

- Default: search `strict` and `supplement`, rank `strict` first, and preserve the tier in output.
- `--strict-only`: exclude supplement records with an explicit reason.
- Match by normalized journal title and ISSN/EISSN. Ambiguous matches enter `maybe`.
- Candidate labels are configured screening metadata, not an assertion of current official ranking.

## Source Routing

1. User-authorized WoS/Scopus exports when supplied.
2. OpenAlex for public discovery and OA locations.
3. Crossref for DOI and bibliographic metadata checks.
4. Publisher pages or institutional access only for user-authorized retrieval.

Do not query CNKI in this plugin. Do not use scraped sources as the sole evidence for metadata or access status.

## Evidence Boundary

Title and abstract can support topic screening only. Finder may report metadata conflicts and access status, but it must not infer detailed methods, numeric results, mechanisms, or limitations from metadata.
