# Tools And Operations

## Deterministic Tools

| Tool | Purpose |
|---|---|
| `scripts/protocol.py` | Normalize/revise Search Protocol 1.1, validate gates, compile queries, and calculate hashes |
| `scripts/finder.py plan` | Create `search-protocol.json` and the human-readable plan |
| `scripts/finder.py revise` | Apply structured answers to declared scope questions |
| `scripts/finder.py confirm` | Accept quick defaults or confirm a resolved boundary and cost |
| `scripts/finder.py run` | Execute a confirmed protocol |
| `scripts/finder.py resume` | Resume only checkpoints in the current protocol namespace |
| `scripts/finder.py review` | Generate or apply anonymous screening decisions |
| `scripts/finder.py validate` | Check artifacts and optional completion status |
| `scripts/finder.py handoff` | Write hash-bound consent for separately approved downstream Skills |

Use scripts for contract-sensitive work. Do not reconstruct normalization, query compilation, hash logic, screening, or checkpoint behavior in prose.

`plan`, `revise`, and `confirm` are offline. Do not preflight or contact search endpoints until `run` verifies a current confirmation. Do not run downstream Skills until `handoff` creates valid consent for each named stage.

## Source Roles

- T1 discovery: OpenAlex.
- T1 verification and fallback: Crossref.
- T2 optional expansion: Semantic Scholar or publisher metadata.
- T3 supplied evidence: WoS, Scopus, CSV, TSV, RIS, or BibTeX exports.
- Manual access: institution-authorized or anti-automation pages controlled by the user or Downloader.

Preflight configured public sources. Retry 429, timeouts, and 5xx finitely. Save successful pages under the protocol namespace and resume them without repeating completed requests.

## Source States

Use only:

```text
success / zero-results / partial / failed / skipped / not-configured
```

Record availability, hit count, unique additions, failure reason, and fallback use. Continue with valid partial results when policy permits; do not fabricate missing metadata.

## Access Limits

Use `mailto` for API polite pools when supplied. Do not add MCP, CNKI, credential persistence, login automation, or access-control bypasses. Queue non-OA access without retaining session-bearing URLs.
