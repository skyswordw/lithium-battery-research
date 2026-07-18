---
name: downloader
description: Acquire lawful open-access or user-authorized research full text after Finder, report auditable download statuses, and prepare successful PDFs for Reader. Use for DOI/title batches, user-supplied resource entries, manual browser handoff, or local PDF preparation. The external CDP backend is experimental and requires an explicit per-run gate. Never interact automatically with CAPTCHA, robot, Turnstile, slider, WAF, login, or identity challenges.
---

# Downloader

Use this Skill only after the user separately authorizes acquisition. Read [upstream-workflow.md](references/upstream-workflow.md) before every download or browser-handoff task.

## Configure A Runtime Entry

Do not use bundled organization presets. Accept only an HTTPS resource or database entry URL supplied by the user for the current environment:

```bash
python3 scripts/configure_school.py url "https://library.example/resources"
python3 scripts/configure_school.py show
python3 scripts/configure_school.py health
```

The historical script filename is retained for command compatibility. It writes only `~/.config/lit-dl/access.json`, rejects embedded credentials, and does not probe the URL.

## Gate The Experimental Backend

The upstream dependency named `web-access-main` has no confirmed authoritative repository, fixed commit, license, or reproducible installation instructions. Do not install it from search results or claim that the browser backend is generally available.

Use the CDP path only when the user already has a compatible local proxy, has authorized the browser task, and explicitly approves the experimental backend for this run:

```bash
node scripts/preflight.mjs --experimental-cdp
python3 scripts/finder_adapter.py \
  --finder-dir <finder-output-dir> \
  --out <download-output-dir> \
  --experimental-cdp
```

Without that gate, stop and offer a manual PDF handoff to Reader.

## Stop At Every Challenge

For every publisher and database:

- classify login, CAPTCHA, robot, Turnstile, slider, WAF, Cloudflare, verification, HTTP 202, and HTTP 403 states as user handoff;
- do not click, drag, solve, retry, or invoke a challenge handler;
- leave the challenged browser tab open and continue the batch with the next record;
- ask the user to complete any lawful action directly in the browser, then attach the PDF or pass its local path to Reader.

## Prepare Reader Input

Successful Finder batches write `download-mapping.csv` with exactly:

```text
record_id,doi,file_path,status
```

Prepare verified success rows for Reader:

```bash
python3 ../reader/scripts/reader.py prepare \
  --finder-dir <finder-output-dir> \
  --download-mapping <download-output-dir>/download-mapping.csv \
  --output-dir <reader-output-dir>
```

For manually obtained files, bypass Downloader import logic:

```bash
python3 ../reader/scripts/reader.py prepare \
  --pdf <manually-obtained.pdf> \
  --output-dir <reader-output-dir>
```

Repeat `--pdf` for multiple files.

## Boundaries

- Never read, export, or persist passwords, cookies, tokens, authorization headers, browser profiles, local storage, or identity answers.
- Never bypass paywalls or access controls.
- Never infer access entitlement from a handoff or failure status.
- Never describe fixture-only IEEE behavior as a verified real download.
- Preserve partial failures and canonical statuses without fabricating a successful file.
