# Access Policy

## Authorization

`plan` is offline. Require task-local `oa-only` authorization before `run`. Bind authorization to Finder inputs, workflow consent, Downloader plan artifacts, and the strict-site policy. A changed input or policy invalidates authorization before a request.

`institution-network-direct` is readable for schema 1.1 compatibility but has effective mode `oa-only`. It must not trigger publisher probing.

## OA Automation

Automatically request a candidate only when all conditions hold:

- Finder decision is `include`;
- Unpaywall, OpenAlex, PMC, arXiv, explicit publisher OA metadata, or Finder confirms the public route;
- the URL is public HTTP(S), without credentials or sensitive authentication parameters;
- the URL and every redirect avoid [strict-sites.json](strict-sites.json);
- HTTP 2xx, `application/pdf`, size, `%PDF-`, DOI or title identity, and SHA-256 pass.

Send only `Accept` and `User-Agent`. Do not inherit system proxy, PAC, explicit proxy, cookies, authorization headers, browser state, or tokens. Record source health separately from zero results.

## Browser Handoff

Create `access_route=browser-required`, `access_status=interactive-login-required`, `status=manual-required`, and `reason_code=browser-handoff-required` for configured strict sites or when no verified OA PDF is available.

Use only the current authorized Codex Browser session. Inspect rendered citation metadata and visible PDF actions. Never export session state, write an authentication URL into artifacts, fill passwords, or automate CAPTCHA/WAF/Turnstile/slider handling. Pause for the user at a challenge. Import the resulting file with `method=browser-assisted-manual`.

Browser handoff means entitlement is unknown until normal interactive access succeeds. Do not claim that an institution does or does not subscribe.

## Validation

Keep PDF validity and paper identity separate:

1. `validation_status=valid-pdf`: signature and configured size pass.
2. `identity_status=verified-doi|verified-title`: content maps to the Finder record.

Only both gates together may produce `acquired`. Identity conflicts and unclear files remain outside `papers/` and require review.
