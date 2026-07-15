# Upstream

- Repository: https://github.com/Yuan1z0825/nature-skills
- Subdirectory: `skills/nature-downloader`
- Commit: `22cff091926dddd2ca54bde7d7693aba92c2c7e9`
- Commit date: 2026-07-15
- Upstream license: MIT; retained in `LICENSE`

The pinned commit was also the upstream `main` HEAD when this adaptation was prepared on 2026-07-15.

## Local Changes

The following list is exhaustive for the pinned import.

### Inside `skills/downloader`

- `SKILL.md`: rename the Skill to `downloader` and use a thin Router for the lithium-battery Finder-to-Reader adapters and maintenance boundaries.
- `references/upstream-workflow.md`: preserve the pinned upstream `SKILL.md` byte-for-byte, including its complete 587-line operating protocol. Its SHA-256 is `130da3fa15ba45fc1524d659af1fd84e89aa2b5132d3aff15a86cc86c283d12e`. `README.md` and `README_EN.md` remain the shorter upstream overviews and are not substitutes for this workflow.
- `agents/openai.yaml` and `manifest.yaml`: use the local Skill name, UI text, plugin-aligned version `0.4.3`, and explicit loading conditions for the complete upstream workflow and strict-publisher handoff policy.
- `scripts/finder_adapter.py`: read Finder `02-paper-ledger.csv`, process only included records, invoke the upstream DOI/title CLI, and write `download-mapping.csv` with `record_id,doi,file_path,status`. The local adapter defaults to five records per batch, derives a bounded process timeout instead of waiting 30 minutes for every invocation, and prints a manual-download prompt when the minimal mapping contains upstream handoff statuses.
- `scripts/preflight.mjs`: provide an advisory visibility check for Node, Python, the external `web-access-main/scripts/check-deps.mjs`, and the CDP proxy. It is not invoked by the adapter or upstream CLI, does not install anything, and does not change upstream execution semantics.
- `scripts/lib/ieee.mjs`: identify `10.1109` DOI routes and filter IEEE PDF candidates found in a rendered page.
- `scripts/lib/handoff-policy.mjs`: centralize the approved 15-second page-decision window for IEEE and ScienceDirect, map HTTP 202/403 and challenge outcomes to existing upstream statuses, and identify handoff tabs that must remain open. It does not change the separate upstream PDF byte-transfer timeout.
- `scripts/batch_download.mjs`: add only the imports and small call sites needed to use `scripts/lib/ieee.mjs` and `scripts/lib/handoff-policy.mjs`; strict publishers skip the upstream multi-strategy automatic verification handler, preserve the browser tab for manual handoff, and let the batch continue. All other routes retain upstream Chrome/CDP, authenticated fetch, PDF writing, status, and challenge behavior.
- `tests/python/test_finder_adapter.py`: cover the Finder adapter, bounded batch defaults, and normal missing-browser failure mapping.
- `tests/fixtures/ieee-9211407.json` and `tests/unit/ieee.test.mjs`: cover the approved IEEE DOI, Article ID, target URL, and offline candidate discovery fixture.
- `tests/unit/handoff-policy.test.mjs`: cover centralized strict-publisher routing, decision deadlines, status reuse, no automatic challenge interaction, open-tab handoff, and continuation to the next paper.
- `UPSTREAM.md`: record this provenance and synchronization contract.

All other files under `skills/downloader`, including `LICENSE`, are byte-for-byte identical to the pinned upstream commit.

### Outside `skills/downloader`

- `skills/reader/SKILL.md`, `skills/reader/scripts/reader.py`, and `skills/reader/tests/test_reader.py`: accept the minimal mapping by `record_id`, consume only Nature Downloader PDF success statuses, and verify that a manually downloaded file can enter through repeated `--pdf <path>` arguments.
- `.codex-plugin/plugin.json`, root `README.md`, `THIRD_PARTY_NOTICES.md`, `scripts/test.sh`, and `scripts/validate_release.py`: describe, test, attribute, and validate the plugin integration. Release validation also pins the byte-for-byte upstream workflow reference.
- `skills/finder/manifest.yaml`, `skills/finder/scripts/finder.py`, and Finder tests: integrate the plugin-level Finder contract. Finder's independent v0.4.2 journal-scope and source-policy changes are not part of, and do not modify, the Nature Downloader adaptation.
- `docs/upstream-capability-audit.md`: record a non-implementing Citation/Finder/Reader capability audit and follow-up order.
- Remove the previous Downloader implementation, references, fixtures, tests, and v0.3.2 Downloader eval pack. No compatibility or migration layer is retained.

`web-access-main` is an external runtime dependency of the upstream Nature Downloader. It is not present in the upstream `nature-downloader` subdirectory and is not vendored by this plugin. Its repository, version, license, and installation commands remain unspecified until an authoritative source is confirmed. Real Chrome validation requires installing and starting it according to its own documentation; its absence does not fail offline development acceptance.

No second backend, legacy Downloader workspace compatibility, acquisition ledger, manual queue, or additional PDF verification layer is retained.

## Sync Method

1. Fetch the desired `nature-skills` commit and compare `skills/nature-downloader` with this directory.
2. Replace upstream-owned files from that subdirectory without normalizing whitespace or line endings, and retain its MIT `LICENSE` unchanged.
3. Copy upstream `SKILL.md` unchanged to `references/upstream-workflow.md`, verify its pinned hash, and then reapply only the local files and focused hooks listed above. Keep the IEEE hook small and continue using upstream CDP and PDF helpers.
4. Review upstream status-code and CLI changes before updating `finder_adapter.py` or Reader's accepted success statuses.
5. Compare every file against the pinned subdirectory and confirm that the exhaustive difference list above still matches.
6. Run the upstream Node/Python tests, adapter tests, Reader tests, syntax checks, and plugin release validation.
7. Update the pinned commit and local-change list in this file only after the sync passes.
