# Quick Search

**Purpose:** Produce an initial map while exposing provisional scientific boundaries.

1. Convert the request into intake with `mode=quick` and `workflow=quick-search`. This is the default for find, understand, map, compare, and research-progress requests unless the researcher explicitly asks for a systematic/reproducible search or supplies database exports. Keep the original wording and reference date for relative ranges. Infer `research_purpose`, normally `orientation`, but show it as an editable draft field.
2. Build a dynamic Research Brief intake from the researcher's wording, including only boundary-changing `scope_questions`, then run `finder.py plan` before any endpoint access. Let the script validate the brief, select relevant terminology packs, render the visible scope draft, and compile internal queries. Use the script's plain-intake inference only as a conservative fallback.
3. Present the persisted draft, zero to five high-value scientific questions, assumptions, risks, exact dates, journal preset, source coverage, record limit, request-unit limit, and researcher-readable duration class. Hide compiled queries, identities, hashes, raw workflow/state values, source-tier names, and internal paths. Show the draft content directly; never mention or link its file or output directory. End with exactly two primary choices: "按当前默认范围快速摸底" and "先调整研究范围". Journal review remains an optional follow-up, not another prerequisite.
4. Use `finder.py revise` for selected answers or `finder.py confirm --choice defaults` when the researcher accepts every displayed default. Do not treat silence as consent.
5. Run Finder with the confirmed search scope. Use the `quick` source strategy, at most two queries, one page per discovery source, 100 records, and `broad-ranked` journal scope unless the researcher states otherwise.
6. Validate artifacts and report the inferred boundary, source limitations, 纳入论文, 待确认论文, journal scope, and stopping reason.
7. Offer the five independent choices in `output-contract.md`. Require a separate handoff confirmation for every chosen downstream stage.

Do not call a quick result exhaustive. Promote it to systematic only through a new explicit confirmation.
