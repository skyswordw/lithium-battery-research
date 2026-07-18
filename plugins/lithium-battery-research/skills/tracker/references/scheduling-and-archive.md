# Scheduling And Archive

Radar itself creates no scheduler and sends no external messages. Its delivery boundary is the local run output directory.

## Optional Codex Automation

Only create a Codex Automation after the user explicitly authorizes its cadence, working directory, profile, state directory, output location, and local-only behavior. The automation prompt should call `tracker.py run` with an explicit `--as-of` supplied by the runtime and should not invoke Reader, Downloader, or an external messaging service.

After creation, verify all of the following:

1. The automation is visible in the active Codex environment with the intended cadence and working directory.
2. A manual run completes against the confirmed profile.
3. `tracker-state.json`, `paper-ledger.csv`, `00`-`05`, and `index.md` are present and validate.
4. A partial-source fixture or observed failure is worded as incomplete coverage, never zero results.
5. The next scheduled time is sensible for the user's timezone.

Do not report scheduling as complete when only the creation response succeeded. If runtime verification is unavailable, defer it explicitly.

## Raw-Only Archive

Keep run outputs in a dedicated raw monitoring directory. Do not write into a curated wiki, manuscript, note vault, or reference manager automatically. Promotion from raw cards into durable research notes is a separate, user-authorized task.
