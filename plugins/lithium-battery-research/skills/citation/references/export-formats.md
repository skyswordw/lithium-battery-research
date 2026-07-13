# Export Formats

Use one format unless the user requests several:

- `enw`: EndNote tagged text, saved as `.enw`.
- `ris`: interoperable RIS, saved as `.ris`.
- `zotero-rdf`: Zotero RDF/XML, saved as `.rdf`.

For RIS, use `TY`, `TI`, repeated `AU`, `T2`/`JO`, `PY`, `VL`, `IS`, `SP`, `EP`, `DO`, `UR`, and `SN` only when present; terminate with `ER`. EndNote tagged output uses the equivalent `%0`, `%T`, `%A`, `%J`, `%D`, `%V`, `%N`, `%P`, `%R`, `%U`, and `%@` fields.

Do not invent missing metadata. Keep the `metadata-only candidate` note until evidence has been reviewed. Zotero RDF must emit one article node per DOI/title key and deduplicated journal container nodes.
