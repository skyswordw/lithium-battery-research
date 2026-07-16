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

For new tasks, first map supplied facts into Research Brief 1.0 dimensions: object/system, chemistry/material, operating condition, intervention/mechanism, outcome, evidence requirement, and exclusions. Then compose `scope_questions` dynamically from the actual request. Ask only when an unresolved dimension can alter retrieval or inclusion; use the researcher's language and give concrete choices plus a proposed default and risk. Do not reuse a topic template or ask again about facts already present in the request.

Load battery core plus only the terminology packs implicated by the request. These packs are vocabulary aids, not questionnaires: use aliases, hierarchy, and ambiguity notes to understand and expand terms, never to decide automatically which scientific boundary matters. Resolve the validated brief into `required`, `optional`, and `exclude` concept groups. Terms within a group use OR; required groups use AND; optional groups produce expansion queries; exclusions are applied during metadata screening. Concept groups remain internal and are recorded in execution artifacts, not the researcher-facing plan.

## Search Modes

- `quick`: at most two queries and one page per discovery source by default; save assumptions, show the scope draft, and execute only after the researcher accepts defaults or resolves questions.
- `enhanced`: add an independent discovery source, optional seeds, and citation expansion when requested; show the increased cost before confirmation.
- `systematic`: use multiple queries and pages, preserve source-level contributions and stopping reasons, and execute only after `confirm --choice resolved`.
- `import`: screen supplied records offline by default. Public discovery runs only when the confirmed source strategy requests it.

## Research Purpose

Infer one purpose for the draft, display it, and let the researcher change it without spending a scientific scope-question slot:

| Purpose | Suggested journal scope | Suggested source strategy |
|---|---|---|
| `orientation` | `broad-ranked` | `quick` |
| `core-evidence` | `broad-ranked`; offer a reviewed custom range if hard filtering is requested | `enhanced`, or `systematic` when reproducible database coverage is requested |
| `engineering-review` | `broad-ranked`; prioritize project journals after review | `enhanced` |
| `institution-policy` | `broad-ranked` until the supplied list is reviewed and applied as `custom` | Match the requested quick, enhanced, or systematic workflow |

## Journal Scope

Journal management is an independent workflow, not a prerequisite for quick search. On first use, describe the 51-journal lithium-battery default priority range as a generic, static starting point, recommend review, and offer: quick topic review, full list, temporarily use for ranking, or import an existing list. A researcher who chooses to continue with the default can still run an ordinary quick search immediately.

Match journal title and ISSN/EISSN against a versioned profile. Persist `preset`, `profile_id`, `profile_version`, `as_of`, `review_due`, `profile_hash`, `filter_mode`, and `candidate_label` under `journal_scope`. A custom profile also records `custom_profile_path` and `custom_profile_hash`.

| Preset | Scope | Filter | Researcher-facing meaning |
|---|---|---|---|
| `broad-ranked` | Flat 51-journal default plus `outside-profile` | `ranking-only` | 锂电研究默认重点期刊范围（静态通用起点，仅用于排序） |
| `custom` | Researcher-reviewed project list | `ranking-only`, or `hard` only when fully reviewed | A versioned project profile with explicit decisions |

Recommend `broad-ranked` for orientation so new engineering work outside the 51-journal profile is not silently lost. Never describe journal tier as paper quality, evidence strength, or current official ranking. Historical warning-list matches and retracted papers remain hard exclusions in every preset.

Within journal review, `prefer` changes ordering only. Journal membership and priority are not evidence-strength judgments. Under `ranking-only`, `remove` lowers or removes priority-range membership but does not guarantee that matching papers will be absent from discovery results.

Keep `core-top`, `core-engineering`, `strict-only`, and `strict-and-supplement` only as legacy compatibility paths for existing profiles and runs. The registered 2025.1 snapshot preserves its historical 43+8 structure; new project profiles use flat `default` plus optional user-selected `preferred`. Preserve the journal-profile binding of an existing search plan; a new profile never silently changes an existing run. For `custom`, guide the researcher in natural language and use the project workflow rather than asking them to edit the bundled CSV.

The bundled `2025` labels are static candidate metadata. Annual maintenance means reviewing and versioning the profile; it does not imply an official 2026 CAS/JCR update. Do not fetch or redistribute unauthorized CAS/JCR data.

## Recall And Stopping

Use seed papers to detect query, year, journal-scope, source-coverage, or type-screening misses. Expand with citation links when required. A declining count of unique additions can suggest saturation, but never proves complete recall.

## Evidence Boundary

Title, abstract, author keywords, and controlled concepts support topic screening only. Finder must not infer detailed methods, numeric results, mechanisms, or limitations from metadata. Do not query CNKI or use scraped sources as sole metadata evidence.
