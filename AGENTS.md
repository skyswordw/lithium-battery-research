# Repository Guidelines

## Scope

This repository publishes the `lithium-battery-research` Codex marketplace and plugin. Keep it neutral, reusable, and safe for public delivery.

- `.agents/plugins/marketplace.json` exposes the public marketplace.
- `plugins/lithium-battery-research/` contains the plugin, shared profiles, Skills, and tests.
- `scripts/` contains dependency-light release validation.

Do not add client notes, faculty profiles, private paper lists, credentials, cookies, institutional login details, internal paths, or deployment records.

## Skills

The active Skills are `finder`, `citation`, `downloader`, `reader`, and `tracker`. New Skills should use short lowercase kebab-case names because the plugin provides the namespace.

Keep discovery and screening in Finder, evidence interpretation in Reader, citation mapping in Citation, and incremental state in Tracker. Publisher-specific institutional downloading should be a separate Skill and must stop for CAPTCHA or anti-automation challenges.

## Policy

- Treat bundled CAS major-zone labels as candidate configuration, not official institutional verification.
- Exclude historical CAS warning-list matches before other filters.
- Include Research Articles by default and exclude Review, Perspective, Editorial, and Conference Paper records.
- Download lawful OA files automatically. Institution-network direct retrieval is also allowed only after task-local user confirmation, without credentials, cookies, tokens, authentication headers, CAPTCHA bypass, or anti-automation circumvention.
- Preserve source provenance, partial failures, uncertainty, and human-review items.

## Validation

Run the complete public suite before every release:

```bash
./scripts/test.sh
```

When the Codex system plugin validator is available, also run:

```bash
uv run --with pyyaml python \
  "${CODEX_HOME:-$HOME/.codex}/skills/.system/plugin-creator/scripts/validate_plugin.py" \
  plugins/lithium-battery-research
```

Do not commit `__pycache__`, local outputs, downloaded papers, credentials, or test sessions. Public releases use stable semantic versions such as `0.1.0`; local cachebuster suffixes do not belong in tagged releases.

## Changes

Keep edits scoped and add focused tests for behavioral changes. Preserve Apache-2.0 attribution for the adapted Citation Skill in `THIRD_PARTY_NOTICES.md` and `licenses/Apache-2.0.txt`.

Use patch releases by default for Skills and the plugin. Unless the user explicitly approves a larger version change, increment only the third component, for example `0.4.1` to `0.4.2`. Explain compatibility or release-semantics reasons and obtain approval before using a minor or major bump.
