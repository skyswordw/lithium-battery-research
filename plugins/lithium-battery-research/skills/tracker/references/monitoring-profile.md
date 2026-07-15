# Monitoring Profile

`tracker.py plan` converts one confirmed Finder Search Protocol into a draft `radar-profile.json`. Planning is deterministic: the same protocol bytes and engine version produce the same profile bytes.

## Confirmation Gate

The generated profile has `status: draft`. Review and confirm these fields before changing the status to `confirmed`:

- Finder protocol identity and confirmed SHA-256;
- cadence and lookback window;
- `candidate_limit` (default 30) and `digest_limit` (default 5);
- topic routes, their terms, and a neutral system-level label;
- fixed ranking caps and configurable engineering terms;
- reading-depth and result-claim safeguards;
- local, raw-only delivery with external messaging disabled.

`usable` is accepted as a compatibility synonym for a confirmed profile. Neither status bypasses structural validation.

## State Binding

The state remains schema v1. A profile run adds `radar_profile_id` and a canonical profile SHA-256 beside the existing Finder identity. Once either profile field is non-empty, every later run must supply the identical profile. A missing or changed profile fails before Finder runs and before any output or persistent file is created.

A profile can accompany `--current-ledger` when the ledger was produced under the profile's Finder protocol. Legacy profile-less state can be upgraded by its first confirmed-profile run. After that upgrade it cannot silently return to profile-less mode.

## Candidate To Digest Flow

1. Preserve Finder screening and collect new or materially updated include records.
2. Rank at most `candidate_limit` records with the internal capped rubric.
3. Select at most `digest_limit` records for `index.md`.
4. Preserve ties deterministically by title and DOI.
5. Keep all cumulative records in state even when they do not enter the digest.

Changing cadence or priorities changes profile identity. Use a new state directory rather than relabeling historical state.
