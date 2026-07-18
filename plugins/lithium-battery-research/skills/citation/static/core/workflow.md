# Workflow

> Modified from the pinned `nature-citation` source by Lithium Battery Research
> Maintainers. Changes add the plugin's journal-scope workflow.

1. Split input at paragraphs and sentence boundaries; retain stable IDs.
2. Reduce each segment to its entity, relationship, outcome, context, and boundary.
3. Build a precise English concept query and one broader fallback query.
4. Search Crossref, then filter every record through the shared journal profile.
5. Check abstracts or full text before upgrading any metadata-only candidate.
6. Deduplicate selected references by DOI, then normalized title and journal.
7. Export ENW, RIS, or Zotero RDF and report unsupported or contradictory segments.

For more than 10 segments, process coherent sections separately and merge references by DOI. Do not hide partial API failures; keep valid results and report failed queries.
