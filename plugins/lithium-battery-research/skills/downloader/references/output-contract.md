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

`01-download-ledger.csv` uses schema `1.0` and one row per Finder ledger record:

```text
schema_version,record_id,title,doi,journal,finder_decision,oa_status,
requested_route,source_url,acquisition_method,validation_status,
identity_status,file_path,file_size,sha256,status,status_reason,attempted_at
```

Allowed `status` values are `acquired`, `needs-human-review`, `manual-required`, `failed`, and `not-eligible`. Only `verified-doi` or `verified-title` may produce `acquired`.

## Manual Queue

`02-manual-queue.csv` uses schema `1.0`:

```text
schema_version,task_id,record_id,title,doi,journal,access_route,url,
reason,action,status,created_at
```

Allowed task states are `pending`, `imported`, and `needs-human-review`. This file is an audit queue, not an authentication store.

## Run Status

`03-download-status.json` records input paths, Finder schema version, creation and update times, record counts by status, identity counts, manual task counts, and non-sensitive run errors. Paths are local artifact references; URLs must not contain credentials.
