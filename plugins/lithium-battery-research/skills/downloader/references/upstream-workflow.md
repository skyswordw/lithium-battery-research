# Safe Acquisition Workflow

This file replaces the pinned upstream operating text because that text instructed automatic interaction with anti-automation challenges and bundled organization-specific access presets. The implementation remains derived from the MIT-licensed Nature Downloader at the commit recorded in `../UPSTREAM.md`.

## 1. Confirm Scope

Before acquisition, confirm the named records, target directory, allowed access route, supplementary-file choice, and whether the user explicitly enables the experimental CDP backend for this run. Search confirmation does not authorize acquisition. Do not start Reader or Citation automatically.

## 2. Use Only Runtime Configuration

The plugin distributes no organization presets, login domains, federation entries, or subscription lists. The user may provide a lawful HTTPS resource entry at runtime:

```bash
python3 scripts/configure_school.py infer "https://library.example/resources"
python3 scripts/configure_school.py url "https://library.example/resources"
python3 scripts/configure_school.py show
python3 scripts/configure_school.py health
```

The helper rejects non-HTTPS URLs and embedded credentials, stores the URL in `~/.config/lit-dl/access.json` with owner-only permissions, makes no request while validating configuration, and derives no organization identity or authentication endpoint.

Do not ask the user to paste session-bearing URLs, tokens, cookies, passwords, one-time codes, or identity answers.

## 3. Treat CDP As Experimental

No authoritative public source has been confirmed for the external proxy expected by the imported Node scripts. Its repository, fixed commit, license, and installation procedure are unknown. Do not install a similarly named project from search results or claim this backend is ready for general use.

Require a compatible proxy already controlled by the user and require `--experimental-cdp` on preflight, direct batch runs, and Finder adapter runs:

```bash
node scripts/preflight.mjs --experimental-cdp --proxy http://127.0.0.1:3456
```

A reachable proxy proves only protocol compatibility, not source trust or publication readiness.

## 4. Run An Approved Batch

```bash
python3 scripts/finder_adapter.py \
  --finder-dir <finder-output-dir> \
  --out <download-output-dir> \
  --experimental-cdp
```

```bash
node scripts/batch_download.mjs \
  --dois <doi-1>,<doi-2> \
  --out <download-output-dir> \
  --experimental-cdp
```

Use `--si` only when supplementary files were requested. Do not silently broaden the record set.

## 5. Stop At Challenges

Every login, CAPTCHA, robot check, Turnstile, slider, WAF, Cloudflare page, security verification, HTTP 202, or HTTP 403 is a manual handoff for every host.

On detection:

1. Do not click, type, drag, solve, refresh, or retry the challenge.
2. Emit the canonical handoff status and reason.
3. Leave the browser tab open.
4. Continue the batch with the next record.
5. Tell the user to act directly in the browser if lawful, then attach the resulting PDF or provide its local path.

Never downgrade a challenge to a routine transient failure. Never report that a handoff proves missing entitlement.

## 6. Status And File Rules

Successful content statuses are `downloaded`, `downloaded_with_si`, `open_access_downloaded`, and `full_text_html_available`.

User-handoff statuses include `carsi_waiting_user` (a legacy canonical label for a login or federation wall), `publisher_verification_waiting_user`, `sciencedirect_robot_check`, `publisher_blocked_waiting_user`, and `available_not_downloaded`. The legacy label does not authorize storing organization details. Automatic verification statuses are not emitted.

Validate downloaded PDF signatures and size using the bundled helpers. Preserve failed or missing files as explicit statuses; never invent a path.

## 7. Reader Handoff

Write `download-mapping.csv` with `record_id,doi,file_path,status`. Pass only successful rows with real files to Reader. For a manual file:

```bash
python3 ../reader/scripts/reader.py prepare \
  --pdf <local.pdf> \
  --output-dir <reader-output-dir>
```

Downloader must not read the paper as part of acquisition.
