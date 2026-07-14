# Quick Search

**Purpose:** Produce an initial map while exposing provisional scientific boundaries.

1. Convert the request into intake with `mode=quick` and `workflow=quick-search`. Keep the original wording and reference date for relative ranges.
2. Run `finder.py plan` before any endpoint access. Let the script infer a visible scope draft and compile queries.
3. Present the draft, one to five high-value questions, assumptions, risks, record limit, request estimate, and duration class. Offer "accept defaults for a quick orientation" and "revise the research boundary."
4. Use `finder.py revise` for selected answers or `finder.py confirm --choice defaults` when the researcher accepts every displayed default. Do not treat silence as consent.
5. Run Finder with the confirmed protocol. Use default T1 sources, at most two queries, one page per source, 100 records, and both journal tiers unless the user states otherwise.
6. Validate artifacts and report the inferred boundary, source limitations, included papers, and human-review items.
7. Offer three next actions: continue recall checks, acquire selected full texts, or begin full-paper reading. Require a separate handoff confirmation for the chosen stages.

Do not call a quick result exhaustive. Promote it to systematic only through a new explicit confirmation.
