# Downloader

Downloader prepares lawful open-access files or files available through a user-authorized browser session. It accepts a resource entry supplied at runtime and does not distribute organization presets or authentication endpoints.

The browser/CDP backend is experimental because its external proxy has no confirmed authoritative source, fixed commit, license, or reproducible installation procedure. Every run requires the explicit `--experimental-cdp` gate.

Any login, CAPTCHA, robot, Turnstile, slider, WAF, Cloudflare, or verification page stops automatic interaction and leaves the tab open for the user. The Skill never reads credentials, cookies, tokens, browser profiles, local storage, or identity answers.
