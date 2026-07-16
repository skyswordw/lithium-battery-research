# Tools And Operations

## Deterministic Tools

| Tool | Purpose |
|---|---|
| `scripts/research_brief.py` | Validate Research Brief 1.0, select terminology packs, revise declared dimensions, and resolve deterministic concept groups |
| `scripts/protocol.py` | Normalize/revise Search Protocol 1.2, validate gates, compile queries, and calculate hashes |
| `scripts/finder.py plan` | Create the internal confirmed-scope file and the human-readable search plan |
| `scripts/finder.py revise` | Apply structured answers to declared scope questions |
| `scripts/finder.py confirm` | Accept quick defaults or confirm a resolved boundary and cost |
| `scripts/finder.py run` | Execute a confirmed search scope |
| `scripts/finder.py resume` | Resume only checkpoints bound to the current search identity |
| `scripts/finder.py review` | Generate or apply anonymous screening decisions |
| `scripts/finder.py validate` | Check artifacts and optional completion status |
| `scripts/finder.py handoff` | Write hash-bound consent for separately approved downstream Skills |
| `scripts/journal_profile.py` | Validate profile metadata, report review status, or compare two profile revisions |
| `scripts/journal_review_html.py` | Render a deterministic standalone journal-range review page from the review CSV contract |

Use scripts for contract-sensitive work. Do not reconstruct brief validation, terminology resolution, normalization, query compilation, hash logic, screening, or checkpoint behavior in prose.

`plan`, `revise`, and `confirm` are offline. Do not preflight or contact search endpoints until `run` verifies a current confirmation and current terminology identities. Do not run downstream Skills until `handoff` creates valid consent for each named stage.

Use `journal_profile.py validate`, `status`, or `diff --old ... --new ...` for deterministic profile maintenance. These commands read local metadata only; they do not fetch or infer CAS/JCR data.

Journal-range management is planned as a separate `finder.py journals` lifecycle: `init`, `status`, `add`, `set`, `import`, `review`, `preview`, `apply`, and `export`. The current renderer does not mutate profiles or implement that command surface. It produces an offline review page for prepared rows and keeps ordinary quick search independent.

## Source Roles

Assign one explicit role to each configured operation:

- `discovery`: independently find candidates.
- `metadata-verification`: cross-check DOI and bibliographic metadata; do not count this as independent discovery.
- `fallback-discovery`: search only after a discovery source fails; count only genuinely new fallback records as unique additions.
- `citation-expansion`: follow references or citing papers from seeds.
- `import`: ingest a user-supplied WoS, Scopus, CSV, TSV, RIS, or BibTeX export.
- `manual-access`: identify an authorized path that remains under researcher or Downloader control.

Normalize legacy roles at the input boundary: `primary` to `discovery`, `verification` to `metadata-verification`, and `fallback` to `fallback-discovery`. Never show T1/T2/T3 shorthand in the researcher-facing scope draft.

## Source Strategies

- `quick`: use OpenAlex for discovery. Use Crossref for metadata verification and only as fallback discovery when the primary source fails. Leave Semantic Scholar disabled and WoS/Scopus unprovided. State: `快速摸底，不代表系统查全`.
- `enhanced`: use OpenAlex and Semantic Scholar as independent discovery sources, with Crossref verification/fallback. Allow seeds and forward/backward citation expansion. Show every unavailable optional source as `not-configured` or `skipped`.
- `systematic`: use the enhanced public sources and accept WoS/Scopus imports. Save per-source hits, unique additions, failures, seed states, and stopping reasons. Without WoS/Scopus imports, completion is limited and must not imply complete database recall.

For a Chinese scope draft, use this researcher-facing structure rather than joining source names with a plus sign:

```text
主发现来源：OpenAlex
元数据核验与降级：Crossref
未启用：Semantic Scholar
未提供：WoS / Scopus 导出
适用范围：快速摸底，不代表系统查全
```

Preflight configured public sources. Retry 429, timeouts, and 5xx finitely. Save successful pages under the current search identity and resume them without repeating completed requests.

## Source States

Use only:

```text
success / zero-results / partial / failed / skipped / not-configured
```

Record availability, hit count, unique additions, failure reason, and fallback use. Count Crossref verification as zero independent discovery additions unless it actually runs as `fallback-discovery`. Continue with valid partial results when policy permits; do not fabricate missing metadata.

`availability_hint` may be `enabled`, `skipped`, `not-configured`, or `not-provided` in a plan. The last value means that no WoS/Scopus export was supplied. These hints are not runtime source states; normalize an absent import to `not-configured` or leave it unexecuted.

## Access Limits

Use `mailto` for API polite pools when supplied. Do not add MCP, CNKI, credential persistence, login automation, or access-control bypasses. Queue non-OA access without retaining session-bearing URLs.
