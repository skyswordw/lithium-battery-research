# Quick Search

**Purpose:** Produce an initial map while exposing provisional scientific boundaries.

1. Convert the request into intake with `mode=quick` and `workflow=quick-search`. Keep the original wording and reference date for relative ranges. Infer `research_purpose`, normally `orientation`, but show it as an editable draft field.
2. Run `finder.py plan` before any endpoint access. Let the script validate Research Brief 1.0, select relevant terminology packs, infer a visible scope draft, and compile internal queries.
3. Present the draft, zero to five high-value scientific questions, assumptions, risks, exact dates, journal preset, source coverage, record limit, request estimate, and duration class. Hide compiled queries, identities, hashes, source-tier names, and internal paths. Offer "accept defaults for a quick orientation" and "revise the research boundary."
4. Use `finder.py revise` for selected answers or `finder.py confirm --choice defaults` when the researcher accepts every displayed default. Do not treat silence as consent.
5. Run Finder with the confirmed search scope. Use the `quick` source strategy, at most two queries, one page per discovery source, 100 records, and `broad-ranked` journal scope unless the researcher states otherwise.
6. Validate artifacts and report the inferred boundary, source limitations, 纳入论文, 待确认论文, journal scope, and stopping reason.
7. Offer the five independent choices in `output-contract.md`. Require a separate handoff confirmation for every chosen downstream stage.

Do not call a quick result exhaustive. Promote it to systematic only through a new explicit confirmation.
