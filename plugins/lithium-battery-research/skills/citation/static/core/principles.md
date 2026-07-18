# Core Principles

> Modified from the pinned `nature-citation` source by Lithium Battery Research
> Maintainers. Changes add the plugin's journal-scope policy.

- Segment manuscript text into stable claim units before searching.
- Search active journals from `../../shared/journal-pool.csv`; use both tiers by default and `strict` only on explicit request.
- Prefer Crossref and DOI metadata for discovery and bibliographic fields.
- Use publisher abstracts or full text to judge support. Metadata alone is only a candidate.
- Prefer a few directly relevant citations over many topic-adjacent records.
- Preserve disagreements, corrections, retractions, and missing fields as review issues.
- Export one requested format without fabricating bibliographic data.

Support labels are `strong support`, `partial support`, `background support`, `contradictory/limiting`, and `metadata-only candidate`. Choose the weakest defensible label.
