#!/usr/bin/env python3
"""Maintain deterministic literature-tracking state from Finder snapshots."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import importlib.util
import json
import math
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from types import ModuleType
from typing import Any, Iterable, Mapping


SCHEMA_VERSION = 1
OUTPUT_FILES = (
    "00-run-summary.md",
    "01-new-papers.csv",
    "02-updated-papers.csv",
    "03-weekly-report.md",
    "04-monthly-report.md",
    "05-source-status.json",
    "index.md",
)
PROFILE_SCHEMA_VERSION = 1
PROFILE_STATUSES = {"confirmed", "usable"}
SCORE_CAPS = {
    "topic": 40,
    "validation_maturity": 20,
    "metric_completeness": 15,
    "engineering_relevance": 15,
    "seed_relation": 10,
}
DEFAULT_ENGINEERING_TERMS = (
    "cell", "pack", "module", "system", "scale-up", "manufacturing",
    "process", "safety", "thermal", "control", "diagnostic", "reliability",
    "电芯", "电池包", "模组", "系统", "制造", "工艺", "安全", "热管理", "控制", "诊断", "可靠性",
)
FINGERPRINT_FIELDS = (
    "title", "doi", "authors", "first_author", "journal_issn_eissn", "journal",
    "publication_date", "pool_tier", "candidate_zone", "warning_list_status",
    "warning_list_match_edition", "document_type", "topic_tags",
    "screening_decision", "reason_code", "screening_reason", "metadata_source",
    "source_record_ids", "oa_status", "pdf_url", "human_check",
    "abstract", "author_keywords", "concepts", "matched_topic_groups",
    "matched_keywords", "topic_relevance", "evidence_level", "relevance_score",
    "publication_status", "quality_status", "quality_alert", "replacement_doi",
    "source_tier", "citation_count",
)


def skill_dir() -> Path:
    return Path(__file__).resolve().parents[1]


def default_finder_path() -> Path:
    return skill_dir().parent / "finder" / "scripts" / "finder.py"


def default_shared_path(name: str) -> Path:
    return skill_dir().parents[1] / "shared" / name


def load_finder(path: Path) -> ModuleType:
    if not path.is_file():
        raise FileNotFoundError(f"Finder script not found: {path}")
    spec = importlib.util.spec_from_file_location("lithium_battery_finder", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load Finder script: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_protocol(path: Path, finder_script: Path) -> dict[str, Any]:
    """Load a runnable Search Protocol through Finder's canonical validator."""

    protocol_script = finder_script.with_name("protocol.py")
    if not protocol_script.is_file():
        raise FileNotFoundError(f"Finder protocol module not found: {protocol_script}")
    spec = importlib.util.spec_from_file_location("lithium_battery_finder_protocol", protocol_script)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load Finder protocol module: {protocol_script}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    protocol = module.load_protocol(path, require_runnable=True)
    return dict(protocol)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def canonical_hash(value: Any) -> str:
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return sha256_bytes(data)


def profile_hash(profile: Mapping[str, Any]) -> str:
    """Hash the complete normalized profile; file paths never enter identity."""

    return canonical_hash(dict(profile))


def draft_profile(protocol: Mapping[str, Any]) -> dict[str, Any]:
    """Build a deterministic, neutral Radar profile from a confirmed protocol."""

    routes: list[dict[str, Any]] = []
    concepts = protocol.get("concept_groups", {})
    if isinstance(concepts, Mapping):
        for kind in ("required", "optional"):
            groups = concepts.get(kind, [])
            if not isinstance(groups, list):
                continue
            for group in groups:
                if not isinstance(group, Mapping):
                    continue
                name = sanitize(group.get("name"))
                terms = sorted(
                    {sanitize(term) for term in group.get("terms", []) if sanitize(term)},
                    key=str.casefold,
                )
                if name and terms:
                    routes.append({
                        "name": name,
                        "kind": kind,
                        "system_level": "research-topic",
                        "terms": terms,
                    })
    routes.sort(key=lambda route: (route["kind"], route["name"].casefold()))
    protocol_id = sanitize(protocol.get("protocol_id"))
    return {
        "schema_version": PROFILE_SCHEMA_VERSION,
        "profile_id": f"radar-{protocol_id}",
        "status": "draft",
        "display_name": "Lithium Battery Radar / 文献雷达",
        "finder_protocol_id": protocol_id,
        "finder_protocol_sha256": sanitize(
            (protocol.get("confirmation") or {}).get("protocol_hash")
        ),
        "cadence": "weekly",
        "lookback_days": 7,
        "candidate_limit": 30,
        "digest_limit": 5,
        "topic_routes": routes,
        "priority_rules": {
            "score_caps": dict(SCORE_CAPS),
            "engineering_terms": list(DEFAULT_ENGINEERING_TERMS),
            "journal_tier_is_evidence": False,
            "recalculate_total": True,
        },
        "reading_depth": {
            "allowed": ["metadata-only", "abstract-only", "full-text-available"],
            "default": "metadata-only",
            "result_claims_require_support": True,
        },
        "delivery": {
            "mode": "local-markdown",
            "language": "zh-CN",
            "raw_only": True,
            "external_messaging": False,
        },
    }


def _positive_int(profile: Mapping[str, Any], field: str, *, maximum: int) -> int:
    value = profile.get(field)
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= maximum:
        raise ValueError(f"radar profile {field} must be an integer from 1 to {maximum}")
    return value


def validate_profile(profile: Mapping[str, Any], *, require_confirmed: bool) -> dict[str, Any]:
    """Validate the public Radar profile and return a detached dictionary."""

    if profile.get("schema_version") != PROFILE_SCHEMA_VERSION:
        raise ValueError(f"unsupported radar profile schema: {profile.get('schema_version')}")
    for field in ("profile_id", "display_name", "finder_protocol_id", "finder_protocol_sha256", "cadence"):
        if not isinstance(profile.get(field), str) or not profile[field].strip():
            raise ValueError(f"radar profile {field} must be a non-empty string")
    if not re.fullmatch(r"[0-9a-f]{64}", str(profile["finder_protocol_sha256"])):
        raise ValueError("radar profile finder_protocol_sha256 must be a lowercase SHA-256 digest")
    status = profile.get("status")
    if require_confirmed and status not in PROFILE_STATUSES:
        raise ValueError("radar profile must have status confirmed or usable before run")
    if not require_confirmed and status not in PROFILE_STATUSES | {"draft"}:
        raise ValueError("radar profile status must be draft, confirmed, or usable")
    _positive_int(profile, "lookback_days", maximum=3660)
    candidates = _positive_int(profile, "candidate_limit", maximum=1000)
    digest = _positive_int(profile, "digest_limit", maximum=1000)
    if digest > candidates:
        raise ValueError("radar profile digest_limit cannot exceed candidate_limit")
    routes = profile.get("topic_routes")
    if not isinstance(routes, list) or not routes:
        raise ValueError("radar profile topic_routes must contain at least one route")
    route_names: set[str] = set()
    for index, route in enumerate(routes):
        if not isinstance(route, Mapping):
            raise ValueError(f"radar profile topic_routes[{index}] must be an object")
        name = str(route.get("name") or "").strip()
        terms = route.get("terms")
        if not name or name.casefold() in route_names:
            raise ValueError("radar profile topic route names must be non-empty and unique")
        route_names.add(name.casefold())
        if not isinstance(route.get("system_level"), str) or not route["system_level"].strip():
            raise ValueError(f"radar profile topic_routes[{index}].system_level must be non-empty")
        if not isinstance(terms, list) or not terms or any(not isinstance(term, str) or not term.strip() for term in terms):
            raise ValueError(f"radar profile topic_routes[{index}].terms must contain strings")
    rules = profile.get("priority_rules")
    if not isinstance(rules, Mapping) or rules.get("score_caps") != SCORE_CAPS:
        raise ValueError("radar profile priority score caps must match the deterministic engine")
    if rules.get("journal_tier_is_evidence") is not False or rules.get("recalculate_total") is not True:
        raise ValueError("radar profile must exclude journal tier and recalculate priority totals")
    terms = rules.get("engineering_terms")
    if not isinstance(terms, list) or any(not isinstance(term, str) for term in terms):
        raise ValueError("radar profile engineering_terms must be an array of strings")
    reading = profile.get("reading_depth")
    if not isinstance(reading, Mapping) or reading.get("result_claims_require_support") is not True:
        raise ValueError("radar profile reading_depth must require support for result claims")
    allowed = reading.get("allowed")
    if allowed != ["metadata-only", "abstract-only", "full-text-available"]:
        raise ValueError("radar profile reading_depth.allowed does not match the engine")
    delivery = profile.get("delivery")
    if not isinstance(delivery, Mapping) or delivery.get("raw_only") is not True:
        raise ValueError("radar profile delivery must be raw-only")
    if delivery.get("mode") != "local-markdown" or delivery.get("external_messaging") is not False:
        raise ValueError("radar profile delivery is limited to local Markdown without external messaging")
    return dict(profile)


def load_radar_profile(path: Path | None, *, require_confirmed: bool = True) -> dict[str, Any] | None:
    if path is None:
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read radar profile: {exc}") from exc
    if not isinstance(value, Mapping):
        raise ValueError("radar profile root must be an object")
    return validate_profile(value, require_confirmed=require_confirmed)


def protocol_context(
    args: argparse.Namespace, profile: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """Return a stable protocol identity for v0.3 and legacy tracking inputs."""

    if getattr(args, "protocol", None):
        protocol = load_protocol(args.protocol, args.finder_script)
        context = {
            "protocol_id": protocol["protocol_id"],
            "protocol_sha256": protocol["confirmation"]["protocol_hash"],
            "compiled_query_sha256": canonical_hash(protocol.get("compiled_queries", [])),
        }
        if profile and (
            profile["finder_protocol_id"] != context["protocol_id"]
            or profile["finder_protocol_sha256"] != context["protocol_sha256"]
        ):
            raise ValueError("radar profile does not match the supplied Finder protocol identity")
        return context
    if profile:
        return {
            "protocol_id": profile["finder_protocol_id"],
            "protocol_sha256": profile["finder_protocol_sha256"],
            "compiled_query_sha256": "",
        }
    if args.query:
        digest = sha256_bytes(args.query.encode("utf-8"))
        return {
            "protocol_id": f"legacy-{digest[:16]}",
            "protocol_sha256": "",
            "compiled_query_sha256": digest,
        }
    # v0.2 imports and provided ledgers had no stable scientific-boundary
    # identity. Keep that boundary empty so changing snapshots remain usable;
    # the first formal protocol run upgrades and locks the state.
    return {"protocol_id": "", "protocol_sha256": "", "compiled_query_sha256": ""}


def assert_state_protocol_compatible(
    state: Mapping[str, Any], incoming: Mapping[str, Any]
) -> None:
    """Reject cross-protocol state reuse before discovery or ledger merging."""

    existing_id = str(state.get("protocol_id") or "").strip()
    existing_hash = str(state.get("protocol_sha256") or "").strip()
    incoming_id = str(incoming.get("protocol_id") or "").strip()
    incoming_hash = str(incoming.get("protocol_sha256") or "").strip()
    if not existing_id and not existing_hash:
        return
    if existing_id != incoming_id:
        raise ValueError(
            f"tracker state belongs to protocol {existing_id or '[missing]'}, "
            f"not {incoming_id or '[legacy-empty]'}; use a different --state-dir"
        )
    if existing_hash and existing_hash != incoming_hash:
        raise ValueError(
            "tracker state protocol hash does not match the incoming protocol; "
            "use a different --state-dir"
        )


def assert_state_profile_compatible(
    state: Mapping[str, Any], profile: Mapping[str, Any] | None
) -> None:
    """Reject profile changes before discovery, output creation, or state writes."""

    existing_id = str(state.get("radar_profile_id") or "").strip()
    existing_hash = str(state.get("radar_profile_sha256") or "").strip()
    incoming_id = str((profile or {}).get("profile_id") or "").strip()
    incoming_hash = profile_hash(profile) if profile else ""
    if not existing_id and not existing_hash:
        return
    if existing_id != incoming_id or existing_hash != incoming_hash:
        raise ValueError(
            "tracker state belongs to a different radar profile; use a different --state-dir"
        )


def parse_as_of(value: str) -> dt.date:
    try:
        return dt.date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("--as-of must use YYYY-MM-DD") from exc


def canonicalize_multi_values(record: dict[str, str]) -> dict[str, str]:
    for field in ("metadata_source", "source_record_ids", "human_check", "source_errors"):
        values = {part.strip() for part in str(record.get(field, "")).split(";") if part.strip()}
        record[field] = "; ".join(sorted(values, key=str.casefold))
    return record


def normalize_current(records: Iterable[dict[str, str]], finder: ModuleType, as_of: dt.date) -> list[dict[str, str]]:
    normalized = finder.deduplicate(records)
    timestamp = f"{as_of.isoformat()}T00:00:00+00:00"
    for record in normalized:
        canonicalize_multi_values(record)
        record["retrieved_at"] = timestamp
    return normalized


def identity_keys(record: Mapping[str, str], finder: ModuleType) -> tuple[str, str]:
    doi = finder.normalize_doi(record.get("doi", ""))
    title = finder.normalize_key(record.get("title", ""))
    author = finder.author_key(record.get("first_author", "") or finder.first_author(record.get("authors", "")))
    return doi, f"{title}|{author}" if title and author else ""


def record_fingerprint(record: Mapping[str, str], finder: ModuleType) -> str:
    stable = {field: finder.normalize_space(record.get(field, "")) for field in FINGERPRINT_FIELDS}
    stable["doi"] = finder.normalize_doi(stable["doi"])
    return canonical_hash(stable)


def is_included(record: Mapping[str, str]) -> bool:
    return str(record.get("screening_decision", "")).strip().lower() in {"include", "included"}


def build_identity_index(records: Iterable[Mapping[str, str]], finder: ModuleType) -> tuple[dict[str, Mapping[str, str]], dict[str, Mapping[str, str]]]:
    by_doi: dict[str, Mapping[str, str]] = {}
    by_title: dict[str, Mapping[str, str]] = {}
    for record in records:
        doi, title = identity_keys(record, finder)
        if doi:
            by_doi[doi] = record
        if title:
            by_title[title] = record
    return by_doi, by_title


def find_match(record: Mapping[str, str], indexes: tuple[dict[str, Mapping[str, str]], dict[str, Mapping[str, str]]], finder: ModuleType) -> Mapping[str, str] | None:
    doi, title = identity_keys(record, finder)
    by_doi, by_title = indexes
    return (by_doi.get(doi) if doi else None) or (by_title.get(title) if title else None)


def sanitize(value: Any) -> str:
    text = str(value or "")
    text = re.sub(r"https?://[^/@\s]+:[^/@\s]+@", "https://[redacted]@", text, flags=re.I)
    text = re.sub(r"(?i)(api[-_ ]?key|token|password|secret)(\s*[=:]\s*)[^\s,;]+", r"\1\2[redacted]", text)
    return text.strip()


def parse_finder_status(completed: subprocess.CompletedProcess[str], snapshot_dir: Path) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    for line in reversed(completed.stdout.splitlines()):
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            summary = value
            break
    errors: list[dict[str, str]] = []
    status_path = snapshot_dir / "07-source-status.json"
    if status_path.exists():
        try:
            status_payload = json.loads(status_path.read_text(encoding="utf-8"))
            source_entries = status_payload.get("sources", [])
            for entry in source_entries:
                availability = sanitize(entry.get("availability"))
                source_status = sanitize(entry.get("status")) or {
                    "available": "success" if int(entry.get("hits") or 0) else "zero-results",
                    "partial": "partial",
                    "unavailable": "failed",
                    "not-checked": "not-configured",
                }.get(availability, "not-configured")
                if source_status in {"failed", "partial"}:
                    structured_errors = entry.get("errors") if isinstance(entry.get("errors"), list) else []
                    added_structured = False
                    for error in structured_errors:
                        if not isinstance(error, Mapping):
                            continue
                        added_structured = True
                        errors.append({
                            "source": sanitize(entry.get("source")) or "unknown",
                            "status": source_status,
                            "error": sanitize(error.get("message")) or source_status,
                            "code": sanitize(error.get("code")),
                            "type": sanitize(error.get("type")),
                            "retryable": error.get("retryable") if isinstance(error.get("retryable"), bool) else None,
                            "attempts": error.get("attempts") if isinstance(error.get("attempts"), int) else None,
                            "http_status": error.get("http_status") if isinstance(error.get("http_status"), int) else None,
                            "stage": sanitize(error.get("stage")),
                            "page": error.get("page") if isinstance(error.get("page"), int) else None,
                        })
                    if added_structured:
                        continue
                    failures = entry.get("failures") or [availability]
                    errors.extend(
                        {
                            "source": sanitize(entry.get("source")) or "unknown",
                            "status": source_status,
                            "error": sanitize(failure),
                        }
                        for failure in failures
                    )
        except (OSError, json.JSONDecodeError, TypeError):
            errors.append({"source": "Finder source status", "status": "failed", "error": "invalid 07-source-status.json"})
    feedback = snapshot_dir / "05-tryout-feedback.md"
    in_errors = False
    if feedback.exists() and not status_path.exists():
        for line in feedback.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.strip() == "## Source errors":
                in_errors = True
                continue
            if in_errors and line.startswith("## "):
                in_errors = False
            if in_errors and line.startswith("- "):
                source, _, error = line[2:].partition(":")
                errors.append({"source": sanitize(source) or "unknown", "status": "failed", "error": sanitize(error)})
    if completed.returncode and not errors:
        errors.append({"source": "Finder", "status": "failed", "error": sanitize(completed.stderr) or f"exit code {completed.returncode}"})
    records = int(summary.get("records", 0) or 0)
    overall = "partial" if errors and records else "failed" if errors else "ok"
    return {"overall_status": overall, "records": records, "entries": errors or [{"source": "Finder", "status": "success"}]}


def run_finder(args: argparse.Namespace, snapshot_dir: Path) -> tuple[Path, dict[str, Any]]:
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    protocol_mode = bool(getattr(args, "protocol", None))
    if protocol_mode:
        # Finder executes the validated protocol found in its output directory.
        (snapshot_dir / "search-protocol.json").write_bytes(args.protocol.read_bytes())
    command = [
        sys.executable, str(args.finder_script), "run",
        "--output-dir", str(snapshot_dir),
        "--journal-profile", str(args.journal_profile),
        "--warning-profile", str(args.warning_profile),
        "--skip-download",
    ]
    if not protocol_mode:
        command.extend(("--limit", str(args.limit if args.limit is not None else 50)))
        # A configured Tracker run is an explicit request to execute its saved
        # legacy query/import boundary; Finder v0.3.1 no longer confirms quick
        # searches implicitly.
        command.append("--confirm-scope")
    if not protocol_mode and args.query:
        command.extend(("--query", args.query))
    if not protocol_mode and args.inputs:
        command.append("--input")
        command.extend(str(path) for path in args.inputs)
        if args.query:
            command.append("--search-with-import")
    if not protocol_mode and args.format != "auto":
        command.extend(("--format", args.format))
    if not protocol_mode and args.from_year is not None:
        command.extend(("--from-year", str(args.from_year)))
    if not protocol_mode and args.to_year is not None:
        command.extend(("--to-year", str(args.to_year)))
    if not protocol_mode and args.strict_only:
        command.append("--strict-only")
    if args.offline_fixture:
        command.extend(("--offline-fixture", str(args.offline_fixture)))
    completed = subprocess.run(command, text=True, capture_output=True, check=False)
    return snapshot_dir / "02-paper-ledger.csv", parse_finder_status(completed, snapshot_dir)


def load_state(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"schema_version": SCHEMA_VERSION, "records": [], "runs": []}
    state = json.loads(path.read_text(encoding="utf-8"))
    if state.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"Unsupported tracker state schema: {state.get('schema_version')}")
    if not isinstance(state.get("records"), list) or not isinstance(state.get("runs"), list):
        raise ValueError("Tracker state records and runs must be lists")
    return state


def state_meta_indexes(state: Mapping[str, Any]) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    by_id, by_doi, by_title = {}, {}, {}
    for meta in state.get("records", []):
        by_id[meta.get("record_id", "")] = meta
        if meta.get("doi"):
            by_doi[meta["doi"]] = meta
        title_identity = f"{meta.get('title_key', '')}|{meta.get('author_key', '')}"
        if title_identity != "|":
            by_title[title_identity] = meta
    return by_id, by_doi, by_title


def find_meta(record: Mapping[str, str], indexes: tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, dict[str, Any]]], finder: ModuleType) -> dict[str, Any] | None:
    by_id, by_doi, by_title = indexes
    doi, title = identity_keys(record, finder)
    return by_id.get(record.get("record_id", "")) or (by_doi.get(doi) if doi else None) or (by_title.get(title) if title else None)


def merge_snapshot(
    prior: list[dict[str, str]], current: list[dict[str, str]], state: dict[str, Any],
    finder: ModuleType, as_of: dt.date,
) -> tuple[list[dict[str, str]], list[dict[str, str]], list[dict[str, str]], list[dict[str, Any]]]:
    prior_indexes = build_identity_index(prior, finder)
    meta_indexes = state_meta_indexes(state)
    current_indexes = build_identity_index(current, finder)
    merged = finder.deduplicate([*current, *prior])
    new_records: list[dict[str, str]] = []
    updated_records: list[dict[str, str]] = []
    next_meta: list[dict[str, Any]] = []
    date = as_of.isoformat()

    for record in merged:
        canonicalize_multi_values(record)
        old_record = find_match(record, prior_indexes, finder)
        old_meta = find_meta(old_record or record, meta_indexes, finder)
        present = find_match(record, current_indexes, finder) is not None
        if old_record:
            record["record_id"] = old_record.get("record_id") or record.get("record_id", "")
            if old_record.get("full_text_path") and not record.get("full_text_path"):
                record["full_text_path"] = old_record["full_text_path"]
            if old_record.get("full_text_status") and record.get("full_text_status") in {"", "not-requested"}:
                record["full_text_status"] = old_record["full_text_status"]
        fingerprint = record_fingerprint(record, finder)
        is_new = old_record is None and present
        is_updated = bool(old_record and present and fingerprint != record_fingerprint(old_record, finder))
        if is_new and is_included(record):
            new_records.append(record)
        elif is_updated and (is_included(record) or (old_record is not None and is_included(old_record))):
            updated_records.append(record)
        doi, title_identity = identity_keys(record, finder)
        title_key, _, author_key = title_identity.partition("|")
        first_seen = (old_meta or {}).get("first_seen", date)
        last_seen = date if present else (old_meta or {}).get("last_seen", first_seen)
        last_change = date if is_new or is_updated else (old_meta or {}).get("last_change", first_seen)
        next_meta.append({
            "record_id": record.get("record_id", ""), "doi": doi,
            "title_key": title_key, "author_key": author_key,
            "first_seen": first_seen, "last_seen": last_seen,
            "last_change": last_change, "fingerprint": fingerprint,
            "was_included": bool(
                is_included(record)
                or (old_record is not None and is_included(old_record))
                or (old_meta or {}).get("was_included")
            ),
        })
    key = lambda row: (row.get("doi", ""), finder.normalize_key(row.get("title", "")), row.get("record_id", ""))
    return sorted(merged, key=key), sorted(new_records, key=key), sorted(updated_records, key=key), sorted(next_meta, key=lambda row: row["record_id"])


def report_rows(records: list[dict[str, str]], metas: list[dict[str, Any]], start: dt.date, end: dt.date) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    by_id = {record.get("record_id", ""): record for record in records}
    new_rows, updated_rows = [], []
    for meta in metas:
        first = dt.date.fromisoformat(meta["first_seen"])
        changed = dt.date.fromisoformat(meta["last_change"])
        record = by_id.get(meta["record_id"])
        if record is None or not (is_included(record) or meta.get("was_included")):
            continue
        if start <= first <= end:
            new_rows.append(record)
        elif start <= changed <= end:
            updated_rows.append(record)
    return new_rows, updated_rows


def md_cell(value: Any) -> str:
    return str(value or "").replace("|", "\\|").replace("\n", " ").strip()


def _record_value(record: Mapping[str, str], *names: str) -> str:
    for name in names:
        value = str(record.get(name, "") or "").strip()
        if value:
            return value
    return ""


def _bounded_number(value: Any, cap: int) -> int:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = 0.0
    if not math.isfinite(number):
        number = 0.0
    return max(0, min(cap, round(number)))


def reading_depth(record: Mapping[str, str]) -> str:
    fulltext = _record_value(record, "full_text_status", "fulltext_status").casefold()
    if fulltext in {"downloaded-validated", "downloaded", "open_access_downloaded"}:
        return "full-text-available"
    if _record_value(record, "abstract"):
        return "abstract-only"
    return "metadata-only"


def matched_route(
    record: Mapping[str, str], profile: Mapping[str, Any] | None
) -> tuple[str, str]:
    if not profile:
        groups = _record_value(record, "matched_topic_groups")
        return (groups.split(";")[0].strip() if groups else "待归类", "研究主题")
    text = " ".join(
        _record_value(record, field)
        for field in ("title", "abstract", "author_keywords", "concepts", "topic_tags")
    ).casefold()
    for route in profile.get("topic_routes", []):
        if any(str(term).casefold() in text for term in route.get("terms", [])):
            return str(route["name"]), str(route["system_level"])
    return "待归类", "研究主题"


def score_record(
    record: Mapping[str, str], profile: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """Calculate capped integer priorities without journal-derived evidence."""

    relevance = _record_value(record, "relevance_score")
    try:
        normalized_relevance = float(relevance)
    except ValueError:
        normalized_relevance = math.nan
    if math.isfinite(normalized_relevance):
        topic = _bounded_number(
            normalized_relevance * SCORE_CAPS["topic"], SCORE_CAPS["topic"]
        )
    else:
        topic = {
            "high": 40, "medium": 28, "low": 12, "unclear": 0,
        }.get(_record_value(record, "topic_relevance").casefold(), 0)

    depth = reading_depth(record)
    validation = {"metadata-only": 4, "abstract-only": 12, "full-text-available": 16}[depth]
    if _record_value(record, "quality_status").casefold() == "clear":
        validation += 2
    if _record_value(record, "publication_status").casefold() == "normal":
        validation += 2
    validation = _bounded_number(validation, SCORE_CAPS["validation_maturity"])

    abstract = _record_value(record, "abstract")
    metric = 0
    if abstract:
        metric += 3
        if re.search(r"\b\d+(?:\.\d+)?\b", abstract):
            metric += 4
        if re.search(r"(?i)(?:%|°c|\b(?:mah|wh|kw|mw|a|v|pa|mpa|s|h|cycle)s?\b)", abstract):
            metric += 4
        if re.search(r"(?i)\b(result|show|demonstrat|improv|reduc|increas|achiev|outperform|retain)", abstract):
            metric += 4
    metric = _bounded_number(metric, SCORE_CAPS["metric_completeness"])

    rules = (profile or {}).get("priority_rules", {})
    engineering_terms = rules.get("engineering_terms", list(DEFAULT_ENGINEERING_TERMS))
    searchable = " ".join(
        _record_value(record, field)
        for field in ("title", "abstract", "author_keywords", "concepts", "topic_tags")
    ).casefold()
    engineering_hits = sorted({
        str(term).strip()
        for term in engineering_terms
        if str(term).strip() and str(term).casefold() in searchable
    }, key=str.casefold)
    engineering = _bounded_number(len(engineering_hits) * 5, SCORE_CAPS["engineering_relevance"])
    try:
        seed_similarity = float(_record_value(record, "seed_similarity") or 0)
    except ValueError:
        seed_similarity = 0.0
    seed = _bounded_number(seed_similarity * SCORE_CAPS["seed_relation"], SCORE_CAPS["seed_relation"])
    dimensions = {
        "topic": topic,
        "validation_maturity": validation,
        "metric_completeness": metric,
        "engineering_relevance": engineering,
        "seed_relation": seed,
    }
    dimensions = {
        name: _bounded_number(value, SCORE_CAPS[name]) for name, value in dimensions.items()
    }
    total = sum(dimensions.values())
    band = "高优先" if total >= 75 else "中优先" if total >= 50 else "观察" if total >= 25 else "低优先"
    reasons: list[str] = []
    if topic >= 30:
        reasons.append("主题匹配较强")
    elif topic:
        reasons.append("主题匹配有限")
    else:
        reasons.append("主题证据不足")
    reasons.append({
        "metadata-only": "当前仅有元数据",
        "abstract-only": "已获得摘要层证据",
        "full-text-available": "已有全文可供人工核验",
    }[depth])
    if metric >= 11:
        reasons.append("摘要含定量条件或结果线索")
    if engineering_hits:
        reasons.append("命中工程相关信号")
    if seed:
        reasons.append("与种子文献存在关联")
    return {"dimensions": dimensions, "total": total, "band": band, "reasons": reasons}


def _abstract_sentences(record: Mapping[str, str]) -> list[str]:
    abstract = _record_value(record, "abstract")
    return [part.strip() for part in re.split(r"(?<=[.!?。！？])\s+", abstract) if part.strip()]


def _first_sentence_matching(sentences: list[str], pattern: str) -> str:
    regex = re.compile(pattern, re.I)
    return next((sentence for sentence in sentences if regex.search(sentence)), "")


def radar_card(
    record: Mapping[str, str], profile: Mapping[str, Any] | None
) -> list[str]:
    score = score_record(record, profile)
    route, system_level = matched_route(record, profile)
    depth = reading_depth(record)
    depth_label = {
        "metadata-only": "仅元数据",
        "abstract-only": "仅摘要",
        "full-text-available": "全文已就绪，尚未由雷达自动解读",
    }[depth]
    groups = _record_value(record, "matched_topic_groups", "matched_keywords", "topic_tags")
    why = f"命中 {groups}" if groups else "已由 Finder 纳入，但当前主题命中说明有限"
    sentences = _abstract_sentences(record)
    method = _first_sentence_matching(
        sentences,
        r"\b(method|experiment|simulat|model|measure|characteri|test|fabricat|synthesi|evaluate|investigat)",
    )
    result = _first_sentence_matching(
        sentences,
        r"(?:\b\d+(?:\.\d+)?\b|\bresult|show|demonstrat|improv|reduc|increas|achiev|outperform|retain)",
    )
    if depth == "metadata-only":
        method_text = "未确认；当前记录没有摘要或全文证据。"
        result_text = "未确认；元数据不能支持科学结果陈述。"
    else:
        method_text = f"摘要提及：{method}" if method else "摘要未清楚说明方法，需阅读全文核验。"
        result_text = (
            f"摘要层面支持：{result}（仍需全文核验条件与边界。）"
            if result else "摘要未提供可稳妥复述的结果，暂不作科学结论。"
        )
    limitations = []
    if depth != "full-text-available":
        limitations.append("证据深度有限")
    quality = _record_value(record, "quality_alert", "human_check", "source_errors")
    if quality:
        limitations.append(quality)
    if not limitations:
        limitations.append("雷达未自动解读全文，结论仍需研究者核验")
    next_step = {
        "metadata-only": "先核对摘要与文献类型，再决定是否阅读全文。",
        "abstract-only": "围绕方法、边界条件和定量结果做定向全文核验。",
        "full-text-available": "由研究者选择是否开展定向全文阅读；雷达不会自动调用下游 Skill。",
    }[depth]
    title = md_cell(_record_value(record, "title") or "题名缺失")
    doi = md_cell(_record_value(record, "doi"))
    journal = md_cell(_record_value(record, "journal"))
    details = " · ".join(part for part in (journal, f"DOI {doi}" if doi else "") if part)
    return [
        f"### {title}", "", details,
        f"- 优先级：{score['band']}；原因：{'；'.join(score['reasons'])}",
        f"- 相关性：{md_cell(why)}",
        f"- 路线 / 系统层级：{md_cell(route)} / {md_cell(system_level)}",
        f"- 方法：{md_cell(method_text)}",
        f"- 确认结果：{md_cell(result_text)}",
        f"- 阅读深度：{depth_label}",
        f"- 局限：{md_cell('；'.join(limitations))}",
        f"- 下一步：{next_step}", "",
    ]


def render_radar_index(
    as_of: dt.date, new_records: list[dict[str, str]], updated_records: list[dict[str, str]],
    source_status: Mapping[str, Any], profile: Mapping[str, Any] | None,
) -> str:
    candidates = list({record.get("record_id", "") or canonical_hash(record): record for record in [*new_records, *updated_records]}.values())
    ranked = sorted(
        candidates,
        key=lambda record: (
            -score_record(record, profile)["total"],
            _record_value(record, "title").casefold(),
            _record_value(record, "doi"),
        ),
    )
    candidate_limit = int((profile or {}).get("candidate_limit", 30))
    digest_limit = int((profile or {}).get("digest_limit", 5))
    selected_candidates = ranked[:candidate_limit]
    digest = selected_candidates[:digest_limit]
    coverage_limited = source_status.get("overall_status") in {"partial", "failed"}
    count_prefix = "已确认" if coverage_limited else "本轮"
    lines = [
        "# Lithium Battery Radar / 文献雷达", "",
        f"- 更新日期：{as_of.isoformat()}",
        f"- {count_prefix}候选：{len(selected_candidates)} 篇",
        f"- {count_prefix}重点阅读：{len(digest)} 篇", "",
    ]
    if coverage_limited:
        lines.extend((
            "> 来源失败不等于零结果；既有记录已保留，本期内容可能不完整。", "",
        ))
    if not digest:
        message = (
            "来源异常，本轮无法完整判断是否存在新增或更新；当前没有可确认的重点文献。"
            if coverage_limited else "本轮来源正常，没有需要新增或更新的重点文献。"
        )
        lines.extend((message, ""))
    else:
        lines.extend(("## 重点文献", ""))
        for record in digest:
            lines.extend(radar_card(record, profile))
    lines.extend((
        "## 使用边界", "",
        "本页只整理本轮公开元数据与摘要线索，不自动下载全文、不自动调用阅读工具，也不向外部消息平台发送内容。", "",
    ))
    return "\n".join(lines)


def render_delta_report(
    title: str, start: dt.date, end: dt.date, records: list[dict[str, str]],
    metas: list[dict[str, Any]], source_status: Mapping[str, Any],
) -> str:
    new_rows, updated_rows = report_rows(records, metas, start, end)
    status_label = {"ok": "正常", "partial": "部分来源异常", "failed": "失败"}.get(
        str(source_status.get("overall_status", "unknown")), "未知"
    )
    lines = [
        f"# {title}", "", f"- 时间范围：{start.isoformat()} 至 {end.isoformat()}",
        f"- 新增文献：{len(new_rows)}", f"- 更新文献：{len(updated_rows)}",
        f"- 最近来源状态：{status_label}", "",
    ]
    for heading, rows in (("新增文献", new_rows), ("更新文献", updated_rows)):
        lines.extend((f"## {heading}", ""))
        if not rows:
            lines.extend(("无。", ""))
            continue
        lines.extend(("| 题名 | DOI | 期刊 | 筛选决定 |", "| --- | --- | --- | --- |"))
        for row in rows:
            lines.append(f"| {md_cell(row.get('title'))} | {md_cell(row.get('doi'))} | {md_cell(row.get('journal'))} | {md_cell(row.get('screening_decision'))} |")
        lines.append("")
    failed = [
        entry for entry in source_status.get("entries", [])
        if entry.get("status") in {"partial", "failed"}
    ]
    if failed:
        lines.extend(("## 来源异常", "", "来源失败不等于零结果；既有记录已保留，本期内容可能不完整。", ""))
        lines.extend(f"- {md_cell(entry.get('source'))}: {md_cell(entry.get('error'))}" for entry in failed)
        lines.append("")
    return "\n".join(lines)


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def atomic_write_ledger(path: Path, records: list[dict[str, str]], finder: ModuleType) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    finder.write_ledger(temporary, records)
    temporary.replace(path)


def update_state(
    state: dict[str, Any], metas: list[dict[str, Any]], records: list[dict[str, str]],
    args: argparse.Namespace, source_status: Mapping[str, Any], as_of: dt.date,
) -> dict[str, Any]:
    input_hashes = [{"name": path.name, "sha256": sha256_file(path)} for path in sorted(args.inputs, key=lambda p: p.name)]
    if args.current_ledger:
        input_hashes.append({"name": args.current_ledger.name, "sha256": sha256_file(args.current_ledger)})
    if args.offline_fixture:
        input_hashes.append({"name": args.offline_fixture.name, "sha256": sha256_file(args.offline_fixture)})
    profile = getattr(args, "radar_profile", None)
    protocol = protocol_context(args, profile)
    run_basis = {
        "as_of": as_of.isoformat(),
        "protocol_id": protocol["protocol_id"],
        "protocol_sha256": protocol["protocol_sha256"],
        "query_sha256": protocol["compiled_query_sha256"],
        "inputs": input_hashes, "journal_profile_sha256": sha256_file(args.journal_profile),
        "warning_profile_sha256": sha256_file(args.warning_profile),
        "finder_script_sha256": sha256_file(args.finder_script),
        "finder_options": {
            "format": args.format,
            "from_year": args.from_year,
            "to_year": args.to_year,
            "strict_only": args.strict_only,
            "limit": None if args.protocol else (args.limit if args.limit is not None else 50),
        },
    }
    run = {
        "run_id": canonical_hash(run_basis)[:16], **run_basis,
        "source_status": source_status.get("overall_status", "unknown"),
        "record_count": len(records),
    }
    runs = [existing for existing in state.get("runs", []) if existing.get("run_id") != run["run_id"]]
    runs.append(run)
    result = {
        "schema_version": SCHEMA_VERSION, "updated_through": as_of.isoformat(),
        "protocol_id": protocol["protocol_id"],
        "protocol_sha256": protocol["protocol_sha256"],
        "journal_profile_sha256": run_basis["journal_profile_sha256"],
        "warning_profile_sha256": run_basis["warning_profile_sha256"],
        "records": metas,
        "runs": sorted(
            runs,
            key=lambda item: (
                item.get("as_of", ""),
                json.dumps(item.get("finder_options", {}), sort_keys=True),
                item.get("run_id", ""),
            ),
        ),
    }
    if profile:
        result["radar_profile_id"] = profile["profile_id"]
        result["radar_profile_sha256"] = profile_hash(profile)
    return result


def write_run_outputs(
    output_dir: Path, records: list[dict[str, str]], new_records: list[dict[str, str]],
    updated_records: list[dict[str, str]], metas: list[dict[str, Any]],
    source_status: dict[str, Any], finder: ModuleType, as_of: dt.date,
    profile: Mapping[str, Any] | None = None,
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    summary = [
        "# Lithium Battery Radar / 文献雷达", "", f"- 更新日期：{as_of.isoformat()}",
        f"- 累计筛选记录：{len(records)}",
        f"- 当前纳入文献：{sum(is_included(record) for record in records)}",
        f"- 本轮新增纳入：{len(new_records)}",
        f"- 本轮更新：{len(updated_records)}",
        f"- 来源状态：{source_status.get('overall_status', 'unknown')}",
        "- 去重顺序：DOI，其次为规范化题名与第一作者",
    ]
    atomic_write_text(output_dir / "00-run-summary.md", "\n".join(summary) + "\n")
    atomic_write_ledger(output_dir / "01-new-papers.csv", new_records, finder)
    atomic_write_ledger(output_dir / "02-updated-papers.csv", updated_records, finder)
    week_start = as_of - dt.timedelta(days=6)
    month_start = as_of.replace(day=1)
    atomic_write_text(output_dir / "03-weekly-report.md", render_delta_report("每周文献动态", week_start, as_of, records, metas, source_status))
    atomic_write_text(output_dir / "04-monthly-report.md", render_delta_report("每月文献动态", month_start, as_of, records, metas, source_status))
    atomic_write_text(output_dir / "05-source-status.json", json.dumps(source_status, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
    atomic_write_text(
        output_dir / "index.md",
        render_radar_index(as_of, new_records, updated_records, source_status, profile),
    )


def plan_command(args: argparse.Namespace) -> int:
    if not args.protocol.is_file():
        raise SystemExit(f"required file not found: {args.protocol}")
    if not args.finder_script.is_file():
        raise SystemExit(f"required file not found: {args.finder_script}")
    protocol = load_protocol(args.protocol, args.finder_script)
    profile = draft_profile(protocol)
    validate_profile(profile, require_confirmed=False)
    output_path = args.output_dir / "radar-profile.json"
    atomic_write_text(
        output_path,
        json.dumps(profile, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
    )
    print(json.dumps({"status": "draft", "profile": str(output_path)}, ensure_ascii=False, sort_keys=True))
    return 0


def run_command(args: argparse.Namespace) -> int:
    if args.current_ledger and (args.protocol or args.query or args.inputs or args.offline_fixture):
        raise SystemExit("--current-ledger cannot be combined with discovery or import inputs")
    if not args.current_ledger and not (args.protocol or args.query or args.inputs or args.offline_fixture):
        raise SystemExit("run requires --protocol, --query, --input, --offline-fixture, or --current-ledger")
    if args.protocol:
        overrides = [
            flag for flag, enabled in (
                ("--input", bool(args.inputs)),
                ("--format", args.format != "auto"),
                ("--from-year", args.from_year is not None),
                ("--to-year", args.to_year is not None),
                ("--strict-only", args.strict_only),
                ("--limit", args.limit is not None),
            )
            if enabled
        ]
        if overrides:
            raise SystemExit(
                "--protocol does not accept scientific overrides: " + ", ".join(overrides)
            )
    if args.profile and (args.query or args.inputs):
        raise SystemExit("--profile requires a Finder protocol identity and cannot be combined with legacy query/import mode")
    if args.profile and not (args.protocol or args.current_ledger):
        raise SystemExit("--profile requires --protocol or --current-ledger")
    if args.from_year and args.to_year and args.from_year > args.to_year:
        raise SystemExit("--from-year cannot be later than --to-year")
    for path in (args.finder_script, args.journal_profile, args.warning_profile, args.protocol, args.profile):
        if path is None:
            continue
        if not path.is_file():
            raise SystemExit(f"required file not found: {path}")
    try:
        profile = load_radar_profile(args.profile)
        protocol = protocol_context(args, profile)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    args.radar_profile = profile
    as_of = args.as_of
    state_path = args.state_dir / "tracker-state.json"
    ledger_path = args.state_dir / "paper-ledger.csv"
    state = load_state(state_path)
    try:
        assert_state_protocol_compatible(state, protocol)
        assert_state_profile_compatible(state, profile)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    finder = load_finder(args.finder_script)
    prior = finder.read_ledger(ledger_path) if ledger_path.exists() else []

    if args.current_ledger:
        current_path = args.current_ledger
        source_status = {"overall_status": "ok", "records": 0, "entries": [{"source": "provided-ledger", "status": "success"}]}
        current = finder.read_ledger(current_path)
        source_status["records"] = len(current)
    else:
        with tempfile.TemporaryDirectory(prefix="lbr-tracker-") as temporary:
            current_path, source_status = run_finder(args, Path(temporary))
            current = finder.read_ledger(current_path) if current_path.exists() else []
    current = normalize_current(current, finder, as_of)
    record_errors = sorted({sanitize(record.get("source_errors")) for record in current if record.get("source_errors")})
    for error in record_errors:
        source_status["entries"].append({"source": "record-metadata", "status": "partial", "error": error})
    if record_errors and source_status["overall_status"] == "ok":
        source_status["overall_status"] = "partial"

    records, new_records, updated_records, metas = merge_snapshot(prior, current, state, finder, as_of)
    next_state = update_state(state, metas, records, args, source_status, as_of)
    write_run_outputs(
        args.output_dir, records, new_records, updated_records, metas,
        source_status, finder, as_of, profile
    )
    args.state_dir.mkdir(parents=True, exist_ok=True)
    atomic_write_ledger(ledger_path, records, finder)
    atomic_write_text(state_path, json.dumps(next_state, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
    print(json.dumps({
        "status": source_status["overall_status"], "records": len(records),
        "new": len(new_records), "updated": len(updated_records),
        "protocol_id": protocol["protocol_id"],
        "state_dir": str(args.state_dir), "output_dir": str(args.output_dir),
    }, ensure_ascii=False, sort_keys=True))
    return 1 if source_status["overall_status"] == "failed" and not current else 0


def validate_command(args: argparse.Namespace) -> int:
    finder = load_finder(args.finder_script)
    missing = [name for name in OUTPUT_FILES if not (args.output_dir / name).is_file()]
    issues: list[str] = []
    state_path = args.state_dir / "tracker-state.json"
    ledger_path = args.state_dir / "paper-ledger.csv"
    try:
        state = load_state(state_path)
    except Exception as exc:
        state = {}
        issues.append(f"invalid tracker-state.json: {exc}")
    if not ledger_path.is_file():
        issues.append("missing paper-ledger.csv")
    else:
        report = finder.validate_ledger(ledger_path)
        if not report["valid"]:
            issues.append(f"invalid cumulative ledger: {report}")
    for name in ("01-new-papers.csv", "02-updated-papers.csv"):
        path = args.output_dir / name
        if path.is_file():
            report = finder.validate_ledger(path)
            if not report["valid"]:
                issues.append(f"invalid {name}: {report}")
    status_path = args.output_dir / "05-source-status.json"
    if status_path.is_file():
        try:
            status = json.loads(status_path.read_text(encoding="utf-8"))
            if status.get("overall_status") not in {"ok", "partial", "failed"}:
                issues.append("invalid source overall_status")
            invalid_entries = [
                entry for entry in status.get("entries", [])
                if entry.get("status") not in {
                    "success", "zero-results", "partial", "failed", "skipped", "not-configured"
                }
            ]
            if invalid_entries:
                issues.append("invalid source entry status")
        except Exception as exc:
            issues.append(f"invalid source status: {exc}")
    result = {"valid": not missing and not issues, "missing_outputs": missing, "issues": issues, "state_records": len(state.get("records", []))}
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2))
    return 0 if result["valid"] else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    plan = subparsers.add_parser("plan", help="Draft a deterministic Radar monitoring profile")
    plan.add_argument("--protocol", type=Path, required=True)
    plan.add_argument("--output-dir", type=Path, required=True)
    plan.add_argument("--finder-script", type=Path, default=default_finder_path())
    run = subparsers.add_parser("run", help="Update persistent tracker state and write delta reports")
    input_mode = run.add_mutually_exclusive_group()
    input_mode.add_argument("--protocol", type=Path)
    input_mode.add_argument("--query")
    run.add_argument("--input", dest="inputs", type=Path, action="append", default=[])
    run.add_argument("--format", choices=("auto", "tabular", "csv", "tsv", "ris", "bibtex", "wos", "scopus"), default="auto")
    run.add_argument("--current-ledger", type=Path)
    run.add_argument("--offline-fixture", type=Path, help=argparse.SUPPRESS)
    run.add_argument("--profile", type=Path, help="Confirmed radar-profile.json created by plan")
    run.add_argument("--state-dir", type=Path, required=True)
    run.add_argument("--output-dir", type=Path, required=True)
    run.add_argument("--finder-script", type=Path, default=default_finder_path())
    run.add_argument("--journal-profile", type=Path, default=default_shared_path("journal-pool.csv"))
    run.add_argument("--warning-profile", type=Path, default=default_shared_path("warning-journals.csv"))
    run.add_argument("--from-year", type=int)
    run.add_argument("--to-year", type=int)
    run.add_argument("--strict-only", action="store_true")
    run.add_argument("--limit", type=int)
    run.add_argument("--as-of", type=parse_as_of, default=dt.date.today())
    validate = subparsers.add_parser("validate", help="Validate persistent state and one run output")
    validate.add_argument("--state-dir", type=Path, required=True)
    validate.add_argument("--output-dir", type=Path, required=True)
    validate.add_argument("--finder-script", type=Path, default=default_finder_path())
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "plan":
        return plan_command(args)
    if args.command == "run":
        return run_command(args)
    return validate_command(args)


if __name__ == "__main__":
    raise SystemExit(main())
