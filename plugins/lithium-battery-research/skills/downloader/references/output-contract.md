# Output Contract

Downloader creates exactly these top-level artifacts:

```text
00-download-intake.md
01-download-ledger.csv
02-manual-queue.csv
03-download-status.json
papers/
```

## Download Ledger

`01-download-ledger.csv` uses schema `1.1` and one row per Finder ledger record:

```text
schema_version,record_id,title,doi,journal,finder_decision,oa_status,
access_status,http_status,content_type,reason_code,requested_route,
source_url,acquisition_method,validation_status,
identity_status,file_path,file_size,sha256,status,status_reason,attempted_at
```

Allowed `status` values are `acquired`, `needs-human-review`, `manual-required`, `failed`, and `not-eligible`. Only `verified-doi` or `verified-title` may produce `acquired`.

Allowed `access_status` values are:

```text
open-access
institution-network-direct
interactive-login-required
access-challenge
not-entitled-or-unknown
failed
not-attempted
```

Access status describes the retrieval route or terminal access condition. It never asserts an institution's subscription state.

## Manual Queue

`02-manual-queue.csv` uses schema `1.1`:

```text
schema_version,task_id,record_id,title,doi,journal,access_route,url,
reason,action,status,created_at
```

Allowed task states are `pending`, `imported`, and `needs-human-review`. This file is an audit queue, not an authentication store.

## Run Status

`03-download-status.json` records lifecycle and completion state, source and consent hashes, task-local authorization, input paths, counts by workflow/access/identity state, and timestamps. Authorization stores no user identity or original reply. URLs in all artifacts omit queries, fragments, and credentials.

Schema 1.0 workspaces remain validatable and accept `import-pdf` without implicit migration. New `plan` commands always create schema 1.1.
