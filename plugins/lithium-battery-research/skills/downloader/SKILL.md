---
name: downloader
description: Download lawful open-access or institution-authorized research full text by reusing the user's Chrome session through the bundled Nature Downloader. Use after Finder has produced included papers, when downloading DOI/title lists, configuring a school library route, handling Nature Downloader status results, or preparing successful PDFs for Reader. Requires Node.js 22+, Python 3, Chrome remote debugging, and the external web-access-main CDP proxy.
---

# Downloader

Use the bundled adaptation of `nature-downloader` as the only download backend. Read [UPSTREAM.md](UPSTREAM.md) when maintaining or syncing the implementation. Read [README.md](README.md) only when configuring school/library access or using the upstream workflows directly.

Do not add a second downloader, a separate acquisition ledger, or another PDF identity/checksum layer. Keep Nature Downloader's own PDF signature, HTML-response, and size checks. Let Reader report files that later prove unreadable or anomalous.

## Preflight

Run from this Skill directory:

```bash
node scripts/preflight.mjs
```

Inspect Node.js 22+, Python 3, Chrome remote debugging, `web-access-main/scripts/check-deps.mjs`, and the default CDP proxy at `http://127.0.0.1:3456`. `web-access-main` is an upstream external runtime dependency and is not bundled here. Set `WEB_ACCESS_MAIN` to its root when it is installed outside the usual `.codex/skills`, `.agents/skills`, or `.claude/skills` locations.

Treat preflight as an advisory visibility check. It is not called by the Finder adapter or upstream download CLI and does not change their execution semantics. A nonzero result on this development Mac is expected while the external runtime is absent and does not fail offline development acceptance. Before real Chrome validation, obtain and start `web-access-main` according to its own confirmed documentation. Do not invent its repository, version, license, or installation command, install it automatically, or change global Codex configuration.

## Download Finder Includes

Convert Finder's `02-paper-ledger.csv` and invoke the bundled Nature Downloader:

```bash
python3 scripts/finder_adapter.py \
  --finder-dir <finder-output-dir> \
  --out <download-output-dir>
```

The adapter reads only `decision=include`, passes DOI records to `batch_download.mjs --dois`, and uses the upstream exact-title path for DOI-less records. Add `--open-access` to restrict DOI-less title lookup to the upstream OA title route. Add `--si` only when supporting information was requested.

The output is the upstream PDF directory plus:

```text
download-mapping.csv
```

with exactly:

```text
record_id,doi,file_path,status
```

Keep upstream status values unchanged. A missing Chrome/CDP session becomes `failed_after_retry` in the mapping rather than an adapter crash.

## Direct Nature Downloader Use

Use the upstream CLI when Finder input is not involved:

```bash
node scripts/batch_download.mjs \
  --dois "10.x/a,10.y/b" \
  --out <download-output-dir>

node scripts/batch_download.mjs \
  --title "<exact title>" \
  --open-access \
  --out <download-output-dir>
```

Use `scripts/configure_school.py` and [README.md](README.md) for authorized school/library setup. Reuse only the user's active, authorized Chrome session. Do not read or export cookies, passwords, tokens, Authorization headers, local storage, or browser profiles. Do not bypass paywalls.

Challenge handling and status transitions belong to the bundled Nature Downloader. Do not add another challenge state machine. Never ask for credentials; follow upstream user-handoff statuses when interaction is required.

## IEEE Route

Treat `10.1109/*` as IEEE. The local IEEE helper only identifies the route, normalizes an optional Article ID target, and filters `citation_pdf_url` or visible IEEE PDF candidates from the CDP-rendered page. It then uses the upstream authenticated fetch and PDF writer. Do not implement a separate Chrome/CDP stack or direct credential/session access.

## Hand Off To Reader

Prepare Reader with the Finder ledger and minimal mapping:

```bash
python3 ../reader/scripts/reader.py prepare \
  --finder-dir <finder-output-dir> \
  --download-mapping <download-output-dir>/download-mapping.csv \
  --output-dir <reader-output-dir>
```

Reader consumes only mapping rows whose Nature Downloader status is successful and whose `file_path` is present. It performs its normal readability check when preparing or validating the reading workspace.
