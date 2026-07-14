# Access Policy

## Authorization Gate

`plan` is offline. Before `run`, require one task-local authorization:

- `oa-only`: request only declared OA PDF URLs;
- `institution-network-direct`: also try no-credential standard publisher routes through the current network.

Bind authorization to the Finder ledger, download queue, workflow consent, and planned artifacts. A changed input invalidates authorization before any request.

## Automatic Acquisition

Automatically request a file only when all applicable conditions hold:

- Finder decision is `include`;
- the route is OA or the user confirmed institution-network direct access;
- the URL is public HTTP(S), without credentials or sensitive authentication parameters;
- the response is a PDF rather than an access-control or HTML page.

Send only a descriptive `User-Agent` and `Accept`. Do not send cookies, authorization headers, stored browser state, referrer credentials, or tokens. Validate every redirect before following it. Reject local, private, link-local, loopback, credential-bearing, and sensitive-query targets unless the local-address exception is enabled only in tests.

For publisher discovery, use public DOI resolution, citation PDF metadata, standard PDF links, and a narrow IEEE record adapter. For IEEE, request the public `stamp/stamp.jsp` container first and accept only a same-host embedded `stampPDF` URL carrying the same article number. Do not guess hidden endpoints or continue after a login, CAPTCHA, WAF, or access challenge. A failed network probe means entitlement is unknown, not that the institution lacks a subscription.

## Manual Acquisition

Create a manual task for `interactive-login-required`, `access-challenge`, `not-entitled-or-unknown`, `failed`, screening resolution, or identity review. The task may retain a sanitized public article URL, DOI, and reason. It must not contain query parameters, credentials, session identifiers, authentication URLs, or instructions to defeat access controls.

The researcher decides whether access is permitted and performs any interactive retrieval. Import the resulting PDF through the CLI so its mapping and checksum remain auditable.

## Validation

Treat these as separate gates:

1. `validation_status=valid-pdf`: signature and configured size limits pass.
2. `identity_status=verified-doi|verified-title`: content maps to the Finder record.

A response that passes the first gate but not the second remains `needs-human-review` and is not retained in `papers/`. A conflicting DOI requires manual review even when title words appear to match.

For an automatic acquisition, also require HTTP 2xx and `Content-Type: application/pdf`. HTML, empty challenges, and PDF-signature bytes under another media type are never saved as successful files.
