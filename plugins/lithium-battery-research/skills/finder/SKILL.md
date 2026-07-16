---
name: finder
description: Turn ambiguous lithium-battery research questions into confirmed, reproducible searches and a versioned paper list using battery-specific scope, journal-range, source-coverage, screening, and seed-recall rules. Use for quick orientation, enhanced or systematic public searches, CSV/RIS/BibTeX or WoS/Scopus screening, seed-paper gap checks, and preparing included papers for separately authorized downstream work. Do not use for full-text acquisition, full-paper interpretation, or manuscript writing.
---

# Finder Router

Use Finder as the lithium-battery research workflow layer built on general scholarly infrastructure. Convert the researcher's language into a confirmed search scope, source strategy, journal-range policy, and reproducible paper list. Do not improvise the procedure from model memory.

## Route Every Request

1. Read [manifest.yaml](manifest.yaml).
2. Read every file under `always_load` in the manifest.
3. Detect one or more workflow values and state them in one short researcher-facing line. Translate internal values into natural language such as "快速摸底"; never emit raw workflow or state values such as `quick-search`, `systematic-search`, `draft`, or `needs-review`.
4. Read only the matching workflow fragments.
5. Draft the scientific scope in the researcher's language. Map supplied facts into Research Brief 1.0 dimensions and declare `scope_questions` only for missing boundaries that can change retrieval or inclusion. Compose question wording, options, and defaults from the actual research question; do not select a fixed topic template. Never repeat a supplied fact and never ask more than five questions.
6. Follow the loaded workflow and use on-demand references only when required.

Workflow values:

- `quick-search`: map a topic quickly; inferred assumptions are allowed but must be saved.
- `systematic-search`: run a reproducible search only after the researcher confirms the complete search scope.
- `import-and-screen`: screen CSV, TSV, RIS, BibTeX, WoS, or Scopus exports.
- `recall-and-gap-check`: test seed recall and expand queries or citations to explain gaps.
- `journal-range-review`: independently inspect or revise the journal priority range; this optional workflow never blocks an ordinary quick search.

Default a new “find / understand / map this topic” request to `quick-search`. Use `systematic-search` only when the researcher explicitly requests a systematic, reproducible, comprehensive, or database-import-backed search. A broad topic, doctoral context, engineering review, or request to compare methods is not by itself authorization to upgrade the workflow or cost.

Combined requests may declare more than one Finder workflow, but Finder authorizes only Finder. Resume an interrupted run from its existing output directory and confirmed search scope; never silently replace that scope for the same run.

## Use The Search Plan Lifecycle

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

For every new search request, run `finder.py plan` before replying with the scope draft, even when the user asks only to clarify the topic. Do not substitute an unpersisted prose-only draft. `plan` must stop at a draft and make no network request. Before calling it, prepare `dimensions` from facts already stated by the researcher and a `scope_questions` array for genuinely open boundaries. Each declared question contains one of the seven dimensions, a concise prompt, single/multiple selection, researcher-readable options, a proposed default, and one concrete risk. Use the same language as the researcher. An empty `scope_questions` array means the scientific request is already specific enough.

The script validates the non-executable Research Brief 1.0, selects only relevant bundled terminology packs, and resolves the brief into deterministic concept groups. The seven possible scientific dimensions are object/system, chemistry/material, operating condition, intervention/mechanism, outcome, evidence requirement, and exclusions. Terminology packs supply aliases, hierarchy, and ambiguity notes only; they never decide which dimension to ask, the question wording, defaults, or template fields. When a plain intake omits `scope_questions`, the script provides only a conservative fallback; do not treat that fallback as the preferred researcher interaction.

Present only the boundary-changing scientific scope, assumptions and risks, exact dates, journal range, source coverage, and expected cost. Reproduce the plan's record limit, request-unit limit, and researcher-readable duration class in every final scope draft, including fully specified requests. Do not expose implementation files, protocol or pack identities, hashes, compiled queries, raw workflow/state values, source-tier shorthand, or internal paths. During scope confirmation, never mention or link the saved draft file, output directory, or any local path; show the relevant draft content directly in the response. Use `revise` only with declared question IDs and options. Confirm quick defaults with `--choice defaults`; use `--choice resolved` only after all displayed questions are answered. Systematic mode requires a resolved scope and explicit confirmation.

End the draft response with two direct choices: “按当前默认范围快速摸底” and “先调整研究范围”. Mention journal-range review as optional context, but do not make it a third decision the researcher must resolve before an ordinary quick search.

After Finder completes, report the number of included papers and papers to confirm, leading exclusion reasons, source failures or omissions, coverage level, journal-range preset, and stopping reason. Offer five independent next actions: expand sources or add seeds, narrow the evidence set, acquire full text, begin structured reading, or add citations to an existing manuscript. Run `handoff` only after the researcher separately approves named downstream stages. Do not call Reader, Citation, or Downloader merely because the original request mentions a summary.

Internally, these commands persist the confirmed scope using Search Protocol 1.2 and bind the selected terminology pack versions and hashes into execution identity. A terminology change invalidates earlier confirmation. Existing 1.0, 1.1, and 1.2 artifacts remain loadable, confirmable where previously allowed, and resumable. Treat internal filenames, schemas, IDs, hashes, and compiled queries as implementation details. The fixed low-temperature question set is available only through the explicit `legacy-low-temperature` compatibility mode. Legacy v0.2 quick `run --mode ... --query ...` remains a deprecated compatibility boundary through v0.4; use the search-plan lifecycle for new work.

## Keep Journal Review Independent

On first use, explain that the bundled 51-journal lithium-battery priority range is a generic, static starting point and recommend review. Offer four direct choices: quick topic review, full list, temporarily use the range for ranking, or import an existing list.

Load [references/workflows/journal-range-review.md](references/workflows/journal-range-review.md) for journal management. Use the implemented `finder.py journals init / status / add / set / import / review / preview / apply / export` lifecycle. It stores project configuration under the current project's `.lithium-battery-research/journals/` directory; do not expose that internal path unless the researcher asks for implementation details.

Do not run `apply` without the researcher's explicit approval after preview. A project profile is immutable once applied. New searches prefer an explicit profile supplied for that search, then the latest applied project profile, then the bundled flat default.

The review page is a standalone offline file. It must not use a server, network assets, local storage, cookies, credentials, or researcher identity. `prefer` affects ordering only. Journal range is not evidence strength, and `remove` under `ranking-only` does not guarantee that a journal's papers will be absent.

## Keep The Boundary

- Preserve `schema_version=2.0` and the decisions `include / exclude / human-review`.
- Call the researcher-facing artifact a paper list (论文清单). Reserve `ledger` for internal filenames, schemas, or explicit compatibility notes.
- Treat configured CAS zone labels as static candidates, not official current ranking or institutional verification.
- Use public metadata and user-supplied exports. Do not query CNKI or scrape access-controlled pages.
- Do not run full-text acquisition inside Finder. Hand approved included papers to Downloader separately.
- Do not store credentials, cookies, institutional sessions, or reviewer identity.
- Keep detailed methods, evidence, contributions, and limitations for Reader.
