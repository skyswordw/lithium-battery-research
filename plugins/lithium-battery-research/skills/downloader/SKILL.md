---
name: downloader
description: Plan, acquire, and verify lawful full-text PDFs for papers in a Finder schema v2 ledger. Use when Codex needs to download explicitly open-access PDFs from trusted public metadata, route IEEE or ScienceDirect-style strict sites to the built-in Browser, import researcher- or browser-obtained PDFs, batch metadata preparation with gpt-5.6-luna, or prepare validated full texts for Reader. Do not use to bypass access controls, retain credentials or browser state, discover papers, or interpret scientific claims.
---

# Downloader

Acquire full texts without changing Finder screening decisions. Read [access-policy.md](references/access-policy.md) before retrieval and [output-contract.md](references/output-contract.md) before handoff. Treat [strict-sites.json](references/strict-sites.json) as the only strict-site routing source.

## Plan Offline

```bash
python3 scripts/downloader.py plan \
  --finder-dir <finder-output-dir> \
  --output-dir <downloader-output-dir>
```

Require a matching Finder `workflow-consent.json`. `plan` makes no network requests. It creates Browser tasks immediately for configured strict sites and writes `04-delegation-plan.json` only when at least 10 included records qualify for batching.

For 10 or more records, delegate only the batches listed in that plan to `gpt-5.6-luna`, with no more than two concurrent batches. Let Luna normalize metadata, organize OA-source results, classify strict sites, prepare Browser tasks, check ledgers, and scan privacy. Keep byte downloads, user authorization, Browser control, challenge decisions, identity conflicts, and final acceptance in the main agent. Do not delegate a single paper.

## Authorize OA Retrieval

Explain the request scale and ask before network access. Then run:

```bash
python3 scripts/downloader.py authorize \
  --output-dir <downloader-output-dir> \
  --access-mode oa-only

python3 scripts/downloader.py run --output-dir <downloader-output-dir>
```

Downloader may query Unpaywall when `UNPAYWALL_EMAIL` is configured, OpenAlex, Europe PMC/PMC, and arXiv, then request only trusted OA candidates or Finder-confirmed public URLs. It must accept a response only when HTTP 2xx, `application/pdf`, PDF signature, size, DOI or title identity, and SHA-256 all pass.

`institution-network-direct` remains a deprecated schema 1.1 compatibility value. In v0.3.2 it behaves as OA-only and never authorizes strict-site CLI probing.

## Use Browser For Strict Sites

For each `browser-required` task:

1. Ask the user to authorize use of the current Codex Browser session.
2. Open the sanitized article URL in the built-in Browser and wait for normal JavaScript rendering.
3. Inspect rendered `citation_title`, `citation_doi`, and `citation_pdf_url`, then use a visible `View PDF` or `Download PDF` action.
4. Do not type credentials, export cookies, tokens, authorization headers, localStorage, or authentication URLs.
5. Pause for user handling at CAPTCHA, WAF, Turnstile, or slider challenges. Do not automate or bypass them.
6. Import a successfully downloaded file:

```bash
python3 scripts/downloader.py import-pdf \
  --output-dir <downloader-output-dir> \
  --pdf <downloaded.pdf> \
  --record-id <finder-record-id> \
  --method browser-assisted-manual
```

Use `manual-import` for a researcher-supplied file. With no mapping hint, import only when the PDF uniquely matches one row by DOI or title. Never label a Browser download as OA automation.

## Validate And Handoff

```bash
python3 scripts/downloader.py validate --output-dir <downloader-output-dir> --completion
```

Return the download ledger, unresolved Browser/manual queue, and `papers/`. State counts for DOI-verified, title-verified, unresolved, manual, and failed records. Offer Reader as a separate, explicitly confirmed next step.

## Quality Gates

- Keep Finder inputs read-only and preserve every `record_id`.
- Require Finder handoff consent and task-local authorization before OA network access.
- Never send CLI requests to configured strict sites, including through redirects.
- Reject credential-bearing, sensitive-query, private-address, and non-HTTP(S) URLs.
- Never save HTML, login pages, challenges, identity-mismatched PDFs, credentials, sessions, or Browser state in `papers/`.
- Do not infer subscription or entitlement from a failed OA or Browser route.
