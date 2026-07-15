---
name: downloader
description: Download lawful open-access or institution-authorized research full text by reusing the user's Chrome session through the bundled Nature Downloader. Use after Finder has produced included papers, when downloading DOI/title lists, configuring a school library route, handling Nature Downloader status results, or preparing successful PDFs for Reader. Requires Node.js 22+, Python 3, Chrome remote debugging, and the external web-access-main CDP proxy.
---

# Downloader Router

Use the bundled adaptation of `nature-downloader` as the only download backend. Do not reconstruct its workflow from this Router, `README.md`, or model memory.

## Route Every Request

1. Read [manifest.yaml](manifest.yaml).
2. For any download, school configuration, OA/institutional branch choice, batch operation, status interpretation, Challenge, or user-handoff task, read [upstream-workflow.md](references/upstream-workflow.md) in full before acting.
3. Follow that pinned upstream workflow without rewriting its operational strategy, status semantics, Chrome/CDP behavior, or Challenge handling.
4. Load only the approved local adapter needed for the request.

Read [UPSTREAM.md](UPSTREAM.md) only when auditing or synchronizing the vendored implementation. `README.md` and `README_EN.md` are upstream overviews, not substitutes for the complete workflow reference.

## Local Adapters

For Finder output, run:

```bash
python3 scripts/finder_adapter.py \
  --finder-dir <finder-output-dir> \
  --out <download-output-dir>
```

The adapter reads only `decision=include`, calls the upstream DOI/title entry points, and writes `download-mapping.csv` with exactly:

```text
record_id,doi,file_path,status
```

Keep upstream status values unchanged. Use `--open-access` or `--si` only with the meaning defined by the upstream workflow.

Run the advisory dependency visibility check when preparing a real Chrome session:

```bash
node scripts/preflight.mjs
```

`web-access-main` is an upstream external dependency. It is not bundled, replaced, or reimplemented here. Preflight does not change upstream execution semantics and its absence does not fail offline development validation.

The local IEEE hook recognizes `10.1109/*`, normalizes an optional Article ID target, and filters PDF candidates from the upstream CDP-rendered page. It reuses upstream Chrome/CDP, authenticated fetch, PDF writing, status, and Challenge behavior. The IEEE route is fixture-verified only; do not claim that a real authorized IEEE download has passed.

## Strict Publisher Handoff

Read [handoff-policy.mjs](scripts/lib/handoff-policy.mjs) before handling IEEE or ScienceDirect. These publishers use a 15-second page-decision window. This is separate from the upstream PDF byte-transfer timeout, which remains long enough for a genuine file download.

For `10.1109/*`, `ieeexplore.ieee.org`, `sciencedirect.com`, and `linkinghub.elsevier.com`:

- stop automatic page interaction on HTTP `202`, HTTP `403`, HTML challenge, CAPTCHA/WAF, an upstream Challenge status, or no usable PDF candidate inside the decision window;
- do not invoke the upstream multi-strategy automatic verification handler;
- preserve the existing upstream handoff status and leave the Chrome tab open;
- continue the batch with the next paper;
- tell the researcher to use the open tab to download the PDF manually, then either attach it in chat or provide its local path.

Do not retry a strict publisher repeatedly. Do not describe a handoff as lack of institutional entitlement.

For Reader handoff, run:

```bash
python3 ../reader/scripts/reader.py prepare \
  --finder-dir <finder-output-dir> \
  --download-mapping <download-output-dir>/download-mapping.csv \
  --output-dir <reader-output-dir>
```

Reader consumes only mapping rows whose upstream status denotes a successful PDF and whose `file_path` is present.

For a manually downloaded file, do not add a Downloader import workflow. Pass the attachment or saved file directly to Reader:

```bash
python3 ../reader/scripts/reader.py prepare \
  --pdf <manually-downloaded.pdf> \
  --output-dir <reader-output-dir>
```

Repeat `--pdf <path>` for multiple files.

## Boundaries

- Do not add a second backend, legacy acquisition ledger, workflow-consent layer, or additional PDF identity/checksum validation.
- Preserve upstream PDF/HTML/size checks, school configuration, OA and institutional paths, batch handling, statuses, and Challenge behavior.
- Do not read or export cookies, passwords, tokens, Authorization headers, local storage, or browser profiles.
- Do not bypass paywalls. Let Reader handle later readability or content anomalies.
