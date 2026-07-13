# Access Policy

## Automatic Acquisition

Automatically request a file only when all conditions hold:

- Finder decision is `include`;
- Finder declares an open-access state;
- `pdf_url` is an HTTP(S) URL without embedded credentials;
- the response is a PDF rather than an access-control or HTML page.

Use a descriptive user agent. Do not send cookies, authorization headers, stored browser state, or tokens. Reject local and private network targets unless an explicit test-only flag is used.

## Manual Acquisition

Create a manual task when a paper requires an institution-authorized route, an interactive access step, screening resolution, or a failed OA check. The task may retain a public article URL, DOI, and reason. It must not contain credentials, session identifiers, or instructions to defeat an access control.

The researcher decides whether access is permitted and performs any interactive retrieval. Import the resulting PDF through the CLI so its mapping and checksum remain auditable.

## Validation

Treat these as separate gates:

1. `validation_status=valid-pdf`: signature and configured size limits pass.
2. `identity_status=verified-doi|verified-title`: content maps to the Finder record.

A file that passes the first gate but not the second remains `needs-human-review`. A conflicting DOI requires manual review even when title words appear to match.
