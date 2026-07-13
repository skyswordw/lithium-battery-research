# Quick Search

**Purpose:** Produce an initial map while exposing provisional scientific boundaries.

1. Convert the request into intake with `mode=quick` and `workflow=quick-search`.
2. Supply at least the original question and one required concept group. Add optional concept groups for adjacent routes and exclusions for post-screening.
3. Run `finder.py plan`. Quick mode may be implicitly confirmed, but retain all assumptions and unresolved questions in the protocol.
4. Run Finder with the saved protocol. Use default T1 sources, one page, and both journal tiers unless the user states otherwise.
5. Validate artifacts and report the inferred boundary, source limitations, included papers, and human-review items.
6. Offer three next actions: refine the boundary, restrict study types, or acquire/read selected full texts.

Do not call a quick result exhaustive. Promote it to systematic only through a new explicit confirmation.
