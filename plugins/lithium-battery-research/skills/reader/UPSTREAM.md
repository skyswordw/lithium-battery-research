# Pinned Nature Reader Material

The tree at:

```text
references/upstream/nature-skills-3f03388dc4c183ec0acc92176fcbf3f9b504041e/
```

preserves the runtime workflow and reference material used from Nature Skills commit `3f03388dc4c183ec0acc92176fcbf3f9b504041e`. Files are copied byte-for-byte from:

- `skills/nature-reader/`: router, manifest, core workflow, source-format fragments, and deep references;
- `skills/_shared/core/terminology-ledger.md`: the shared terminology material loaded by that router.

The upstream tree is reference-only. Lithium-specific routing lives in `manifest.yaml`; the single executable backend remains `scripts/reader.py`. Do not edit pinned files in place. To update them, create a new commit-named tree and regenerate its deterministic hash manifest after reviewing upstream changes.

Audit the pinned bytes from the Reader directory with:

```bash
cd references/upstream/nature-skills-3f03388dc4c183ec0acc92176fcbf3f9b504041e
sha256sum -c HASHES.sha256
```

OCR execution and figure extraction are intentionally not vendored. The preserved material defines routing, draft semantics, placement, and review gates; the actual PDF/OCR tooling remains external.
