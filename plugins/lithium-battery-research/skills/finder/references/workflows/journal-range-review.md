# Journal Range Review

Use this workflow when a researcher wants to inspect, personalize, import, or approve the journal priority range. Keep it separate from paper discovery and screening. An unfinished journal review must not block ordinary `quick-search`.

## First Use

State all of the following before opening the review surface:

- the default priority range contains 51 lithium-battery journals;
- it is a generic, static starting point rather than an official or automatically current ranking;
- review is recommended before project use;
- the available paths are quick topic review, full list, temporarily use for ranking, or import an existing list.

If the researcher chooses temporary ranking use, continue with `broad-ranked`. Explain that preferred journals sort earlier, journal range is not evidence strength, and removing a journal in `ranking-only` does not guarantee absence from discovery results.

## Finder Lifecycle

The command family is intentionally subordinate to the single Finder Skill:

```text
finder.py journals init
finder.py journals status
finder.py journals add
finder.py journals set
finder.py journals import
finder.py journals review
finder.py journals preview
finder.py journals apply
finder.py journals export
```

The intended lifecycle is:

1. `init` creates a project-local working range from the bundled default without modifying shared profile data.
2. `status` reports counts and review progress without requiring a decision.
3. `add` adds one researcher-supplied journal; `set` changes one journal decision or priority.
4. `import` merges an existing list while preserving origin and surfacing duplicates or invalid rows.
5. `review` creates the standalone offline HTML. After editing, export progress from the page and feed that file back through `import`; the page never writes project state directly.
6. `preview` summarizes the imported effects. `apply --confirm` explicitly accepts that preview and creates an immutable project profile version.
7. `export` writes portable decisions for reuse or audit.

Use `--project-root` when the current directory is not the intended research project. Configuration precedence is: a profile explicitly selected for this search, the latest applied project profile, then the bundled default. Name or ISSN lookup uses bounded public Crossref journal metadata only when identity is incomplete; lookup failure or conflict remains pending.

## Review Contracts

Renderer input and imported journal rows use this exact order:

```text
journal,issn,priority,active,topic_tags,origin,decision
```

Allowed actions are `keep`, `prefer`, `remove`, and `pending`. Exported progress uses:

```text
journal,issn,decision,priority,reason
```

The page must remain deterministic and offline: no server, external assets, network calls, localStorage, sessionStorage, cookies, credentials, reviewer identity, or internal hashes and paths in visible output. Escape embedded HTML and JSON, construct user content with text nodes, and neutralize spreadsheet formulas in every exported CSV cell.

Bulk changes require confirmation showing the affected count. Undo covers row decisions, bulk changes, imports, additions, and restored progress. Restoring progress matches journal plus ISSN and reports unmatched or invalid input without silently changing unrelated rows.
