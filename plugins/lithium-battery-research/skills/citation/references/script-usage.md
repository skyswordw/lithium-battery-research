# Script Usage

```bash
python3 scripts/citation.py [input] [options]
```

Input options:

- `--text TEXT` or `--text-file PATH`
- repeated `--claim TEXT` or `--claim-file PATH`
- repeated `--doi DOI` or `--doi-file PATH`

Scope and search options:

- `--journal-profile PATH`
- `--strict-only`
- `--from-year YEAR --to-year YEAR`
- `--rows N --per-segment N`
- `--mailto ADDRESS --max-retries N --sleep SECONDS`

Output options:

- `--outdir PATH`
- `--format enw|ris|zotero-rdf`
- `--output-file PATH`
- `--with-artifacts` writes `citation-map.json` and `citation-map.md`

Process 1-10 segments in one run. For longer text, split by manuscript section, run each section separately, and merge exports by DOI.
