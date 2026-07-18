#!/usr/bin/env python3
"""Deterministic journal profile presets, maintenance status, and diffs.

This module only operates on bundled or user-supplied profile files. It does
not fetch, infer, or redistribute CAS/JCR data.
"""

from __future__ import annotations

import argparse
from collections import Counter
import csv
from dataclasses import dataclass
from datetime import date
import hashlib
import json
from pathlib import Path
import re
import sys
import unicodedata
from typing import Any, Iterable, Mapping, Sequence


SHARED_DIR = Path(__file__).resolve().parents[3] / "shared"
DEFAULT_PROFILE = SHARED_DIR / "journal-profile.json"
PROFILE_REGISTRY = SHARED_DIR / "journal-profile-registry.json"
PROFILE_SCHEMA_VERSIONS = ("1.0", "1.1")
PROFILE_PRESETS = ("core-top", "core-engineering", "broad-ranked", "custom")
FILTER_MODES = ("hard", "ranking-only")
LEGACY_PRESET_MAP = {
    "strict-only": "core-top",
    "strict-and-supplement": "core-engineering",
}
PROFILE_HASH_PREFIX = "sha256:"

PRESET_POLICIES: dict[str, dict[str, Any]] = {
    "core-top": {
        "filter_mode": "hard",
        "candidate_label": "核心 Top（2025 大类一区候选）",
        "included_tiers": ("strict",),
        "profile_selector": "legacy",
    },
    "core-engineering": {
        "filter_mode": "hard",
        "candidate_label": "核心工程（2025 大类一区/二区候选）",
        "included_tiers": ("strict", "supplement"),
        "profile_selector": "legacy",
    },
    "broad-ranked": {
        "filter_mode": "ranking-only",
        "candidate_label": "锂电研究默认重点期刊范围（静态通用起点，仅用于排序）",
        "included_tiers": ("preferred", "default", "outside-profile"),
        "profile_selector": "default",
    },
}


class JournalProfileError(ValueError):
    """Raised when profile metadata or a preset is invalid."""


@dataclass(frozen=True)
class ProfileSnapshot:
    """Resolved metadata and journal rows for one profile revision."""

    descriptor_path: Path | None
    pool_path: Path
    metadata: dict[str, Any]
    header: tuple[str, ...]
    rows: tuple[dict[str, str], ...]

    @property
    def computed_hash(self) -> str:
        if self.metadata:
            return compute_profile_hash(self.metadata, self.rows)
        return hash_file(self.pool_path)


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _clean_text(value: Any) -> str:
    return " ".join(str(value or "").split())


def normalize_title(value: Any) -> str:
    text = unicodedata.normalize("NFKC", _clean_text(value)).casefold().replace("&", "and")
    return re.sub(r"[^a-z0-9]+", "", text)


def normalize_issn(value: Any) -> str:
    return _clean_text(value).upper()


def is_valid_issn(value: Any) -> bool:
    issn = normalize_issn(value)
    if not re.fullmatch(r"[0-9]{4}-[0-9]{3}[0-9X]", issn):
        return False
    compact = issn.replace("-", "")
    weighted_sum = sum((8 - index) * int(char) for index, char in enumerate(compact[:7]))
    check_value = (11 - weighted_sum % 11) % 11
    expected = "X" if check_value == 10 else str(check_value)
    return compact[-1] == expected


def hash_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return PROFILE_HASH_PREFIX + digest.hexdigest()


def load_json(path: str | Path) -> dict[str, Any]:
    with Path(path).open(encoding="utf-8") as handle:
        value = json.load(handle)
    if not isinstance(value, dict):
        raise JournalProfileError(f"profile descriptor must be an object: {path}")
    return value


def load_rows(path: str | Path) -> tuple[tuple[str, ...], tuple[dict[str, str], ...]]:
    with Path(path).open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        header = tuple(reader.fieldnames or ())
        rows = tuple(
            {str(key): _clean_text(value) for key, value in row.items() if key is not None}
            for row in reader
        )
    return header, rows


def load_snapshot(
    path: str | Path = DEFAULT_PROFILE,
    *,
    journal_pool: str | Path | None = None,
) -> ProfileSnapshot:
    """Load a profile descriptor, or a bare CSV for maintenance diffs."""

    source = Path(path).expanduser().resolve()
    if not source.exists():
        raise JournalProfileError(f"profile path does not exist: {source}")
    if source.suffix.casefold() == ".csv":
        if journal_pool is not None:
            raise JournalProfileError("--journal-pool cannot be used when the profile itself is CSV")
        header, rows = load_rows(source)
        return ProfileSnapshot(None, source, {}, header, rows)
    metadata = load_json(source)
    configured_pool = Path(str(metadata.get("journal_pool_file", "")))
    pool = Path(journal_pool).expanduser().resolve() if journal_pool else (source.parent / configured_pool).resolve()
    if not pool.exists():
        raise JournalProfileError(f"journal pool does not exist: {pool}")
    header, rows = load_rows(pool)
    return ProfileSnapshot(source, pool, metadata, header, rows)


def canonical_profile_payload(
    metadata: Mapping[str, Any], rows: Iterable[Mapping[str, Any]]
) -> dict[str, Any]:
    """Return the order-independent payload used for profile identity."""

    identity_metadata = {
        str(key): value for key, value in metadata.items() if key != "profile_hash"
    }
    normalized_rows = [
        {str(key): _clean_text(value) for key, value in sorted(row.items())}
        for row in rows
    ]
    normalized_rows.sort(
        key=lambda row: (
            normalize_issn(row.get("issn")),
            normalize_title(row.get("journal")),
            _canonical_json(row),
        )
    )
    return {"metadata": identity_metadata, "journals": normalized_rows}


def compute_profile_hash(metadata: Mapping[str, Any], rows: Iterable[Mapping[str, Any]]) -> str:
    payload = canonical_profile_payload(metadata, rows)
    digest = hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()
    return PROFILE_HASH_PREFIX + digest


def compute_rows_hash(rows: Iterable[Mapping[str, Any]]) -> str:
    """Hash normalized rows independently of descriptor metadata."""

    payload = canonical_profile_payload({}, rows)["journals"]
    digest = hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()
    return PROFILE_HASH_PREFIX + digest


def _parse_date(value: Any, field: str, errors: list[str]) -> date | None:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError):
        errors.append(f"{field} must be an ISO date")
        return None


def validate_snapshot(snapshot: ProfileSnapshot) -> list[str]:
    """Validate a descriptor, its neutral journal pool, and deterministic hash."""

    errors: list[str] = []
    metadata = snapshot.metadata
    if not metadata:
        return ["validation requires a JSON profile descriptor, not a bare CSV"]
    schema_version = str(metadata.get("schema_version", ""))
    common_required = {
        "schema_version", "profile_id", "profile_version", "as_of", "review_due",
        "supersedes", "journal_pool_file", "candidate_label",
        "expected_counts", "profile_hash",
    }
    version_required = {
        "1.0": {"candidate_source_categories"},
        "1.1": {"filter_mode", "review_status", "pending_count", "provenance"},
    }
    required = common_required | version_required.get(schema_version, set())
    missing = sorted(required - set(metadata))
    extra = sorted(set(metadata) - required)
    if missing:
        errors.append(f"missing metadata fields: {', '.join(missing)}")
    if extra:
        errors.append(f"unexpected metadata fields: {', '.join(extra)}")
    if schema_version not in PROFILE_SCHEMA_VERSIONS:
        errors.append(f"schema_version must be one of {', '.join(PROFILE_SCHEMA_VERSIONS)}")
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", str(metadata.get("profile_id", ""))):
        errors.append("profile_id must use lowercase kebab-case")
    if not re.fullmatch(r"[0-9]{4}\.[0-9]+", str(metadata.get("profile_version", ""))):
        errors.append("profile_version must use YYYY.N format")
    as_of = _parse_date(metadata.get("as_of"), "as_of", errors)
    review_due = _parse_date(metadata.get("review_due"), "review_due", errors)
    if as_of and review_due and review_due <= as_of:
        errors.append("review_due must be later than as_of")
    if metadata.get("supersedes") == metadata.get("profile_id"):
        errors.append("a profile cannot supersede itself")
    configured_pool = str(metadata.get("journal_pool_file", ""))
    if not configured_pool or Path(configured_pool).name != configured_pool:
        errors.append("journal_pool_file must be a sibling CSV filename")
    if not _clean_text(metadata.get("candidate_label")):
        errors.append("candidate_label is required")
    if schema_version == "1.0":
        categories = metadata.get("candidate_source_categories")
        if not isinstance(categories, Mapping) or set(categories) != {"strict", "supplement"}:
            errors.append("candidate_source_categories must define strict and supplement")
        required_header = {
            "journal", "issn", "journal_tier", "cas_zone_candidate",
            "warning_status", "active", "topic_tags",
        }
        priority_field = "journal_tier"
        allowed_priorities = {"strict", "supplement"}
    else:
        required_header = {"journal", "issn", "priority", "active", "topic_tags", "origin"}
        priority_field = "priority"
        allowed_priorities = {"default", "preferred"}
        if metadata.get("filter_mode") not in FILTER_MODES:
            errors.append("filter_mode must be hard or ranking-only")
        if metadata.get("review_status") not in {"reviewed", "partial", "unreviewed"}:
            errors.append("review_status must be reviewed, partial, or unreviewed")
        pending_count = metadata.get("pending_count")
        if not isinstance(pending_count, int) or isinstance(pending_count, bool) or pending_count < 0:
            errors.append("pending_count must be a non-negative integer")
        if metadata.get("review_status") == "reviewed" and pending_count != 0:
            errors.append("reviewed profiles cannot contain pending items")
        if metadata.get("filter_mode") == "hard" and (
            metadata.get("review_status") != "reviewed" or pending_count != 0
        ):
            errors.append("hard profiles must be reviewed with no pending items")
        provenance = metadata.get("provenance")
        if not isinstance(provenance, Mapping):
            errors.append("provenance must be an object")
        else:
            allowed_provenance = {
                "kind", "base_profile_hash", "decisions_hash", "result_hash"
            }
            if set(provenance) - allowed_provenance:
                errors.append("provenance contains unexpected fields")
            if provenance.get("kind") not in {"bundled-flattening", "project-review"}:
                errors.append("provenance.kind is invalid")
            if provenance.get("kind") == "project-review" and not {
                "base_profile_hash", "decisions_hash", "result_hash"
            }.issubset(provenance):
                errors.append("project-review provenance requires all identity hashes")
            for field in ("base_profile_hash", "decisions_hash", "result_hash"):
                value = provenance.get(field)
                if value is not None and not re.fullmatch(r"sha256:[0-9a-f]{64}", str(value)):
                    errors.append(f"provenance.{field} must be a sha256 hash")
            if not provenance.get("base_profile_hash"):
                errors.append("provenance.base_profile_hash is required")
            if provenance.get("result_hash") and provenance.get("result_hash") != compute_rows_hash(snapshot.rows):
                errors.append("provenance.result_hash does not match the journal rows")

    if set(snapshot.header) != required_header:
        errors.append("journal pool header does not match the neutral profile contract")
    seen_titles: set[str] = set()
    seen_issns: set[str] = set()
    active_counts: Counter[str] = Counter()
    for line_number, row in enumerate(snapshot.rows, start=2):
        title = normalize_title(row.get("journal"))
        issn = normalize_issn(row.get("issn"))
        priority = row.get(priority_field, "")
        if not title:
            errors.append(f"line {line_number}: journal is required")
        elif title in seen_titles:
            errors.append(f"line {line_number}: duplicate journal title")
        seen_titles.add(title)
        if not is_valid_issn(issn):
            errors.append(f"line {line_number}: invalid ISSN {issn!r}")
        elif issn in seen_issns:
            errors.append(f"line {line_number}: duplicate ISSN {issn!r}")
        seen_issns.add(issn)
        if priority not in allowed_priorities:
            errors.append(f"line {line_number}: invalid {priority_field} {priority!r}")
        if row.get("active") not in {"true", "false"}:
            errors.append(f"line {line_number}: active must be true or false")
        if schema_version == "1.1":
            if not _clean_text(row.get("topic_tags")):
                errors.append(f"line {line_number}: topic_tags is required")
            if not _clean_text(row.get("origin")):
                errors.append(f"line {line_number}: origin is required")
        if row.get("active") == "true":
            active_counts[priority] += 1
            active_counts["active_total"] += 1

    expected = metadata.get("expected_counts")
    if not isinstance(expected, Mapping):
        errors.append("expected_counts must be an object")
    else:
        count_fields = (
            ("strict", "supplement", "active_total")
            if schema_version == "1.0"
            else ("default", "preferred", "active_total")
        )
        if set(expected) != set(count_fields):
            errors.append("expected_counts fields do not match the profile schema")
        for key in count_fields:
            if not isinstance(expected.get(key), int):
                errors.append(f"expected_counts.{key} must be an integer")
            elif active_counts[key] != expected[key]:
                errors.append(
                    f"expected_counts.{key} is {expected[key]}, found {active_counts[key]}"
                )

    expected_hash = compute_profile_hash(metadata, snapshot.rows)
    if metadata.get("profile_hash") != expected_hash:
        errors.append(
            f"profile_hash mismatch: expected {expected_hash}, found {metadata.get('profile_hash')!r}"
        )
    return errors


def load_profile_registry(path: str | Path = PROFILE_REGISTRY) -> dict[str, Any]:
    """Load and structurally validate the bundled profile registry."""

    registry_path = Path(path).expanduser().resolve()
    registry = load_json(registry_path)
    if set(registry) != {"schema_version", "default", "profiles"}:
        raise JournalProfileError("journal profile registry has unexpected fields")
    if registry.get("schema_version") != "1.0":
        raise JournalProfileError("journal profile registry schema_version must be 1.0")
    default = registry.get("default")
    profiles = registry.get("profiles")
    if not isinstance(default, Mapping) or not isinstance(profiles, list) or not profiles:
        raise JournalProfileError("journal profile registry is incomplete")
    required = {"profile_id", "profile_version", "profile_hash", "descriptor_file"}
    seen: set[tuple[str, str, str]] = set()
    for entry in profiles:
        if not isinstance(entry, Mapping) or set(entry) != required:
            raise JournalProfileError("journal profile registry entry is invalid")
        descriptor_file = str(entry.get("descriptor_file", ""))
        if not descriptor_file or Path(descriptor_file).name != descriptor_file:
            raise JournalProfileError("registry descriptor_file must be a sibling filename")
        key = (
            str(entry.get("profile_id", "")),
            str(entry.get("profile_version", "")),
            str(entry.get("profile_hash", "")),
        )
        if key in seen:
            raise JournalProfileError("journal profile registry contains a duplicate snapshot")
        seen.add(key)
    if set(default) != {"profile_id", "profile_version", "profile_hash"}:
        raise JournalProfileError("journal profile registry default is invalid")
    default_key = (
        str(default.get("profile_id", "")),
        str(default.get("profile_version", "")),
        str(default.get("profile_hash", "")),
    )
    if default_key not in seen:
        raise JournalProfileError("journal profile registry default is not registered")
    return registry


def resolve_registered_snapshot(
    *,
    profile_id: Any | None = None,
    profile_version: Any | None = None,
    profile_hash: Any | None = None,
    selector: str | None = None,
) -> ProfileSnapshot:
    """Resolve one immutable bundled snapshot by its confirmed identity."""

    registry = load_profile_registry()
    if selector == "default":
        target = registry["default"]
        profile_id = target["profile_id"]
        profile_version = target["profile_version"]
        profile_hash = target["profile_hash"]
    elif selector == "legacy":
        legacy = [item for item in registry["profiles"] if item["profile_version"] == "2025.1"]
        if len(legacy) != 1:
            raise JournalProfileError("legacy journal profile registration is ambiguous")
        profile_id = legacy[0]["profile_id"]
        profile_version = legacy[0]["profile_version"]
        profile_hash = legacy[0]["profile_hash"]
    elif selector is not None:
        raise JournalProfileError(f"unknown registered profile selector: {selector}")

    criteria = {
        "profile_id": _clean_text(profile_id),
        "profile_version": _clean_text(profile_version),
        "profile_hash": _clean_text(profile_hash),
    }
    if not any(criteria.values()):
        raise JournalProfileError("registered profile identity is required")
    matches = [
        entry
        for entry in registry["profiles"]
        if all(not value or entry[field] == value for field, value in criteria.items())
    ]
    if len(matches) != 1:
        raise JournalProfileError("confirmed journal profile is not registered")
    entry = matches[0]
    snapshot = load_snapshot(PROFILE_REGISTRY.parent / entry["descriptor_file"])
    errors = validate_snapshot(snapshot)
    if errors:
        raise JournalProfileError("invalid registered journal profile: " + "; ".join(errors))
    actual = (
        snapshot.metadata.get("profile_id"),
        snapshot.metadata.get("profile_version"),
        snapshot.computed_hash,
    )
    expected = (entry["profile_id"], entry["profile_version"], entry["profile_hash"])
    if actual != expected:
        raise JournalProfileError("registered journal profile identity does not match its snapshot")
    return snapshot


def normalize_journal_preset(value: Any) -> str:
    preset = _clean_text(value).casefold() or "broad-ranked"
    preset = LEGACY_PRESET_MAP.get(preset, preset)
    if preset not in PROFILE_PRESETS:
        raise JournalProfileError(
            f"journal preset must be one of {', '.join(PROFILE_PRESETS)}; found {value!r}"
        )
    return preset


def _valid_bundled_snapshot(selector: str = "default") -> ProfileSnapshot:
    return resolve_registered_snapshot(selector=selector)


def resolve_journal_scope(
    preset: Any,
    *,
    custom_profile_path: str | Path | None = None,
    filter_mode: str | None = None,
) -> dict[str, Any]:
    """Resolve a protocol-ready Search Protocol 1.2 journal_scope object."""

    normalized = normalize_journal_preset(preset)
    if normalized == "custom":
        if custom_profile_path is None:
            raise JournalProfileError("custom preset requires custom_profile_path")
        if filter_mode not in FILTER_MODES:
            raise JournalProfileError("custom preset requires filter_mode=hard or ranking-only")
        snapshot = load_snapshot(custom_profile_path)
        errors = validate_snapshot(snapshot)
        if errors:
            raise JournalProfileError("invalid custom journal profile: " + "; ".join(errors))
        metadata = snapshot.metadata
        if (
            filter_mode == "hard"
            and metadata.get("schema_version") == "1.1"
            and (
                metadata.get("review_status") != "reviewed"
                or metadata.get("pending_count") != 0
            )
        ):
            raise JournalProfileError(
                "hard custom profiles must be reviewed with no pending items"
            )
        scope = {
            "preset": normalized,
            "profile_id": metadata["profile_id"],
            "profile_version": metadata["profile_version"],
            "as_of": metadata["as_of"],
            "review_due": metadata["review_due"],
            "profile_hash": snapshot.computed_hash,
            "filter_mode": filter_mode,
            "candidate_label": metadata["candidate_label"],
            "custom_profile_path": str(snapshot.descriptor_path.resolve()),
            "custom_profile_hash": snapshot.computed_hash,
        }
        return scope

    if custom_profile_path is not None:
        raise JournalProfileError("custom_profile_path is only valid with preset=custom")
    policy = PRESET_POLICIES[normalized]
    if filter_mode is not None and filter_mode != policy["filter_mode"]:
        raise JournalProfileError(
            f"{normalized} fixes filter_mode={policy['filter_mode']}; override is not allowed"
        )
    snapshot = _valid_bundled_snapshot(policy["profile_selector"])
    metadata = snapshot.metadata
    return {
        "preset": normalized,
        "profile_id": metadata["profile_id"],
        "profile_version": metadata["profile_version"],
        "as_of": metadata["as_of"],
        "review_due": metadata["review_due"],
        "profile_hash": snapshot.computed_hash,
        "filter_mode": policy["filter_mode"],
        "candidate_label": policy["candidate_label"],
    }


def profile_rows_for_scope(scope: Mapping[str, Any]) -> tuple[dict[str, str], ...]:
    if scope.get("preset") == "custom":
        path = scope.get("custom_profile_path")
        if not path:
            raise JournalProfileError("custom journal_scope is missing custom_profile_path")
        snapshot = load_snapshot(path)
        if snapshot.computed_hash != scope.get("custom_profile_hash"):
            raise JournalProfileError("custom profile content changed after protocol confirmation")
        return snapshot.rows
    try:
        snapshot = resolve_registered_snapshot(
            profile_id=scope.get("profile_id"),
            profile_version=scope.get("profile_version"),
            profile_hash=scope.get("profile_hash"),
        )
    except JournalProfileError as exc:
        raise JournalProfileError(
            "bundled profile changed after protocol confirmation or is not registered"
        ) from exc
    return snapshot.rows


def classify_journal(
    scope: Mapping[str, Any], *, journal: Any = "", issn: Any = ""
) -> dict[str, Any]:
    """Classify journal membership without weakening warning/retraction gates."""

    preset = normalize_journal_preset(scope.get("preset"))
    rows = [row for row in profile_rows_for_scope(scope) if row.get("active") == "true"]
    title_key = normalize_title(journal)
    issn_key = normalize_issn(issn)
    by_title = {normalize_title(row.get("journal")): row for row in rows}
    by_issn = {normalize_issn(row.get("issn")): row for row in rows}
    title_match = by_title.get(title_key) if title_key else None
    issn_match = by_issn.get(issn_key) if issn_key else None
    if title_match and issn_match and title_match is not issn_match:
        return {
            "membership": "identity-conflict",
            "included_by_scope": False,
            "ranking_priority": 3,
            "reason_code": "journal-title-issn-conflict",
            "manual_review": True,
        }
    match = title_match or issn_match
    membership = (
        match.get("journal_tier") or match.get("priority") or "outside-profile"
        if match
        else "outside-profile"
    )
    if preset == "core-top":
        included = membership == "strict"
    elif preset in {"core-engineering", "custom"} and scope.get("filter_mode") == "hard":
        included = match is not None
    else:
        included = True
    ranking = {
        "strict": 0,
        "preferred": 0,
        "supplement": 1,
        "default": 1,
        "outside-profile": 2,
    }
    return {
        "membership": membership,
        "included_by_scope": included,
        "ranking_priority": ranking[membership],
        "reason_code": "journal-profile-match" if match else "outside-journal-profile",
        "manual_review": False,
    }


def diff_snapshots(old: ProfileSnapshot, new: ProfileSnapshot) -> dict[str, Any]:
    """Compare profiles by ISSN first, then exact normalized title."""

    old_rows = [row for row in old.rows if row.get("active", "true") == "true"]
    new_rows = [row for row in new.rows if row.get("active", "true") == "true"]
    old_issn = {normalize_issn(row.get("issn")): row for row in old_rows}
    new_issn = {normalize_issn(row.get("issn")): row for row in new_rows}
    common_issns = set(old_issn) & set(new_issn)
    renames: list[dict[str, str]] = []
    tier_changes: list[dict[str, str]] = []
    manual_review: list[dict[str, str]] = []
    for issn in sorted(common_issns):
        before, after = old_issn[issn], new_issn[issn]
        if normalize_title(before.get("journal")) != normalize_title(after.get("journal")):
            change = {
                "issn": issn,
                "old_journal": before.get("journal", ""),
                "new_journal": after.get("journal", ""),
            }
            renames.append(change)
            manual_review.append({"reason_code": "confirm-journal-rename", **change})
        if before.get("journal_tier") != after.get("journal_tier"):
            tier_changes.append(
                {
                    "journal": after.get("journal", ""),
                    "issn": issn,
                    "old_tier": before.get("journal_tier", ""),
                    "new_tier": after.get("journal_tier", ""),
                }
            )

    unmatched_old = {key: row for key, row in old_issn.items() if key not in common_issns}
    unmatched_new = {key: row for key, row in new_issn.items() if key not in common_issns}
    old_titles = {normalize_title(row.get("journal")): (key, row) for key, row in unmatched_old.items()}
    new_titles = {normalize_title(row.get("journal")): (key, row) for key, row in unmatched_new.items()}
    shared_titles = set(old_titles) & set(new_titles)
    issn_changes: list[dict[str, str]] = []
    for title in sorted(shared_titles):
        old_key, before = old_titles[title]
        new_key, after = new_titles[title]
        change = {
            "journal": after.get("journal", ""),
            "old_issn": old_key,
            "new_issn": new_key,
        }
        issn_changes.append(change)
        manual_review.append({"reason_code": "confirm-issn-change", **change})
        unmatched_old.pop(old_key, None)
        unmatched_new.pop(new_key, None)
        if before.get("journal_tier") != after.get("journal_tier"):
            tier_changes.append(
                {
                    "journal": after.get("journal", ""),
                    "issn": new_key,
                    "old_tier": before.get("journal_tier", ""),
                    "new_tier": after.get("journal_tier", ""),
                }
            )

    additions = sorted(
        (
            {"journal": row.get("journal", ""), "issn": key, "tier": row.get("journal_tier", "")}
            for key, row in unmatched_new.items()
        ),
        key=lambda item: (item["journal"].casefold(), item["issn"]),
    )
    removals = sorted(
        (
            {"journal": row.get("journal", ""), "issn": key, "tier": row.get("journal_tier", "")}
            for key, row in unmatched_old.items()
        ),
        key=lambda item: (item["journal"].casefold(), item["issn"]),
    )
    tier_changes.sort(key=lambda item: (item["journal"].casefold(), item["issn"]))
    return {
        "old": {
            "profile_id": old.metadata.get("profile_id"),
            "profile_version": old.metadata.get("profile_version"),
            "profile_hash": old.computed_hash,
        },
        "new": {
            "profile_id": new.metadata.get("profile_id"),
            "profile_version": new.metadata.get("profile_version"),
            "profile_hash": new.computed_hash,
            "supersedes": new.metadata.get("supersedes"),
        },
        "changes": {
            "additions": additions,
            "removals": removals,
            "renames": renames,
            "issn_changes": issn_changes,
            "tier_changes": tier_changes,
            "manual_review": manual_review,
        },
    }


def profile_status(snapshot: ProfileSnapshot, *, today: date | None = None) -> dict[str, Any]:
    errors = validate_snapshot(snapshot)
    current = today or date.today()
    due = None
    if snapshot.metadata:
        try:
            due = date.fromisoformat(str(snapshot.metadata.get("review_due")))
        except ValueError:
            pass
    priority_field = (
        "journal_tier" if snapshot.metadata.get("schema_version") == "1.0" else "priority"
    )
    counts = Counter(
        row.get(priority_field, "")
        for row in snapshot.rows
        if row.get("active", "true") == "true"
    )
    if snapshot.metadata.get("schema_version") == "1.0":
        active_counts = {
            "strict": counts["strict"],
            "supplement": counts["supplement"],
            "active_total": counts["strict"] + counts["supplement"],
        }
        review_status = "reviewed"
    else:
        active_counts = {
            "default": counts["default"],
            "preferred": counts["preferred"],
            "active_total": counts["default"] + counts["preferred"],
        }
        review_status = snapshot.metadata.get("review_status")
    return {
        "valid": not errors,
        "errors": errors,
        "profile_id": snapshot.metadata.get("profile_id"),
        "profile_version": snapshot.metadata.get("profile_version"),
        "as_of": snapshot.metadata.get("as_of"),
        "review_due": snapshot.metadata.get("review_due"),
        "review_status": review_status,
        "maintenance_status": "review-due" if due and current > due else "current",
        "profile_hash": snapshot.computed_hash,
        "stored_profile_hash": snapshot.metadata.get("profile_hash"),
        "active_counts": active_counts,
        "filter_mode": snapshot.metadata.get("filter_mode"),
        "pending_count": snapshot.metadata.get("pending_count", 0),
        "candidate_source_categories": snapshot.metadata.get("candidate_source_categories"),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    for name in ("validate", "status"):
        command = subparsers.add_parser(name)
        command.add_argument("--profile", type=Path, default=DEFAULT_PROFILE)
        command.add_argument("--journal-pool", type=Path)
    diff = subparsers.add_parser("diff")
    diff.add_argument("--old", type=Path, required=True)
    diff.add_argument("--new", type=Path, required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "diff":
            result = diff_snapshots(load_snapshot(args.old), load_snapshot(args.new))
            print(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2))
            return 0
        snapshot = load_snapshot(args.profile, journal_pool=args.journal_pool)
        status = profile_status(snapshot)
        print(json.dumps(status, ensure_ascii=False, sort_keys=True, indent=2))
        return 0 if status["valid"] else 1
    except (JournalProfileError, OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"valid": False, "errors": [str(exc)]}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
