# Upstream

- Repository: https://github.com/Yuan1z0825/nature-skills
- Subdirectory: `skills/nature-downloader`
- Commit: `22cff091926dddd2ca54bde7d7693aba92c2c7e9`
- Commit date: 2026-07-15
- Upstream license: MIT; retained in `LICENSE`
- Local plugin version: `0.4.6`

The pinned commit was the upstream `main` HEAD when the adaptation was prepared. This plugin intentionally diverges from the pinned operating policy to satisfy its public privacy and anti-automation boundaries.

## External CDP Dependency

The imported scripts refer to an external runtime named `web-access-main`. A GitHub repository and code search on 2026-07-18 found copies and references to the name but no authoritative standalone source tied to the upstream project. The upstream subdirectory does not vendor it or identify a repository, fixed commit, license, or reproducible installation command.

The CDP backend is therefore experimental. The plugin does not install that dependency, does not recommend a search result as its source, and requires `--experimental-cdp` after the user manually reviews an already available compatible proxy. Preflight reports the unresolved provenance rather than treating a reachable port as source verification.

## Exhaustive Local Differences

Relative to the pinned `skills/nature-downloader` tree:

- `SKILL.md`, `README.md`, `README_EN.md`, `manifest.yaml`, and `agents/openai.yaml` describe the v0.4.6 privacy, challenge-handoff, Reader, and experimental-backend policy.
- `references/upstream-workflow.md` is a safe local operating workflow, not the byte-identical upstream router. It removes automatic challenge interaction and organization preset instructions.
- `data/schools.yaml`, `data/school.schema.json`, and `src/schools_loader.py` are removed. `data/access.schema.json`, `src/config.py`, `src/wizard.py`, `src/validators.py`, `src/health_check.py`, and `scripts/configure_school.py` accept only a user-supplied HTTPS resource entry at runtime, make no configuration-time network request, and write owner-only `access.json`. The historical script filename is retained for command compatibility.
- `scripts/lib/school-config.mjs` reads the neutral runtime `access.json`; `requirements.txt` no longer includes PyYAML.
- `scripts/lib/anti-bot.mjs` is removed. `scripts/batch_download.mjs`, `scripts/lib/cnki.mjs`, `scripts/lib/status-codes.mjs`, and `scripts/lib/handoff-policy.mjs` classify every login, CAPTCHA, robot, Turnstile, slider, WAF, Cloudflare, HTTP 202, and HTTP 403 state as user handoff without clicking, dragging, solving, or retrying. Handoff tabs remain open.
- `scripts/batch_download.mjs`, `scripts/finder_adapter.py`, and `scripts/preflight.mjs` require the explicit `--experimental-cdp` manual gate. Preflight records that the external backend source, commit, license, and installation instructions are unresolved.
- `scripts/lib/ieee.mjs` and `scripts/lib/handoff-policy.mjs` retain focused IEEE and ScienceDirect routing, but the no-interaction rule now applies to every host.
- `scripts/finder_adapter.py` remains the Finder include-to-mapping adapter. `scripts/preflight.mjs`, `tests/fixtures/ieee-9211407.json`, `tests/python/test_finder_adapter.py`, `tests/unit/ieee.test.mjs`, and `tests/unit/handoff-policy.test.mjs` remain local additions.
- `tests/python/test_config_wizard.py`, `tests/unit/school-config.test.mjs`, and `tests/unit/status-codes.test.mjs` enforce runtime-only configuration and manual challenge handoff.
- `docs/superpowers/plans/2026-06-21-nature-downloader-merge.md` and `examples/carsi-retry-template.tsv` are removed. `examples/publisher-verification-template.tsv` records manual handoff without an automatic attempt.
- Organization-specific comments and temporary browser variable names are neutralized in `scripts/lib/cdp-utils.mjs`, `scripts/lib/pdf-utils.mjs`, and `scripts/browser_pdf_downloader.mjs`.
- The Reader mapping contract and release validation remain outside this directory.

All files not listed above remain byte-for-byte identical to the pinned upstream subdirectory, including the retained MIT `LICENSE`.

## Sync Method

1. Fetch the desired upstream commit and compare its `skills/nature-downloader` tree with this directory.
2. Preserve the MIT license and review every upstream change before copying bytes.
3. Reapply every local difference listed above. Never restore organization presets or automatic challenge interaction.
4. Reconfirm the external CDP provenance independently; do not remove the experimental gate unless repository, commit, license, install procedure, and real-browser acceptance are all verified.
5. Run all Node and Python Downloader tests, syntax checks, privacy scans, and plugin release validation.
6. Update the pinned commit and this exhaustive difference list only after the sync passes.
