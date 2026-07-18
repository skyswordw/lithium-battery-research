# Import And Screen

**Purpose:** Apply the Finder contract to user-supplied bibliographic exports.

1. Identify CSV, TSV, RIS, BibTeX, WoS, or Scopus inputs and bind every file to the search plan so later changes require reconfirmation.
2. Create concept groups when topic screening is requested. Without a topic boundary, retain topical uncertainty rather than inventing one.
3. Run `finder.py plan` with `workflow=import-and-screen` and the input paths.
4. Screen imports without network discovery by default. Add discovery only when explicitly requested and then apply the quick or systematic confirmation gate.
5. Normalize, merge, deduplicate, apply policy and quality gates, and preserve source-file provenance.
6. Validate the v2 paper list. Route malformed imports, DOI/title conflicts, and uncertain document types to 待确认论文.

Never store database credentials or account sessions with the imported records.
