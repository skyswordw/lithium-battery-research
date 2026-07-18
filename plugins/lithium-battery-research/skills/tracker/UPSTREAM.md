# Upstream

- Repository: https://github.com/Yuan1z0825/nature-skills
- Reviewed subdirectory: `skills/nature-literature-pipeline`
- Pinned commit: `3f03388dc4c183ec0acc92176fcbf3f9b504041e`
- Commit date: 2026-07-15

This Tracker is not a copy or installation of `nature-literature-pipeline`. The pinned subdirectory was reviewed read-only, and its neutral workflow ideas were independently implemented inside the existing `tracker` Skill and its single `tracker.py` state engine.

## Provenance And License Boundary

The upstream repository root at the pinned commit contains Apache License 2.0 text. Individual upstream Markdown frontmatter, including `SKILL.md` and the generic template, says `license: MIT`, but the reviewed subdirectory contains no separate license file or other metadata that resolves how that per-file declaration relates to the repository-root license. This is ambiguous metadata, not a verified standalone MIT license grant for the subdirectory.

No upstream file is redistributed byte-for-byte here. The root Apache-2.0 license of this repository is the distribution boundary for the locally authored Tracker files. This document records provenance without claiming an unverified upstream per-file license.

## Exact Local Adaptation

The following generalizable ideas were absorbed:

- a persistent monitoring profile and candidate-to-digest flow;
- explicit metadata-only, abstract-only, and full-text-available depth labels;
- research cards with relevance, methods, supported results, limitations, and next actions;
- fixed dimension caps, total recalculation, and post-run calibration guidance;
- schedule creation followed by visibility and manual-run verification;
- local raw-only archival that does not modify curated knowledge bases.

The local implementation deliberately differs as follows:

- It keeps the existing Finder boundary, tracker directory, schema-v1 state, atomic writes, and `00`-`05` files, adding only `index.md` and a profile identity.
- It uses five lithium-battery research dimensions capped at 40/20/15/15/10. Journal tier is excluded from scoring and evidence strength.
- It emits Chinese researcher-facing cards without exposing internal protocol, profile digest, or state terminology.
- It does not include or call upstream-specific agent runtimes, external messaging platforms, private note systems, non-public literature sources, private paths, named teams, or topic-specific examples.
- It does not automatically create a scheduler, invoke Reader or Downloader, send messages, or promote raw output into a curated archive.

## Review Method

For a future audit, compare the pinned commit's `SKILL.md`, `README.md`, `references/scoring-system.md`, `references/push-format.md`, `references/cron-setup.md`, `references/note-template.md`, and `templates/literature-push-template.md`. Reassess both the conceptual differences and license metadata before changing this provenance record.
