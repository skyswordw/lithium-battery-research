---
name: downloader
description: Acquire and verify lawful full-text PDFs for papers in a Finder schema v2 ledger. Use when Codex needs to download declared open-access PDFs, turn institution-authorized or access-controlled records into auditable manual tasks, import PDFs obtained by a researcher, verify PDF signature, size, DOI or title identity, or prepare a validated full-text workspace for Reader. Do not use to bypass access controls, retain credentials or sessions, discover papers, or interpret scientific claims.
---

# Downloader

Acquire full texts without changing Finder's screening decisions. Read [access-policy.md](references/access-policy.md) before retrieving files and [output-contract.md](references/output-contract.md) before handing results to another Skill.

## Create A Download Workspace

Run from this Skill directory:

```bash
python3 scripts/downloader.py run \
  --finder-dir <finder-output-dir> \
  --output-dir <downloader-output-dir>
```

Use `--ledger` and optional `--download-queue` instead when the Finder files are stored separately. Downloader accepts Finder ledger schema `2.0`; resolve unsupported versions in Finder before acquisition.

The script automatically requests only records marked `include` with an OA state and an HTTP(S) PDF URL. It validates the PDF signature, plausible size, and DOI or title mapping. It copies an already available Finder PDF after applying the same checks.

## Complete Manual Tasks

Use `02-manual-queue.csv` for records that require an authorized interactive session, access-control handling, screening resolution, or identity confirmation. Never automate an access challenge, add cookies or credentials to this workspace, or treat an HTML response as a PDF.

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
python3 scripts/downloader.py validate --output-dir <downloader-output-dir>
```

Return the validated `01-download-ledger.csv`, unresolved `02-manual-queue.csv`, and `papers/` directory. State how many files are DOI-verified, title-verified, unresolved, manual, or failed. Do not claim that a valid PDF supports a scientific finding; hand scientific reading to Reader.

## Quality Gates

- Keep Finder input files read-only and preserve every `record_id`.
- Acquire only included papers through declared OA URLs or researcher-supplied files.
- Keep access-control and institution-authorized routes as auditable human tasks.
- Reject credential-bearing and non-HTTP(S) URLs.
- Mark valid but identity-unclear files for human review.
- Record SHA-256, byte size, acquisition method, source URL, timestamps, and failure reason.
- Never save credentials, cookies, browser state, or hidden access tokens.
