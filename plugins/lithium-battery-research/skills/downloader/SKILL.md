---
name: downloader
description: Plan, authorize, acquire, and verify lawful full-text PDFs for papers in a Finder schema v2 ledger. Use when Codex needs to download declared open-access PDFs, try no-credential publisher PDFs on a user-confirmed institution network, classify login or access challenges, import researcher-supplied PDFs, or prepare validated full texts for Reader. Do not use to bypass access controls, retain credentials or sessions, discover papers, or interpret scientific claims.
---

# Downloader

Acquire full texts without changing Finder's screening decisions. Read [access-policy.md](references/access-policy.md) before retrieving files and [output-contract.md](references/output-contract.md) before handing results to another Skill.

## Plan Before Access

Run from this Skill directory:

```bash
python3 scripts/downloader.py plan \
  --finder-dir <finder-output-dir> \
  --output-dir <downloader-output-dir>
```

The Finder handoff must contain `workflow-consent.json` approving `downloader` and matching the ledger hash. `plan` is offline: it creates schema 1.1 artifacts but makes no network requests. Use `--ledger`, optional `--download-queue`, and `--workflow-consent` when files are stored separately.

## Authorize One Retrieval Mode

For ordinary OA retrieval:

```bash
python3 scripts/downloader.py authorize \
  --output-dir <downloader-output-dir> \
  --access-mode oa-only
```

If institution-network access may be available, ask once:

> This task may be running on an institution network. May I try standard publisher PDF paths available through the current network? I will not use or save accounts, cookies, tokens, or authentication headers, and I will not bypass access challenges.

After an affirmative answer, authorize `institution-network-direct`. Authorization is task-local and bound to the Finder ledger, queue, workflow consent, and planned artifacts. Any change invalidates it.

Run only after authorization:

```bash
python3 scripts/downloader.py run --output-dir <downloader-output-dir>
```

Downloader first validates an existing Finder PDF, then declared OA URLs, then authorized standard publisher paths. It accepts a network response only when HTTP, media type, PDF signature, size, and DOI or title identity pass. Do not invoke Reader automatically after acquisition; offer it as a separate next step.

## Complete Manual Tasks

Use `02-manual-queue.csv` for interactive login, access challenge, entitlement-unknown, transport failure, screening, or identity tasks. Never automate a CAPTCHA or WAF, add cookies or credentials, infer that an institution lacks a subscription, or treat HTML as PDF.

After a researcher lawfully obtains a file, import it with a stable mapping hint:

```bash
python3 scripts/downloader.py import-pdf \
  --output-dir <downloader-output-dir> \
  --pdf <downloaded.pdf> \
  --record-id <finder-record-id>
```

Use `--doi` or `--title` instead of `--record-id` when appropriate. With no hint, import succeeds only if the PDF uniquely matches one ledger row by DOI or title. An identity conflict or unclear match remains `needs-human-review`, never `acquired`.

## Validate And Handoff

```bash
python3 scripts/downloader.py validate --output-dir <downloader-output-dir> --completion
```

Return the validated `01-download-ledger.csv`, unresolved `02-manual-queue.csv`, and `papers/` directory. State how many files are DOI-verified, title-verified, unresolved, manual, or failed. Do not claim that a valid PDF supports a scientific finding; hand scientific reading to Reader.

## Quality Gates

- Keep Finder input files read-only and preserve every `record_id`.
- Require an approved Finder handoff and task authorization before network access.
- Acquire only included papers through OA, confirmed institution-network direct, or researcher-supplied routes.
- Send only `Accept` and `User-Agent`; never add cookies, tokens, authorization, or accounts.
- Reject credential-bearing, sensitive-query, non-public, and non-HTTP(S) URLs at every redirect.
- Stop at login, CAPTCHA, WAF, or anti-automation responses and create an auditable task.
- Mark valid but identity-unclear files for human review.
- Record access classification, HTTP status, media type, reason code, SHA-256, byte size, method, safe source URL, and timestamps.
- Never save credentials, cookies, browser state, or hidden access tokens.
