---
name: finder
description: Find, import, screen, deduplicate, rank, and lawfully acquire lithium-battery Research Articles through a reproducible search protocol and versioned paper ledger. Use for quick literature orientation, confirmed systematic OpenAlex/Crossref searches, CSV/RIS/BibTeX or WoS/Scopus screening, seed-paper recall checks, configured journal-pool filtering, and OA acquisition queues. Do not use for full-paper interpretation or manuscript writing.
---

# Finder Router

Do not improvise the search procedure from model memory. Route the request, load the declared fragments, create a machine-readable protocol, and then invoke the deterministic scripts.

## Route Every Request

1. Read [manifest.yaml](manifest.yaml).
2. Read every file under `always_load` in the manifest.
3. Detect one or more workflow values and state them in one short line.
4. Read only the matching workflow fragments.
5. Follow the loaded workflow and use on-demand references only when required.

Workflow values:

- `quick-search`: map a topic quickly; inferred assumptions are allowed but must be saved.
- `systematic-search`: run a reproducible search only after explicit protocol confirmation.
- `import-and-screen`: screen CSV, TSV, RIS, BibTeX, WoS, or Scopus exports.
- `recall-and-gap-check`: test seed recall and expand queries or citations to explain gaps.

Combined requests may declare more than one desired workflow, but Finder authorizes only Finder. Resume an interrupted run from its existing output directory and protocol; never silently construct a new protocol for the same run.

## Use The Protocol Lifecycle

Resolve commands from this Skill directory:

```bash
python3 scripts/finder.py plan --intake <intake.json> --output-dir <output-dir>
python3 scripts/finder.py revise --output-dir <output-dir> --answers <answers.json>
python3 scripts/finder.py confirm --output-dir <output-dir> --choice defaults|resolved
python3 scripts/finder.py run --output-dir <output-dir>
python3 scripts/finder.py resume --output-dir <output-dir>
python3 scripts/finder.py review --output-dir <output-dir> [--apply <decisions.csv>]
python3 scripts/finder.py validate --output-dir <output-dir> [--completion]
python3 scripts/finder.py handoff --output-dir <output-dir> --stages reader,citation,downloader
```

`plan` must stop at a draft and make no network request. Present the scope draft, expected effort, and up to five questions before asking the researcher to accept quick defaults or revise the boundary. Use `revise` only with declared question IDs and options. Confirm quick defaults with `--choice defaults`; use `--choice resolved` only after all displayed questions are answered. Systematic mode requires resolved scope and explicit confirmation. Never edit compiled queries or hashes by hand.

After Finder completes, offer three natural next actions: fill recall gaps, acquire selected full texts, or begin full-paper reading. Run `handoff` only after the researcher separately approves named downstream stages. Do not call Reader, Citation, or Downloader merely because the original request mentions a research summary.

Legacy v0.2 quick `run --mode ... --query ...` remains a deprecated compatibility boundary through v0.4. Prefer the protocol lifecycle for every new task. Search Protocol 1.0 may resume a run that already started; create a 1.1 draft for new work.

## Keep The Boundary

- Preserve `schema_version=2.0` and the decisions `include / exclude / human-review`.
- Treat configured CAS zone labels as candidates, not official institutional verification.
- Use public metadata and user-supplied exports. Do not query CNKI or scrape access-controlled pages.
- Download only lawful OA files. Send institution-only or anti-automation access to the Downloader Skill or a human task.
- Do not store credentials, cookies, institutional sessions, or reviewer identity.
- Keep detailed methods, evidence, contributions, and limitations for Reader.
