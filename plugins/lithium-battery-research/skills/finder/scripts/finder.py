#!/usr/bin/env python3
"""Search, import, deduplicate, and screen lithium-battery research papers.

The module intentionally uses only the Python standard library.  Network tests can
inject a custom ``http_get`` callable; the command-line interface uses urllib.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import ipaddress
import json
import re
import shutil
import sys
import tempfile
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

try:
    from . import dedup as dedup_engine
    from . import finder_schema, protocol as search_protocol, quality, relevance, run_state
    from .preflight import PUBLIC_PREFLIGHT_ENDPOINTS, preflight_sources
    from .source_runtime import CheckpointStore, RetryingHttp, SourceRunReport, run_paginated
except ImportError:  # Support direct execution and importlib-based tests.
    script_directory = str(Path(__file__).resolve().parent)
    if script_directory not in sys.path:
        sys.path.insert(0, script_directory)
    import dedup as dedup_engine
    import finder_schema
    import protocol as search_protocol
    import quality
    import relevance
    import run_state
    from preflight import PUBLIC_PREFLIGHT_ENDPOINTS, preflight_sources
    from source_runtime import CheckpointStore, RetryingHttp, SourceRunReport, run_paginated

try:
    from . import citation_expansion, journal_review_html, journal_workspace, review_html
except ImportError:
    import citation_expansion
    import journal_review_html
    import journal_workspace
    import review_html

shared_directory = str(Path(__file__).resolve().parents[3] / "shared")
if shared_directory not in sys.path:
    sys.path.insert(0, shared_directory)
import workflow_consent


INTERNAL_FIELDS = [
    "record_id", "title", "doi", "authors", "first_author", "journal",
    "journal_issn_eissn", "publication_date", "document_type", "pool_tier",
    "candidate_zone", "warning_list_status", "warning_list_match_edition",
    "topic_tags", "screening_decision", "reason_code", "screening_reason",
    "metadata_source", "source_record_ids", "retrieved_at", "oa_status",
    "pdf_url", "full_text_status", "full_text_path", "human_check",
    "source_errors", "abstract", "author_keywords", "concepts", "publisher_type",
    "subtype", "document_type_confidence", "document_type_evidence",
    "matched_topic_groups", "matched_keywords", "topic_relevance", "evidence_level",
    "relevance_score", "publication_status", "quality_status", "quality_alert",
    "replacement_doi", "source_tier", "source_count", "ranking_mode",
    "citation_count", "seed_similarity", "rank_score",
    "openalex_type", "crossref_type", "merge_conflicts", "requires_human_review",
]

LEDGER_FIELDS = list(finder_schema.LEDGER_FIELDS)
OUTPUT_LEDGER_FIELDS = LEDGER_FIELDS

QUEUE_FIELDS = [
    "record_id", "title", "doi", "journal", "pdf_url", "access_route",
    "queue_reason", "status",
]

ALIASES = {
    "title": ("title", "document title", "article title", "ti"),
    "doi": ("doi", "digital object identifier", "di"),
    "authors": ("authors", "author full names", "author", "au"),
    "first_author": ("first author", "first_author"),
    "journal": ("journal", "source title", "publication name", "so"),
    "issn": ("issn", "eissn", "issn/eissn", "journal_issn_eissn", "sn"),
    "date": ("publication date", "cover date", "year", "published", "py"),
    "type": ("document type", "type", "publication type", "dt"),
    "abstract": ("abstract", "ab"),
    "author_keywords": ("author keywords", "author_keywords", "keywords", "keyword", "de", "id"),
    "concepts": ("concepts", "subjects", "subject headings", "wc"),
    "source": ("source", "database", "metadata source"),
    "citation_count": ("citation count", "citation_count", "times cited", "cited by", "tc"),
    "pdf_url": ("pdf url", "pdf_url", "full text url", "link"),
    "oa_status": ("oa status", "oa_status", "open access"),
}

DOI_RE = re.compile(r"10\.\d{4,9}/[-._;()/:A-Z0-9]+", re.I)
SPACE_RE = re.compile(r"\s+")
NON_WORD_RE = re.compile(r"[^\w]+", re.UNICODE)
REVIEW_RE = re.compile(r"\b(review|systematic review|meta-analysis|perspective|editorial)\b", re.I)
RESEARCH_TYPES = {"article", "journal article", "journal-article", "research article"}
EXCLUDED_TYPES = {"review", "review article", "perspective", "editorial", "conference paper", "proceedings-article"}
PROTOCOL_FILENAME = "search-protocol.json"
RESEARCH_BRIEF_FILENAME = "research-brief.json"
REVIEW_DECISIONS_FILENAME = "10-review-decisions.csv"
REVIEW_DECISION_FIELDS = ["protocol_id", "record_id", "decision", "reason"]


def _runtime_source_policy(protocol_document: Mapping[str, Any]) -> dict[str, bool]:
    """Translate confirmed v1.2 source roles into explicit runtime switches."""

    roles = list(protocol_document.get("source_roles") or [])
    if protocol_document.get("protocol_version") != search_protocol.PROTOCOL_VERSION:
        return {
            "openalex_discovery": True,
            "crossref_verification": True,
            "crossref_fallback": True,
            "semantic_scholar": any(
                normalize_space(item.get("source")).casefold() == "semantic scholar"
                and item.get("role") in {"discovery", "primary"}
                and item.get("availability_hint", "enabled") == "enabled"
                for item in roles
            ),
            "citation_expansion": protocol_document.get("workflow") == "recall-and-gap-check",
            "fallback_on_empty_discovery": True,
        }

    def enabled(
        source: str,
        accepted_roles: set[str],
        accepted_activations: set[str],
        *,
        allow_conditional_skip: bool = False,
    ) -> bool:
        return any(
            normalize_space(item.get("source")).casefold() == source.casefold()
            and normalize_space(item.get("role")) in accepted_roles
            and (
                normalize_space(item.get("availability_hint") or "enabled") == "enabled"
                or (
                    allow_conditional_skip
                    and normalize_space(item.get("availability_hint")) == "skipped"
                    and normalize_space(item.get("activation")) == "on-discovery-failure"
                )
            )
            and normalize_space(item.get("activation") or "always") in accepted_activations
            for item in roles
        )

    return {
        "openalex_discovery": enabled(
            "OpenAlex", {"discovery", "primary"}, {"always", "when-requested"}
        ),
        "crossref_verification": enabled(
            "Crossref",
            {"metadata-verification", "verification"},
            {"always", "when-requested"},
        ),
        "crossref_fallback": enabled(
            "Crossref",
            {"fallback-discovery", "fallback"},
            {"always", "on-discovery-failure", "when-requested"},
            allow_conditional_skip=True,
        ),
        "semantic_scholar": enabled(
            "Semantic Scholar", {"discovery", "primary"}, {"always", "when-requested"}
        ),
        "citation_expansion": enabled(
            "Seed citation graph",
            {"citation-expansion"},
            {"always", "when-requested"},
        ),
        "fallback_on_empty_discovery": False,
    }


def _preflight_endpoints_for_policy(
    policy: Mapping[str, bool], *, citation_only: bool = False
) -> tuple[Any, ...]:
    """Select only unconditional endpoints that this run may actually use."""

    enabled_sources = set()
    if policy.get("citation_expansion") if citation_only else policy.get("openalex_discovery"):
        enabled_sources.add("OpenAlex")
    if not citation_only and policy.get("crossref_verification"):
        enabled_sources.add("Crossref")
    return tuple(
        endpoint for endpoint in PUBLIC_PREFLIGHT_ENDPOINTS
        if endpoint.source in enabled_sources
    )


def plugin_root() -> Path:
    return Path(__file__).resolve().parents[3]


def default_journal_profile() -> Path:
    return plugin_root() / "shared" / "journal-pool.csv"


def default_warning_profile() -> Path:
    return plugin_root() / "shared" / "warning-journals.csv"


def _snapshot_for_scope(scope: Mapping[str, Any]) -> search_protocol.journal_profile.ProfileSnapshot:
    custom = normalize_space(scope.get("custom_profile_path"))
    if custom:
        return search_protocol.journal_profile.load_snapshot(custom)
    return search_protocol.journal_profile.resolve_registered_snapshot(
        profile_id=scope.get("profile_id"),
        profile_version=scope.get("profile_version"),
        profile_hash=scope.get("profile_hash"),
    )


def _profile_review_status(scope: Mapping[str, Any]) -> tuple[str, int]:
    try:
        metadata = _snapshot_for_scope(scope).metadata
    except (OSError, search_protocol.journal_profile.JournalProfileError):
        return "unknown", 0
    return (
        normalize_space(metadata.get("review_status")) or "legacy",
        int(metadata.get("pending_count", 0) or 0),
    )


def _profile_user_summary(scope: Mapping[str, Any]) -> dict[str, Any]:
    try:
        snapshot = _snapshot_for_scope(scope)
    except (OSError, search_protocol.journal_profile.JournalProfileError):
        return {"review_status": "unknown", "pending": 0, "added": 0, "removed": 0, "preferred": 0}
    rows = snapshot.rows
    return {
        "review_status": normalize_space(snapshot.metadata.get("review_status")) or "legacy",
        "pending": int(snapshot.metadata.get("pending_count", 0) or 0),
        "added": sum(row.get("origin") in {"project", "import"} for row in rows),
        "removed": sum(row.get("active") == "false" for row in rows),
        "preferred": sum(
            row.get("active") == "true" and row.get("priority") == "preferred" for row in rows
        ),
    }


def _inject_project_journal_scope(intake: dict[str, Any], project_root: Path) -> None:
    explicit = any(
        key in intake
        for key in (
            "journal_scope",
            "journal_scope_preset",
            "journal_pool_mode",
            "custom_journal_profile",
        )
    )
    if explicit:
        return
    descriptor = journal_workspace.latest_profile_descriptor(project_root)
    if descriptor is None:
        return
    snapshot = search_protocol.journal_profile.load_snapshot(descriptor)
    intake["journal_scope_preset"] = "custom"
    intake["custom_journal_profile"] = str(descriptor)
    intake["journal_filter_mode"] = snapshot.metadata.get("filter_mode", "ranking-only")


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def normalize_space(value: Any) -> str:
    return SPACE_RE.sub(" ", str(value or "")).strip()


def normalize_doi(value: Any) -> str:
    text = urllib.parse.unquote(normalize_space(value)).lower()
    text = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", text)
    match = DOI_RE.search(text)
    return match.group(0).rstrip(".,;)]}") if match else ""


def normalize_key(value: Any) -> str:
    text = unicodedata.normalize("NFKC", normalize_space(value)).casefold()
    return NON_WORD_RE.sub("", text)


def author_key(value: Any) -> str:
    text = normalize_space(value)
    if "," in text:
        family, given = [part.strip() for part in text.split(",", 1)]
        text = f"{given} {family}"
    return normalize_key(text)


def split_people(value: Any) -> list[str]:
    if isinstance(value, list):
        return [normalize_space(v) for v in value if normalize_space(v)]
    text = normalize_space(value)
    if not text:
        return []
    separator = ";" if ";" in text else " and " if " and " in text.lower() else None
    return [normalize_space(v) for v in text.split(separator)] if separator else [text]


def first_author(value: Any) -> str:
    people = split_people(value)
    return people[0] if people else ""


def first_date_part(value: Any) -> str:
    text = normalize_space(value)
    match = re.search(r"\b(19|20)\d{2}(?:-\d{1,2}(?:-\d{1,2})?)?\b", text)
    return match.group(0) if match else text


def default_record() -> dict[str, str]:
    record = {field: "" for field in INTERNAL_FIELDS}
    record.update(
        screening_decision="human-review",
        topic_relevance="unclear",
        evidence_level="metadata",
        relevance_score="0.00",
        publication_status="unclear",
        quality_status="unchecked",
        source_tier="unknown",
        source_count="1",
        ranking_mode="unranked",
    )
    return record


def stable_id(record: Mapping[str, str]) -> str:
    identity = record.get("doi") or f"{normalize_key(record.get('title'))}|{normalize_key(record.get('first_author'))}"
    return "paper-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:12]


def parse_issns(value: Any) -> list[str]:
    if isinstance(value, list):
        raw = value
    else:
        raw = re.split(r"[/;,|\s]+", normalize_space(value))
    return sorted({v.upper() for v in raw if re.fullmatch(r"\d{4}-[\dXx]{4}", v)})


def load_journal_pool(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    if not rows or "journal" not in {str(k).strip().lower() for k in rows[0]}:
        raise ValueError("journal pool must contain a journal column")
    normalized = []
    for raw in rows:
        row = {normalize_space(k).lower(): normalize_space(v) for k, v in raw.items() if k}
        journal = row.get("journal", "")
        if not journal or row.get("active", "true").casefold() == "false":
            continue
        route = row.get("journal_tier") or row.get("priority") or row.get("pool_route") or row.get("tier") or ("strict" if row.get("group") else "supplement")
        basis = row.get("cas_basis") or row.get("candidate_zone") or row.get("candidate_ranking_label") or row.get("cas_zone_candidate") or ""
        zone_match = re.search(r"(?:zone[- ]?|大类)([12])", basis, re.I)
        zone = basis if basis else (f"2025-cas-major-zone-{zone_match.group(1)}-candidate" if zone_match else "")
        normalized.append({
            "journal": journal,
            "journal_key": normalize_key(journal),
            "issns": "|".join(parse_issns("/".join(v for v in (row.get("issn_eissn"), row.get("issn"), row.get("eissn")) if v))),
            "pool_tier": (
                "strict"
                if route in {"strict", "zone-1", "major-zone-1"} or row.get("group")
                else route if route in {"supplement", "default", "preferred"} else "supplement"
            ),
            "candidate_zone": zone,
            "topic_tags": row.get("focus") or row.get("topic_tags") or row.get("topic_routes") or "",
            "warning_list_status": row.get("warning_status") or row.get("warning_list_status") or "clear",
            "warning_list_match_edition": row.get("warning_list_match_edition", ""),
        })
    return normalized


def apply_warning_profile(pool: list[dict[str, str]], path: Path) -> list[dict[str, str]]:
    """Overlay a historical warning-list profile onto the configured journal pool."""
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    warnings = []
    for raw in rows:
        row = {normalize_space(k).lower(): normalize_space(v) for k, v in raw.items() if k}
        journal = row.get("journal") or row.get("journal_name") or ""
        issns = parse_issns(row.get("issn_eissn") or row.get("issn") or "")
        if not journal and not issns:
            continue
        warnings.append({
            "journal_key": normalize_key(journal), "issns": set(issns),
            "edition": row.get("edition") or row.get("warning_year") or row.get("year") or row.get("warning_list_match_edition") or "unknown",
        })
    result = [dict(entry) for entry in pool]
    for entry in result:
        entry_issns = set(entry["issns"].split("|"))
        matched = [w for w in warnings if (w["journal_key"] and w["journal_key"] == entry["journal_key"]) or (w["issns"] and w["issns"].intersection(entry_issns))]
        if matched:
            entry["warning_list_status"] = "listed"
            entry["warning_list_match_edition"] = "|".join(sorted({w["edition"] for w in matched}))
    represented = {entry["journal_key"] for entry in result}
    represented_issns = {issn for entry in result for issn in entry["issns"].split("|") if issn}
    for warning in warnings:
        if warning["journal_key"] in represented or warning["issns"].intersection(represented_issns):
            continue
        result.append({
            "journal": next((normalize_space((raw.get("journal") or raw.get("journal_name"))) for raw in rows if normalize_key(raw.get("journal") or raw.get("journal_name")) == warning["journal_key"]), ""),
            "journal_key": warning["journal_key"], "issns": "|".join(sorted(warning["issns"])),
            "pool_tier": "excluded-warning", "candidate_zone": "", "topic_tags": "",
            "warning_list_status": "listed", "warning_list_match_edition": warning["edition"],
        })
    return result


def _pool_identity(entry: Mapping[str, str]) -> tuple[str, tuple[str, ...]]:
    return (
        normalize_space(entry.get("journal_key")),
        tuple(sorted(issn for issn in normalize_space(entry.get("issns")).split("|") if issn)),
    )


def _resolve_pool_match(
    record: Mapping[str, str], pool: list[dict[str, str]]
) -> tuple[dict[str, str] | None, list[dict[str, str]]]:
    """Resolve one journal identity or surface conflicting title/ISSN matches."""

    journal_key = normalize_key(record.get("journal"))
    record_issns = set(parse_issns(record.get("journal_issn_eissn")))
    title_matches = [
        entry for entry in pool
        if journal_key and journal_key == entry["journal_key"]
    ]
    issn_matches = [
        entry for entry in pool
        if record_issns and record_issns.intersection(entry["issns"].split("|"))
    ]
    candidates: dict[tuple[str, tuple[str, ...]], dict[str, str]] = {}
    for entry in [*title_matches, *issn_matches]:
        candidates.setdefault(_pool_identity(entry), entry)
    if len(candidates) > 1:
        return None, list(candidates.values())
    return (next(iter(candidates.values())) if candidates else None), []


def match_pool(record: Mapping[str, str], pool: list[dict[str, str]]) -> dict[str, str] | None:
    match, conflicts = _resolve_pool_match(record, pool)
    return None if conflicts else match


def apply_pool_policy(
    record: dict[str, str],
    pool: list[dict[str, str]],
    strict_only: bool = False,
    *,
    filter_mode: str = "hard",
) -> dict[str, str]:
    match, conflicts = _resolve_pool_match(record, pool)
    if conflicts:
        warning_match = next(
            (
                entry for entry in conflicts
                if normalize_space(entry.get("warning_list_status")).casefold()
                not in {"", "clear", "no", "none", "not-listed"}
                and not normalize_space(entry.get("warning_list_status")).casefold().startswith("clear-")
            ),
            None,
        )
        if warning_match:
            record.update({
                key: warning_match[key]
                for key in (
                    "pool_tier", "candidate_zone", "topic_tags",
                    "warning_list_status", "warning_list_match_edition",
                )
            })
            record.update(
                screening_decision="exclude",
                reason_code="warning-list",
                screening_reason="Journal matches the configured historical warning list",
            )
        else:
            record.update(
                pool_tier="outside-profile",
                candidate_zone="",
                topic_tags="",
                warning_list_status="clear",
                warning_list_match_edition="",
                screening_decision="human-review",
                reason_code="journal-title-issn-conflict",
                screening_reason="Journal title and ISSN resolve to different profile records",
                human_check=append_note(
                    record.get("human_check"),
                    "Confirm journal title and ISSN identity",
                ),
            )
        return record
    if not match:
        record.update(
            pool_tier="outside-profile",
            candidate_zone="",
            topic_tags="",
            warning_list_status=record.get("warning_list_status", "") or "clear",
            warning_list_match_edition=record.get("warning_list_match_edition", ""),
        )
        if filter_mode != "ranking-only":
            record.update(
                screening_decision="exclude",
                reason_code="journal-outside-pool",
                screening_reason="Journal is not in the configured profile",
                human_check=record.get("human_check", ""),
            )
            return record
    else:
        record.update({k: match[k] for k in ("pool_tier", "candidate_zone", "topic_tags", "warning_list_status", "warning_list_match_edition")})
    warning_status = record.get("warning_list_status", "").lower()
    if warning_status and not (warning_status in {"clear", "no", "none", "not-listed"} or warning_status.startswith("clear-")):
        record.update(screening_decision="exclude", reason_code="warning-list", screening_reason="Journal matches the configured historical warning list")
    elif strict_only and record.get("pool_tier") != "strict":
        record.update(screening_decision="exclude", reason_code="strict-pool-only", screening_reason="Journal is outside the configured strict pool")
    else:
        doc_type = normalize_space(record.get("document_type")).lower()
        if record.get("reason_code") == "metadata-conflict" or record.get("requires_human_review") == "true":
            record.update(screening_decision="human-review", reason_code="metadata-conflict", screening_reason="Merged records contain conflicting DOI, title, or journal metadata")
        elif "DOI link mismatch" in record.get("human_check", ""):
            record.update(screening_decision="human-review", reason_code="doi-link-mismatch", screening_reason="doi-link-mismatch: DOI field and DOI URL disagree")
        elif doc_type in EXCLUDED_TYPES or REVIEW_RE.search(record.get("title", "")):
            record.update(screening_decision="exclude", reason_code="non-research-article", screening_reason=f"Excluded document type: {doc_type or 'title indicates review'}")
        elif not doc_type or doc_type not in RESEARCH_TYPES:
            record.update(screening_decision="human-review", reason_code="document-type-unclear", screening_reason="Document type requires human confirmation", human_check=append_note(record.get("human_check"), "Confirm document type"))
        else:
            record.update(screening_decision="include", reason_code="", screening_reason="")
    return record


def append_note(existing: Any, note: str) -> str:
    values = [v.strip() for v in normalize_space(existing).split(";") if v.strip()]
    if note and note not in values:
        values.append(note)
    return "; ".join(values)


def get_value(row: Mapping[str, Any], field: str) -> Any:
    normalized = {normalize_space(k).lower(): v for k, v in row.items() if k}
    for alias in ALIASES[field]:
        if alias in normalized and normalize_space(normalized[alias]):
            return normalized[alias]
    return ""


def tabular_records(path: Path) -> list[dict[str, Any]]:
    sample = path.read_text(encoding="utf-8-sig", errors="replace")[:8192]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",\t;")
    except csv.Error:
        dialect = csv.excel_tab if path.suffix.lower() in {".tsv", ".txt"} else csv.excel
    with path.open(encoding="utf-8-sig", errors="replace", newline="") as handle:
        return list(csv.DictReader(handle, dialect=dialect))


def ris_records(path: Path) -> list[dict[str, Any]]:
    records, current = [], {}
    for line in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        if line.startswith("ER  -"):
            if current:
                records.append(current)
            current = {}
            continue
        match = re.match(r"^([A-Z0-9]{2})  -\s?(.*)$", line)
        if not match:
            continue
        tag, value = match.groups()
        if tag in {"AU", "A1", "SN", "L1", "UR"}:
            current.setdefault(tag, []).append(value)
        else:
            current[tag] = value
    if current:
        records.append(current)
    mapped = []
    for row in records:
        mapped.append({
            "title": row.get("TI") or row.get("T1", ""), "doi": row.get("DO", ""),
            "authors": "; ".join(row.get("AU") or row.get("A1") or []),
            "journal": row.get("JO") or row.get("JF") or row.get("T2", ""),
            "issn": "/".join(row.get("SN", [])), "date": row.get("PY") or row.get("Y1", ""),
            "type": ris_type(row.get("TY", "")), "abstract": row.get("AB", ""),
            "author keywords": "; ".join(row.get("KW", [])) if isinstance(row.get("KW"), list) else row.get("KW", ""),
            "pdf_url": next((u for u in row.get("L1", []) if u.startswith("http")), ""),
        })
    return mapped


def ris_type(value: str) -> str:
    return {"JOUR": "article", "RPRT": "report", "CONF": "conference paper"}.get(value.upper(), value.lower())


def bibtex_records(path: Path) -> list[dict[str, Any]]:
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    entries = []
    for match in re.finditer(r"@(\w+)\s*\{[^,]+,(.*?)(?=\n@|\Z)", text, re.I | re.S):
        kind, body = match.groups()
        fields = {}
        for item in re.finditer(r"(\w+)\s*=\s*(?:\{((?:[^{}]|\{[^{}]*\})*)\}|\"(.*?)\")\s*,?", body, re.S):
            fields[item.group(1).lower()] = normalize_space(item.group(2) if item.group(2) is not None else item.group(3))
        entries.append({
            "title": fields.get("title", ""), "doi": fields.get("doi", ""),
            "authors": fields.get("author", "").replace(" and ", "; "),
            "journal": fields.get("journal", ""), "issn": fields.get("issn", ""),
            "date": fields.get("date") or fields.get("year", ""),
            "type": "article" if kind.lower() == "article" else kind.lower(),
            "abstract": fields.get("abstract", ""), "author keywords": fields.get("keywords", ""),
            "pdf_url": fields.get("url", ""),
        })
    return entries


def normalized_import_record(row: Mapping[str, Any], source: str) -> dict[str, str]:
    record = default_record()
    authors = get_value(row, "authors")
    record.update({
        "title": normalize_space(get_value(row, "title")), "doi": normalize_doi(get_value(row, "doi")),
        "authors": "; ".join(split_people(authors)), "first_author": normalize_space(get_value(row, "first_author")) or first_author(authors),
        "journal": normalize_space(get_value(row, "journal")), "journal_issn_eissn": "/".join(parse_issns(get_value(row, "issn"))),
        "publication_date": first_date_part(get_value(row, "date")), "document_type": normalize_space(get_value(row, "type")).lower(),
        "metadata_source": append_note(normalize_space(get_value(row, "source")), source), "source_record_ids": "", "retrieved_at": utc_now(),
        "abstract": normalize_space(get_value(row, "abstract")),
        "author_keywords": normalize_space(get_value(row, "author_keywords")),
        "concepts": normalize_space(get_value(row, "concepts")),
        "citation_count": normalize_space(get_value(row, "citation_count")),
        "source_tier": "T3",
        "oa_status": normalize_space(get_value(row, "oa_status")).lower(), "pdf_url": normalize_space(get_value(row, "pdf_url")),
        "full_text_status": "not-requested",
    })
    if record["pdf_url"] and record["oa_status"] in {"", "true", "yes", "open", "gold", "green", "hybrid", "bronze"}:
        record["oa_status"] = "open"
    if not record["doi"]:
        record["human_check"] = append_note(record["human_check"], "DOI missing")
    normalized_row = {normalize_space(k).lower(): v for k, v in row.items() if k}
    doi_url = normalize_doi(normalized_row.get("doi_url", ""))
    if record["doi"] and doi_url and record["doi"] != doi_url:
        record["human_check"] = append_note(record["human_check"], "DOI link mismatch")
    record["record_id"] = stable_id(record)
    return record


def import_path(path: Path, fmt: str = "auto") -> list[dict[str, str]]:
    if fmt == "auto":
        fmt = {".ris": "ris", ".bib": "bibtex", ".bibtex": "bibtex", ".tsv": "tabular", ".csv": "tabular"}.get(path.suffix.lower(), "tabular")
    if fmt == "ris":
        rows = ris_records(path)
    elif fmt == "bibtex":
        rows = bibtex_records(path)
    elif fmt in {"csv", "tsv", "tabular", "wos", "scopus"}:
        rows = tabular_records(path)
    else:
        raise ValueError(f"unsupported import format: {fmt}")
    return [normalized_import_record(row, f"import:{fmt}:{path.name}") for row in rows]


def decode_openalex_abstract(value: Any) -> str:
    """Decode OpenAlex's inverted abstract index into readable text."""
    if not isinstance(value, Mapping):
        return normalize_space(value)
    positioned: list[tuple[int, str]] = []
    for word, positions in value.items():
        for position in positions if isinstance(positions, list) else []:
            try:
                positioned.append((int(position), str(word)))
            except (TypeError, ValueError):
                continue
    return " ".join(word for _, word in sorted(positioned))


def openalex_record(work: Mapping[str, Any]) -> dict[str, str]:
    record = default_record()
    location = work.get("primary_location") or {}
    source = location.get("source") or {}
    authors = [a.get("author", {}).get("display_name", "") for a in work.get("authorships", [])]
    if not authors:
        authors = [normalize_space(a) for a in work.get("authors", [])]
    oa = work.get("open_access") or {}
    best = work.get("best_oa_location") or {}
    pdf_url = normalize_space(best.get("pdf_url") or location.get("pdf_url") or work.get("pdf_url"))
    keywords = [item.get("display_name", "") for item in work.get("keywords", []) if isinstance(item, Mapping)]
    concepts = [item.get("display_name", "") for item in work.get("concepts", []) if isinstance(item, Mapping)]
    record.update({
        "title": normalize_space(work.get("title")), "doi": normalize_doi(work.get("doi")),
        "authors": "; ".join(a for a in authors if a), "first_author": authors[0] if authors else "",
        "journal": normalize_space(source.get("display_name") or work.get("journal")), "journal_issn_eissn": "/".join(parse_issns(source.get("issn") or work.get("issn") or [])),
        "publication_date": normalize_space(work.get("publication_date") or work.get("year")), "document_type": normalize_space(work.get("type") or work.get("document_type")).lower(),
        "metadata_source": "OpenAlex", "source_record_ids": normalize_space(work.get("id")), "retrieved_at": utc_now(),
        "abstract": decode_openalex_abstract(work.get("abstract_inverted_index") or work.get("abstract")),
        "author_keywords": "; ".join(filter(None, keywords)),
        "concepts": "; ".join(filter(None, concepts)),
        "citation_count": normalize_space(work.get("cited_by_count")),
        "openalex_type": normalize_space(work.get("type")).lower(),
        "source_tier": "T1",
        "publication_status": "retracted" if work.get("is_retracted") else "normal",
        "oa_status": normalize_space(work.get("oa_status")) or ("open" if oa.get("is_oa") and pdf_url else "open-no-pdf" if oa.get("is_oa") else "closed"),
        "pdf_url": pdf_url, "full_text_status": "not-requested",
    })
    record["record_id"] = stable_id(record)
    return record


HttpGet = Callable[[str, Mapping[str, str]], tuple[int, Mapping[str, str], bytes]]


def urllib_get(url: str, headers: Mapping[str, str] | None = None) -> tuple[int, Mapping[str, str], bytes]:
    request = urllib.request.Request(url, headers={"User-Agent": "lithium-battery-research-finder/0.1", **dict(headers or {})})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.status, dict(response.headers.items()), response.read()


def json_get(url: str, http_get: HttpGet) -> Mapping[str, Any]:
    status, _, payload = http_get(url, {"Accept": "application/json"})
    if status < 200 or status >= 300:
        raise RuntimeError(f"HTTP {status} for {url}")
    return json.loads(payload.decode("utf-8"))


def _crossref_journal_identity(journal: str, issn: str) -> Mapping[str, str] | None:
    """Resolve one incomplete journal identity through bounded public metadata.

    A failure or ambiguous title returns ``None`` so the workspace keeps the
    journal pending. The request carries no account or institutional state.
    """

    normalized_issn = search_protocol.journal_profile.normalize_issn(issn)
    if normalized_issn and search_protocol.journal_profile.is_valid_issn(normalized_issn):
        url = "https://api.crossref.org/journals/" + urllib.parse.quote(
            normalized_issn, safe=""
        )
        query_by_issn = True
    else:
        query = normalize_space(journal)
        if not query:
            return None
        url = "https://api.crossref.org/journals?" + urllib.parse.urlencode(
            {"query": query, "rows": 5}
        )
        query_by_issn = False
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "lithium-battery-research-finder/0.4.6",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            if response.status < 200 or response.status >= 300:
                return None
            payload = response.read(512 * 1024 + 1)
        if len(payload) > 512 * 1024:
            return None
        document = json.loads(payload.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return None
    message = document.get("message") if isinstance(document, Mapping) else None
    if not isinstance(message, Mapping):
        return None
    raw_candidates = [message] if query_by_issn else message.get("items", [])
    if not isinstance(raw_candidates, Sequence) or isinstance(raw_candidates, (str, bytes)):
        return None
    requested_title = search_protocol.journal_profile.normalize_title(journal)
    candidates: dict[tuple[str, str], dict[str, str]] = {}
    for candidate in raw_candidates:
        if not isinstance(candidate, Mapping):
            continue
        title_value = candidate.get("title")
        if isinstance(title_value, Sequence) and not isinstance(title_value, (str, bytes)):
            title_value = title_value[0] if title_value else ""
        title = normalize_space(title_value)
        raw_issns = candidate.get("ISSN", [])
        if isinstance(raw_issns, str):
            raw_issns = [raw_issns]
        candidate_issns = [
            search_protocol.journal_profile.normalize_issn(value)
            for value in raw_issns
        ]
        candidate_issns = [
            value for value in candidate_issns
            if search_protocol.journal_profile.is_valid_issn(value)
        ]
        chosen_issn = (
            normalized_issn if normalized_issn in candidate_issns
            else candidate_issns[0] if candidate_issns else ""
        )
        if not title or not chosen_issn:
            continue
        if requested_title and search_protocol.journal_profile.normalize_title(title) != requested_title:
            continue
        candidates[(search_protocol.journal_profile.normalize_title(title), chosen_issn)] = {
            "journal": title,
            "issn": chosen_issn,
        }
    return next(iter(candidates.values())) if len(candidates) == 1 else None


def merge_crossref(record: dict[str, str], message: Mapping[str, Any]) -> dict[str, str]:
    cross_title = normalize_space((message.get("title") or [""])[0])
    cross_journal = normalize_space((message.get("container-title") or [""])[0])
    cross_authors = [normalize_space(f"{a.get('given', '')} {a.get('family', '')}") for a in message.get("author", [])]
    checks = []
    if cross_title and record["title"] and normalize_key(cross_title) != normalize_key(record["title"]):
        checks.append("Crossref title differs")
    if cross_journal and record["journal"] and normalize_key(cross_journal) != normalize_key(record["journal"]):
        checks.append("Crossref journal differs")
    record["title"] = record["title"] or cross_title
    record["journal"] = record["journal"] or cross_journal
    record["authors"] = record["authors"] or "; ".join(cross_authors)
    record["first_author"] = record["first_author"] or first_author(record["authors"])
    record["journal_issn_eissn"] = record["journal_issn_eissn"] or "/".join(parse_issns(message.get("ISSN") or []))
    record["document_type"] = record["document_type"] or normalize_space(message.get("type")).lower()
    record["abstract"] = record.get("abstract") or normalize_space(message.get("abstract"))
    record["publisher_type"] = normalize_space(message.get("subtype") or message.get("type")).lower()
    record["citation_count"] = record.get("citation_count") or normalize_space(message.get("is-referenced-by-count"))
    status = quality.classify_publication_status({
        "title": cross_title,
        "relation": message.get("relation") or {},
        "update_to": message.get("update-to") or [],
    })
    if status["status"] != "normal":
        record["publication_status"] = status["status"]
        record["replacement_doi"] = status["replacement_doi"]
        record["quality_alert"] = append_note(record.get("quality_alert"), "; ".join(status["alerts"]))
    record["metadata_source"] = append_note(record["metadata_source"], "Crossref")
    record["source_tier"] = "T1"
    for note in checks:
        record["human_check"] = append_note(record["human_check"], note)
    return record


def crossref_record(message: Mapping[str, Any]) -> dict[str, str]:
    record = default_record()
    authors = [normalize_space(f"{a.get('given', '')} {a.get('family', '')}") for a in message.get("author", [])]
    date_parts = ((message.get("published-print") or message.get("published-online") or message.get("issued") or {}).get("date-parts") or [[]])[0]
    date = "-".join(str(part) for part in date_parts if part)
    cross_title = normalize_space((message.get("title") or [""])[0])
    status = quality.classify_publication_status({
        "title": cross_title,
        "relation": message.get("relation") or {},
        "update_to": message.get("update-to") or [],
    })
    record.update({
        "title": cross_title, "doi": normalize_doi(message.get("DOI")),
        "authors": "; ".join(authors), "first_author": authors[0] if authors else "",
        "journal": normalize_space((message.get("container-title") or [""])[0]),
        "journal_issn_eissn": "/".join(parse_issns(message.get("ISSN") or [])),
        "publication_date": date, "document_type": normalize_space(message.get("type")).lower(),
        "metadata_source": "Crossref", "source_record_ids": normalize_space(message.get("URL")),
        "abstract": normalize_space(message.get("abstract")),
        "publisher_type": normalize_space(message.get("subtype") or message.get("type")).lower(),
        "citation_count": normalize_space(message.get("is-referenced-by-count")),
        "source_tier": "T1",
        "publication_status": status["status"],
        "replacement_doi": status["replacement_doi"],
        "quality_alert": "; ".join(status["alerts"]),
        "retrieved_at": utc_now(), "oa_status": "unknown", "full_text_status": "not-requested",
    })
    record["record_id"] = stable_id(record)
    return record


def crossref_search(query: str, limit: int, pool: list[dict[str, str]], strict_only: bool, http_get: HttpGet) -> list[dict[str, str]]:
    params = urllib.parse.urlencode({"query.bibliographic": query, "rows": min(max(limit, 1), 1000)})
    response = json_get(f"https://api.crossref.org/works?{params}", http_get)
    records = [crossref_record(item) for item in (response.get("message") or {}).get("items", [])]
    for record in records:
        apply_pool_policy(record, pool, strict_only)
    return deduplicate(records)


def search_records(query: str, limit: int, pool: list[dict[str, str]], strict_only: bool = False, http_get: HttpGet = urllib_get) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    params = urllib.parse.urlencode({"search": query, "per-page": min(max(limit, 1), 200)})
    url = f"https://api.openalex.org/works?{params}"
    errors: list[dict[str, str]] = []
    try:
        payload = json_get(url, http_get)
        records = [openalex_record(work) for work in payload.get("results", [])]
    except Exception as exc:
        errors.append({"source": "OpenAlex", "operation": "search", "error": str(exc)})
        try:
            return crossref_search(query, limit, pool, strict_only, http_get), errors
        except Exception as fallback_exc:
            errors.append({"source": "Crossref", "operation": "search-fallback", "error": str(fallback_exc)})
            return [], errors
    if not records:
        try:
            records = crossref_search(query, limit, pool, strict_only, http_get)
        except Exception as exc:
            errors.append({"source": "Crossref", "operation": "empty-result-fallback", "error": str(exc)})
        return records, errors
    for record in records:
        if record["doi"]:
            crossref_url = "https://api.crossref.org/works/" + urllib.parse.quote(record["doi"], safe="")
            try:
                response = json_get(crossref_url, http_get)
                merge_crossref(record, response.get("message") or {})
            except Exception as exc:
                note = f"Crossref check failed: {exc}"
                record["source_errors"] = append_note(record["source_errors"], note)
                errors.append({"source": "Crossref", "operation": "metadata-check", "doi": record["doi"], "error": str(exc)})
        apply_pool_policy(record, pool, strict_only)
        record["record_id"] = stable_id(record)
    return deduplicate(records), errors


def semantic_scholar_record(item: Mapping[str, Any]) -> dict[str, str]:
    record = default_record()
    external = item.get("externalIds") or {}
    authors = [normalize_space(author.get("name")) for author in item.get("authors", []) if isinstance(author, Mapping)]
    open_pdf = item.get("openAccessPdf") or {}
    publication_types = item.get("publicationTypes") or []
    record.update(
        title=normalize_space(item.get("title")),
        abstract=normalize_space(item.get("abstract")),
        doi=normalize_doi(external.get("DOI")),
        authors="; ".join(filter(None, authors)),
        first_author=authors[0] if authors else "",
        journal=normalize_space((item.get("journal") or {}).get("name") or item.get("venue")),
        publication_date=normalize_space(item.get("year")),
        document_type=normalize_space(publication_types[0] if publication_types else "").lower(),
        metadata_source="Semantic Scholar",
        source_record_ids=normalize_space(item.get("paperId")),
        retrieved_at=utc_now(),
        citation_count=normalize_space(item.get("citationCount")),
        pdf_url=normalize_space(open_pdf.get("url")),
        oa_status="open" if open_pdf.get("url") else "unknown",
        full_text_status="not-requested",
        source_tier="T2",
    )
    record["record_id"] = stable_id(record)
    return record


def search_records_paginated(
    queries: list[str],
    *,
    limit: int,
    per_page: int,
    max_pages: int,
    pool: list[dict[str, str]],
    strict_only: bool,
    journal_filter_mode: str = "hard",
    http_get: HttpGet,
    checkpoint_root: Path,
    source_report: SourceRunReport,
    use_semantic_scholar: bool = False,
    use_openalex: bool = True,
    use_crossref_verification: bool = True,
    use_crossref_fallback: bool = True,
    fallback_on_empty_discovery: bool = True,
    crossref_verification_limit: int | None = None,
    from_year: int | None = None,
    to_year: int | None = None,
    protocol_id: str | None = None,
) -> tuple[list[dict[str, str]], list[dict[str, str]], list[dict[str, Any]]]:
    """Search public sources page by page while preserving partial results."""
    store = CheckpointStore(checkpoint_root, protocol_id=protocol_id)
    records: list[dict[str, str]] = []
    errors: list[dict[str, str]] = []
    rounds: list[dict[str, Any]] = []
    page_count = max(1, min(max_pages, (max(1, limit) + per_page - 1) // per_page))
    openalex_hits = crossref_hits = semantic_hits = 0
    openalex_source_records: list[dict[str, str]] = []
    crossref_discovery_records: list[dict[str, str]] = []
    semantic_source_records: list[dict[str, str]] = []
    verified_crossref_dois: set[str] = set()
    crossref_fallback_used = False
    openalex_failures: list[dict[str, Any]] = []
    crossref_failures: list[dict[str, Any]] = []
    semantic_failures: list[dict[str, Any]] = []

    for query in queries:
        before = len(deduplicate(records))

        def fetch_openalex(page: int) -> Mapping[str, Any]:
            parameters: dict[str, Any] = {"search": query, "per-page": per_page, "page": page}
            filters = []
            if from_year is not None:
                filters.append(f"from_publication_date:{from_year}-01-01")
            if to_year is not None:
                filters.append(f"to_publication_date:{to_year}-12-31")
            if filters:
                parameters["filter"] = ",".join(filters)
            params = urllib.parse.urlencode(parameters)
            return json_get(f"https://api.openalex.org/works?{params}", http_get)

        openalex_query_records: list[dict[str, str]] = []
        openalex_failed = False
        if use_openalex:
            openalex_run = run_paginated(
                query=query,
                source="OpenAlex",
                tier="T1",
                pages=range(1, page_count + 1),
                fetch_page=fetch_openalex,
                checkpoint_store=store,
                parameters={"per_page": per_page, "limit": limit, "from_year": from_year, "to_year": to_year},
            )
            for payload in openalex_run.page_payloads.values():
                works = payload.get("results", []) if isinstance(payload, Mapping) else []
                openalex_hits += len(works)
                openalex_query_records.extend(openalex_record(work) for work in works)
            records.extend(openalex_query_records)
            openalex_source_records.extend(openalex_query_records)
            openalex_failed = bool(openalex_run.failure)
            if openalex_run.failure:
                failure = dict(openalex_run.error or {"message": openalex_run.failure})
                openalex_failures.append(failure)
                errors.append({"source": "OpenAlex", "operation": "paginated-search", "query": query, "error": failure["message"], **failure})

        need_crossref_fallback = (
            use_openalex
            and use_crossref_fallback
            and (openalex_failed or (fallback_on_empty_discovery and not openalex_query_records))
        )
        if need_crossref_fallback:
            crossref_fallback_used = True
            def fetch_crossref(page: int) -> Mapping[str, Any]:
                rows = min(per_page, 1000)
                params = urllib.parse.urlencode({
                    "query.bibliographic": query,
                    "rows": rows,
                    "offset": (page - 1) * rows,
                    **({"filter": ",".join(filter(None, (
                        f"from-pub-date:{from_year}-01-01" if from_year is not None else "",
                        f"until-pub-date:{to_year}-12-31" if to_year is not None else "",
                    )))} if from_year is not None or to_year is not None else {}),
                })
                return json_get(f"https://api.crossref.org/works?{params}", http_get)

            crossref_run = run_paginated(
                query=query,
                source="Crossref",
                tier="T1",
                pages=range(1, page_count + 1),
                fetch_page=fetch_crossref,
                checkpoint_store=store,
                parameters={"per_page": min(per_page, 1000), "limit": limit, "fallback": True, "from_year": from_year, "to_year": to_year},
                fallback_used=True,
            )
            for payload in crossref_run.page_payloads.values():
                items = ((payload.get("message") or {}).get("items", [])) if isinstance(payload, Mapping) else []
                crossref_hits += len(items)
                discovered = [crossref_record(item) for item in items]
                records.extend(discovered)
                crossref_discovery_records.extend(discovered)
            if crossref_run.failure:
                failure = dict(crossref_run.error or {"message": crossref_run.failure})
                crossref_failures.append(failure)
                errors.append({"source": "Crossref", "operation": "search-fallback", "query": query, "error": failure["message"], **failure})
        elif use_crossref_verification:
            for record in openalex_query_records:
                if not record["doi"]:
                    continue
                doi = normalize_doi(record["doi"])
                if doi in verified_crossref_dois:
                    continue
                if (
                    crossref_verification_limit is not None
                    and len(verified_crossref_dois) >= crossref_verification_limit
                ):
                    break
                verified_crossref_dois.add(doi)
                try:
                    url = "https://api.crossref.org/works/" + urllib.parse.quote(record["doi"], safe="")
                    payload = json_get(url, http_get)
                    merge_crossref(record, payload.get("message") or {})
                    crossref_hits += 1
                except Exception as exc:
                    message = f"{type(exc).__name__}: {exc}"
                    crossref_failures.append({"message": message, "stage": "metadata-check"})
                    record["source_errors"] = append_note(record["source_errors"], f"Crossref check failed: {exc}")
                    errors.append({"source": "Crossref", "operation": "metadata-check", "doi": record["doi"], "error": str(exc)})

        if use_semantic_scholar:
            def fetch_semantic(page: int) -> Mapping[str, Any]:
                fields = "title,abstract,authors,year,venue,journal,externalIds,publicationTypes,citationCount,openAccessPdf"
                params = urllib.parse.urlencode({
                    "query": query,
                    "limit": min(per_page, 100),
                    "offset": (page - 1) * min(per_page, 100),
                    "fields": fields,
                    **({"year": f"{from_year or ''}-{to_year or ''}"} if from_year is not None or to_year is not None else {}),
                })
                return json_get(f"https://api.semanticscholar.org/graph/v1/paper/search?{params}", http_get)

            semantic_run = run_paginated(
                query=query,
                source="Semantic Scholar",
                tier="T2",
                pages=range(1, page_count + 1),
                fetch_page=fetch_semantic,
                checkpoint_store=store,
                parameters={"per_page": min(per_page, 100), "limit": limit, "from_year": from_year, "to_year": to_year},
            )
            for payload in semantic_run.page_payloads.values():
                items = payload.get("data", []) if isinstance(payload, Mapping) else []
                semantic_hits += len(items)
                discovered = [semantic_scholar_record(item) for item in items]
                records.extend(discovered)
                semantic_source_records.extend(discovered)
            if semantic_run.failure:
                failure = dict(semantic_run.error or {"message": semantic_run.failure})
                semantic_failures.append(failure)
                errors.append({"source": "Semantic Scholar", "operation": "search", "query": query, "error": failure["message"], **failure})

        after = len(deduplicate(records))
        rounds.append({
            "query": query,
            "pages_requested": page_count,
            "unique_before": before,
            "unique_after": after,
            "unique_added": max(0, after - before),
        })

    unique_records = deduplicate(records)
    openalex_unique = len(deduplicate(openalex_source_records))
    public_before_semantic = len(
        deduplicate([*openalex_source_records, *crossref_discovery_records])
    )
    crossref_unique = max(0, public_before_semantic - openalex_unique)
    semantic_unique = max(
        0,
        len(
            deduplicate(
                [
                    *openalex_source_records,
                    *crossref_discovery_records,
                    *semantic_source_records,
                ]
            )
        )
        - public_before_semantic,
    )
    if use_openalex:
        if openalex_failures:
            for failure in openalex_failures:
                source_report.record_failure("OpenAlex", "T1", failure, hits=openalex_hits, unique_additions=openalex_unique)
        else:
            source_report.record_success("OpenAlex", "T1", hits=openalex_hits, unique_additions=openalex_unique)
    crossref_ran = use_crossref_verification or crossref_fallback_used
    if crossref_ran:
        if crossref_failures:
            for failure in crossref_failures:
                source_report.record_failure(
                    "Crossref", "T1", failure, hits=crossref_hits,
                    unique_additions=crossref_unique if crossref_fallback_used else 0,
                    fallback_used=crossref_fallback_used,
                )
        else:
            source_report.record_success(
                "Crossref", "T1", hits=crossref_hits,
                unique_additions=crossref_unique if crossref_fallback_used else 0,
                fallback_used=crossref_fallback_used,
            )
    if use_semantic_scholar:
        if semantic_failures:
            for failure in semantic_failures:
                source_report.record_failure("Semantic Scholar", "T2", failure, hits=semantic_hits, unique_additions=semantic_unique)
        else:
            source_report.record_success("Semantic Scholar", "T2", hits=semantic_hits, unique_additions=semantic_unique)
    for record in unique_records:
        apply_pool_policy(record, pool, strict_only, filter_mode=journal_filter_mode)
    return unique_records, errors, rounds


def fixture_records(
    path: Path,
    pool: list[dict[str, str]],
    strict_only: bool = False,
    *,
    journal_filter_mode: str = "hard",
    use_semantic_scholar: bool = False,
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Read an OpenAlex-shaped JSON response without making network requests."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    errors = []
    if isinstance(payload, dict) and "openalex" in payload:
        works = (payload.get("openalex") or {}).get("records", [])
        crossref_payload = payload.get("crossref") or {}
        crossref_error = crossref_payload.get("error")
        if crossref_error:
            errors.append({"source": "Crossref", "operation": "metadata-check", "error": normalize_space(crossref_error.get("message") or crossref_error)})
    else:
        works = payload.get("results", []) if isinstance(payload, dict) else payload
    if not isinstance(works, list):
        raise ValueError("offline fixture must be an OpenAlex response or a list of works")
    records = [openalex_record(work) for work in works]
    by_doi = {record["doi"]: record for record in records if record["doi"]}
    if isinstance(payload, dict):
        for item in ((payload.get("crossref") or {}).get("records") or []):
            doi = normalize_doi(item.get("DOI")) if isinstance(item, Mapping) else ""
            if doi and doi in by_doi:
                merge_crossref(by_doi[doi], item)
        if use_semantic_scholar:
            records.extend(
                semantic_scholar_record(item)
                for item in ((payload.get("semantic_scholar") or {}).get("records") or [])
                if isinstance(item, Mapping)
            )
    for record in records:
        apply_pool_policy(record, pool, strict_only, filter_mode=journal_filter_mode)
    return deduplicate(records), errors


def apply_year_range(record: dict[str, str], from_year: int | None, to_year: int | None) -> dict[str, str]:
    match = re.search(r"\b(19|20)\d{2}\b", record.get("publication_date", ""))
    if not match:
        record["human_check"] = append_note(record.get("human_check"), "Publication year missing")
        if record.get("screening_decision") == "include":
            record.update(screening_decision="human-review", reason_code="publication-year-unclear", screening_reason="Publication year requires human confirmation")
        return record
    year = int(match.group(0))
    if (
        record.get("screening_decision") != "exclude"
        and ((from_year is not None and year < from_year) or (to_year is not None and year > to_year))
    ):
        record.update(screening_decision="exclude", reason_code="date-outside-range", screening_reason=f"date-outside-range: publication year {year} is outside the configured range")
    return record


def apply_quality_policy(record: dict[str, str]) -> dict[str, str]:
    assessment = quality.assess_record_quality(record)
    record.update(
        document_type=assessment["document_type"],
        document_type_confidence=assessment["document_type_confidence"],
        document_type_evidence="; ".join(assessment["document_type_evidence"]),
        publication_status=assessment["publication_status"],
        replacement_doi=assessment["replacement_doi"],
        quality_alert="; ".join(assessment["quality_alerts"]),
        quality_status="flagged" if assessment["quality_alerts"] else "clear",
    )
    if record.get("screening_decision") == "exclude":
        return record
    action = assessment["action"]
    if action == "exclude":
        record.update(
            screening_decision="exclude",
            reason_code=assessment["reason_code"],
            screening_reason="Publication quality or document type is excluded by policy",
        )
    elif action == "human-review":
        if record.get("reason_code") not in {"doi-link-mismatch", "metadata-conflict"}:
            record.update(
                screening_decision="human-review",
                reason_code=assessment["reason_code"],
                screening_reason="Research Article status requires human confirmation",
            )
        record["human_check"] = append_note(record.get("human_check"), "Confirm Research Article document type")
    elif action == "retain-with-alert":
        record.update(
            screening_decision="human-review",
            reason_code=assessment["reason_code"],
            screening_reason="Publication status requires review before inclusion",
            human_check=append_note(record.get("human_check"), record["quality_alert"]),
        )
    elif record.get("screening_decision") not in {"human-review", "exclude"} or not record.get("reason_code"):
        record.update(screening_decision="include", reason_code="", screening_reason="")
    return record


def apply_topic_policy(
    record: dict[str, str],
    query: str | Iterable[str],
    concept_groups: Mapping[str, Iterable[str]] | None = None,
) -> dict[str, str]:
    queries = [query] if isinstance(query, str) else list(query)
    assessments = [
        relevance.assess_record(record, query=item, concept_groups=concept_groups)
        for item in queries or [""]
    ]
    assessment = max(assessments, key=lambda item: (item.normalized_score, item.score))
    record.update(assessment.to_ledger_fields())
    if record.get("screening_decision") == "exclude":
        return record
    if assessment.topic_relevance == "low":
        record.update(
            screening_decision="exclude",
            reason_code="topic-relevance-low",
            screening_reason="Topic relevance is low based on title, abstract, keywords, and concepts",
        )
    elif assessment.topic_relevance == "unclear":
        record.update(
            screening_decision="human-review",
            reason_code="topic-relevance-unclear",
            screening_reason="Topic relevance cannot be determined from available metadata",
            human_check=append_note(record.get("human_check"), "Confirm topic relevance"),
        )
    return record


RANKING_MODE_MAP = {
    "relevance": "relevance",
    "latest": "newest",
    "citations": "cited",
    "composite": "balanced",
    "seed-similarity": "seed-similarity",
}


def rank_records(
    records: list[dict[str, str]],
    mode: str,
    seeds: Iterable[Mapping[str, Any]] = (),
    *,
    journal_scope: Mapping[str, Any] | None = None,
) -> list[dict[str, str]]:
    seed_rows = list(seeds)
    internal_mode = RANKING_MODE_MAP[mode]
    score_rows = quality.ranking_scores(records, seeds=seed_rows)
    for record, scores in zip(records, score_rows):
        record["ranking_mode"] = mode
        record["seed_similarity"] = f"{scores['seed-similarity']:.6f}" if seed_rows else ""
        record["rank_score"] = f"{scores[internal_mode]:.6f}"
    ranked = [dict(record) for record in quality.sort_records(records, internal_mode, seeds=seed_rows)]
    if (journal_scope or {}).get("filter_mode") == "ranking-only":
        decision_order = {"include": 0, "human-review": 1, "exclude": 2}
        tier_order = {
            "strict": 0,
            "preferred": 0,
            "supplement": 1,
            "default": 1,
            "outside-profile": 2,
        }
        ranked = [
            record
            for _, record in sorted(
                enumerate(ranked),
                key=lambda item: (
                    decision_order.get(item[1].get("screening_decision", "human-review"), 1),
                    tier_order.get(item[1].get("pool_tier", "outside-profile"), 2),
                    item[0],
                ),
            )
        ]
    return ranked


def merge_records(primary: dict[str, str], other: dict[str, str]) -> dict[str, str]:
    return dict(dedup_engine.merge_records(primary, other))


def deduplicate(records: Iterable[dict[str, str]]) -> list[dict[str, str]]:
    normalized: list[dict[str, Any]] = []
    for raw in records:
        record = {field: raw.get(field, "") for field in INTERNAL_FIELDS}
        for field, value in list(record.items()):
            if not isinstance(value, (list, tuple, set, dict, bool)):
                record[field] = normalize_space(value)
        record["doi"] = normalize_doi(record["doi"])
        record["first_author"] = record["first_author"] or first_author(record["authors"])
        record["record_id"] = stable_id(record)
        normalized.append(record)
    unique = dedup_engine.deduplicate_records(normalized)
    result: list[dict[str, str]] = []
    for raw in unique:
        record = default_record()
        for field in INTERNAL_FIELDS:
            value = raw.get(field, "")
            if isinstance(value, (list, tuple, set)):
                value = "; ".join(normalize_space(item) for item in value if normalize_space(item))
            elif isinstance(value, dict):
                value = json.dumps(value, sort_keys=True, ensure_ascii=False)
            elif isinstance(value, bool):
                value = "true" if value else "false"
            record[field] = normalize_space(value)
        if raw.get("requires_human_review"):
            record["human_check"] = append_note(record["human_check"], "Review metadata merge conflicts")
            if record["screening_decision"] != "exclude":
                record.update(
                    screening_decision="human-review",
                    reason_code="metadata-conflict",
                    screening_reason="Merged records contain conflicting DOI, title, or journal metadata",
                )
        record["source_count"] = str(max(1, len([item for item in record["metadata_source"].split(";") if item.strip()])))
        source_text = record["metadata_source"].casefold()
        tiers = set()
        if "openalex" in source_text or "crossref" in source_text:
            tiers.add("T1")
        if "semantic scholar" in source_text or "publisher" in source_text:
            tiers.add("T2")
        if "import:" in source_text or "wos" in source_text or "scopus" in source_text:
            tiers.add("T3")
        record["source_tier"] = next(iter(tiers)) if len(tiers) == 1 else "mixed" if tiers else (record["source_tier"] or "unknown")
        record["record_id"] = stable_id(record)
        result.append(record)
    return result


def read_ledger(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        records = []
        for row in csv.DictReader(handle):
            record = default_record()
            record.update({
                "record_id": normalize_space(row.get("record_id")), "title": normalize_space(row.get("title")),
                "doi": normalize_doi(row.get("doi")), "authors": normalize_space(row.get("authors")),
                "first_author": normalize_space(row.get("first_author")),
                "journal_issn_eissn": normalize_space(row.get("journal_issn_eissn") or row.get("issn")),
                "journal": normalize_space(row.get("journal")), "publication_date": normalize_space(row.get("publication_date") or row.get("year")),
                "pool_tier": normalize_space(row.get("pool_tier") or row.get("journal_tier")),
                "candidate_zone": normalize_space(row.get("candidate_zone") or row.get("cas_zone_candidate")),
                "warning_list_status": normalize_space(row.get("warning_list_status") or row.get("warning_status")),
                "warning_list_match_edition": normalize_space(row.get("warning_list_match_edition")),
                "document_type": normalize_space(row.get("document_type")), "topic_tags": normalize_space(row.get("topic_tags")),
                "screening_decision": normalize_space(row.get("screening_decision") or row.get("decision")),
                "screening_reason": normalize_space(row.get("screening_reason") or row.get("decision_reason")),
                "reason_code": normalize_space(row.get("reason_code")), "metadata_source": normalize_space(row.get("metadata_source") or row.get("source")),
                "source_record_ids": normalize_space(row.get("source_record_ids")), "retrieved_at": normalize_space(row.get("retrieved_at")),
                "oa_status": normalize_space(row.get("oa_status")), "pdf_url": normalize_space(row.get("pdf_url")),
                "full_text_status": normalize_space(row.get("full_text_status") or row.get("fulltext_status")),
                "full_text_path": normalize_space(row.get("full_text_path") or row.get("fulltext_path")),
                "human_check": normalize_space(row.get("human_check")), "source_errors": normalize_space(row.get("source_errors")),
                "abstract": normalize_space(row.get("abstract")),
                "author_keywords": normalize_space(row.get("author_keywords")),
                "concepts": normalize_space(row.get("concepts")),
                "matched_topic_groups": normalize_space(row.get("matched_topic_groups")),
                "matched_keywords": normalize_space(row.get("matched_keywords")),
                "topic_relevance": normalize_space(row.get("topic_relevance")) or "unclear",
                "evidence_level": normalize_space(row.get("evidence_level")) or "metadata",
                "relevance_score": normalize_space(row.get("relevance_score")) or "0.00",
                "publication_status": normalize_space(row.get("publication_status")) or "unclear",
                "quality_status": normalize_space(row.get("quality_status")) or "unchecked",
                "quality_alert": normalize_space(row.get("quality_alert")),
                "replacement_doi": normalize_doi(row.get("replacement_doi")),
                "source_tier": normalize_space(row.get("source_tier")) or "unknown",
                "source_count": normalize_space(row.get("source_count")) or "1",
                "ranking_mode": normalize_space(row.get("ranking_mode")) or "unranked",
                "citation_count": normalize_space(row.get("citation_count")),
                "seed_similarity": normalize_space(row.get("seed_similarity")),
                "rank_score": normalize_space(row.get("rank_score")),
            })
            try:
                record["screening_decision"] = finder_schema.canonical_decision(record["screening_decision"])
            except ValueError:
                record["screening_decision"] = "human-review"
            records.append(record)
        return records


def write_csv(path: Path, fields: list[str], rows: Iterable[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def public_record(record: Mapping[str, str]) -> dict[str, str]:
    try:
        decision = finder_schema.canonical_decision(record.get("screening_decision", ""))
    except ValueError:
        decision = "human-review"
    warning = normalize_space(record.get("warning_list_status", "")).lower()
    warning_status = "listed" if warning and not (warning in {"clear", "no", "none", "not-listed"} or warning.startswith("clear-")) else "clear"
    tier = record.get("pool_tier", "")
    if tier not in {"strict", "supplement"}:
        tier = "outside-pool" if tier else "unknown"
    row = finder_schema.empty_ledger_row(**{
        "schema_version": finder_schema.SCHEMA_VERSION,
        "record_id": record.get("record_id", ""), "title": record.get("title", ""), "doi": record.get("doi", ""),
        "abstract": record.get("abstract", ""),
        "authors": record.get("authors", ""), "first_author": record.get("first_author", ""),
        "issn": record.get("journal_issn_eissn", ""), "journal": record.get("journal", ""),
        "year": first_date_part(record.get("publication_date", ""))[:4], "journal_tier": tier,
        "cas_zone_candidate": record.get("candidate_zone", ""), "warning_status": warning_status,
        "warning_list_match_edition": record.get("warning_list_match_edition", ""), "document_type": record.get("document_type", ""),
        "author_keywords": record.get("author_keywords", ""), "concepts": record.get("concepts", ""),
        "topic_tags": record.get("topic_tags", ""),
        "matched_topic_groups": record.get("matched_topic_groups", ""),
        "matched_keywords": record.get("matched_keywords", ""),
        "topic_relevance": record.get("topic_relevance", "") or "unclear",
        "evidence_level": record.get("evidence_level", "") or "metadata",
        "relevance_score": record.get("relevance_score", "") or "0.00",
        "publication_status": record.get("publication_status", "") or "unclear",
        "quality_status": record.get("quality_status", "") or "unchecked",
        "quality_alert": record.get("quality_alert", ""),
        "replacement_doi": record.get("replacement_doi", ""),
        "decision": decision,
        "decision_reason": append_note(record.get("reason_code", ""), record.get("screening_reason", "")),
        "reason_code": record.get("reason_code", ""), "source_tier": record.get("source_tier", "") or "unknown",
        "source": record.get("metadata_source", "") or "unknown",
        "source_record_ids": record.get("source_record_ids", ""), "retrieved_at": record.get("retrieved_at", ""),
        "source_count": record.get("source_count", "") or "1",
        "ranking_mode": record.get("ranking_mode", "") or "unranked",
        "citation_count": record.get("citation_count", ""),
        "seed_similarity": record.get("seed_similarity", ""),
        "rank_score": record.get("rank_score", ""),
        "oa_status": record.get("oa_status", ""), "pdf_url": record.get("pdf_url", ""),
        "fulltext_status": record.get("full_text_status", ""), "fulltext_path": record.get("full_text_path", ""),
        "human_check": record.get("human_check", ""), "source_errors": record.get("source_errors", ""),
    })
    return {field: row[field] for field in finder_schema.LEDGER_FIELDS}


def write_ledger(path: Path, records: Iterable[Mapping[str, str]]) -> None:
    write_csv(path, OUTPUT_LEDGER_FIELDS, (public_record(record) for record in records))


def write_outputs(output_dir: Path, records: list[dict[str, str]], errors: list[dict[str, str]] | None = None) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "papers").mkdir(exist_ok=True)
    write_ledger(output_dir / "02-paper-ledger.csv", records)
    queue = []
    for row in records:
        try:
            row_decision = finder_schema.canonical_decision(row["screening_decision"])
        except ValueError:
            row_decision = "human-review"
        if row_decision != "exclude" and (row["oa_status"] != "open" or not row["pdf_url"]):
            queue.append({
                "record_id": row["record_id"], "title": row["title"], "doi": row["doi"], "journal": row["journal"],
                "pdf_url": row["pdf_url"], "access_route": "institutional-or-manual",
                "queue_reason": "No lawful OA PDF URL in metadata", "status": "pending",
            })
    write_csv(output_dir / "03-download-queue.csv", QUEUE_FIELDS, queue)
    checks = [f"- `{r['record_id']}` `{r['doi'] or 'DOI missing'}` {r['title']}: {r['human_check']}" for r in records if r["human_check"]]
    (output_dir / "04-human-check.md").write_text("# 待确认论文\n\n" + ("\n".join(checks) if checks else "无。\n"), encoding="utf-8")


def pdf_identity_status(data: bytes, record: Mapping[str, str]) -> str:
    sample = data.lower()
    front_sample = data[:750_000].lower()
    sample_text = sample.decode("latin-1", errors="ignore")
    front_text = front_sample.decode("latin-1", errors="ignore")
    expected_doi = normalize_doi(record.get("doi", ""))
    found_dois = {
        normalize_doi(match)
        for match in DOI_RE.findall(sample_text)
    }
    found_dois.discard("")
    front_dois = {
        normalize_doi(match)
        for match in DOI_RE.findall(front_text)
    }
    front_dois.discard("")
    title_words = [
        word.encode("utf-8").lower()
        for word in re.findall(r"[A-Za-z0-9]{5,}", record.get("title", ""))[:5]
    ]
    title_verified = bool(title_words) and sum(
        word in front_sample for word in title_words
    ) >= min(3, len(title_words))
    other_dois = found_dois - ({expected_doi} if expected_doi else set())
    if expected_doi and expected_doi in front_dois and (not other_dois or title_verified):
        return "verified-doi"
    if title_verified:
        return "verified-title"
    return "needs-human-check"


def validate_download_url(url: str, allow_local: bool = False) -> None:
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("OA URL must use HTTP(S)")
    if parsed.username or parsed.password:
        raise ValueError("OA URL must not contain embedded credentials")
    if not allow_local:
        if parsed.hostname.lower() == "localhost":
            raise ValueError("OA URL must not target localhost")
        try:
            address = ipaddress.ip_address(parsed.hostname)
        except ValueError:
            return
        if not address.is_global:
            raise ValueError("OA URL must target a public address")


def download_records(ledger_path: Path, output_dir: Path, min_bytes: int = 1024, http_get: HttpGet = urllib_get, prior_errors: list[dict[str, str]] | None = None, allow_local_urls: bool = False) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    records = read_ledger(ledger_path)
    papers = output_dir / "papers"
    papers.mkdir(parents=True, exist_ok=True)
    queue, errors = [], list(prior_errors or [])
    for record in records:
        try:
            record_decision = finder_schema.canonical_decision(record["screening_decision"])
        except ValueError:
            record_decision = "human-review"
        if record_decision == "exclude":
            continue
        if record["oa_status"] != "open" or not record["pdf_url"]:
            record["full_text_status"] = "queued-institutional-or-manual"
            queue.append({
                "record_id": record["record_id"], "title": record["title"], "doi": record["doi"], "journal": record["journal"],
                "pdf_url": record["pdf_url"], "access_route": "institutional-or-manual", "queue_reason": "No lawful OA PDF URL", "status": "pending",
            })
            continue
        try:
            validate_download_url(record["pdf_url"], allow_local_urls)
            status, headers, data = http_get(record["pdf_url"], {"Accept": "application/pdf"})
            if status < 200 or status >= 300:
                raise RuntimeError(f"HTTP {status}")
            if len(data) < min_bytes:
                raise ValueError(f"PDF is too small ({len(data)} bytes)")
            if not data.startswith(b"%PDF-"):
                raise ValueError("response does not have a PDF signature")
            identity = pdf_identity_status(data, record)
            if identity == "needs-human-check":
                raise ValueError("PDF DOI/title identity could not be verified")
            filename = f"{record['record_id']}.pdf"
            target = papers / filename
            with tempfile.NamedTemporaryFile(dir=papers, delete=False) as tmp:
                tmp.write(data)
                tmp_path = Path(tmp.name)
            shutil.move(str(tmp_path), target)
            record["full_text_path"] = str(target.relative_to(output_dir))
            record["full_text_status"] = "downloaded-validated"
        except Exception as exc:
            record["full_text_status"] = "download-failed"
            record["source_errors"] = append_note(record["source_errors"], str(exc))
            errors.append({"source": "OA-PDF", "operation": "download", "record_id": record["record_id"], "error": str(exc)})
            queue.append({
                "record_id": record["record_id"], "title": record["title"], "doi": record["doi"], "journal": record["journal"],
                "pdf_url": record["pdf_url"], "access_route": "manual-oa-check", "queue_reason": str(exc), "status": "failed",
            })
    write_ledger(output_dir / "02-paper-ledger.csv", records)
    write_csv(output_dir / "03-download-queue.csv", QUEUE_FIELDS, queue)
    checks = [f"- `{r['record_id']}` `{r['doi'] or 'DOI missing'}` {r['title']}: {r['human_check']}" for r in records if r["human_check"]]
    (output_dir / "04-human-check.md").write_text("# 待确认论文\n\n" + ("\n".join(checks) if checks else "无。\n"), encoding="utf-8")
    return records, queue


def write_run_context(
    output_dir: Path, queries: list[str], inputs: list[Path], journal_profile: Path,
    warning_profile: Path, from_year: int | None, to_year: int | None,
    strict_only: bool, offline_fixture: Path | None, skip_download: bool,
    errors: list[dict[str, str]], mode: str, scope_notes: list[str],
) -> None:
    intake = [
        "# Finder intake", "", f"- Mode: {mode}",
        f"- Queries: {' | '.join(queries) or 'none'}",
        f"- Imports: {', '.join(p.name for p in inputs) or 'none'}",
        f"- Publication years: {from_year or 'open'} to {to_year or 'open'}",
        f"- Confirmed boundary: {' | '.join(scope_notes) or 'quick-search defaults'}",
        f"- Pool mode: {'strict only' if strict_only else 'strict and supplement'}",
        f"- Journal profile: {journal_profile.name}", f"- Warning profile: {warning_profile.name}",
        f"- Offline fixture: {offline_fixture.name if offline_fixture else 'none'}", f"- OA download: {'skipped' if skip_download else 'enabled'}",
    ]
    plan = [
        "# Search plan", "", f"Queries: {' | '.join(queries) or 'none'}", "",
        "1. Import supplied records and/or search OpenAlex, then cross-check or fall back to Crossref.",
        "2. Preserve completed pages and record source degradation separately from zero results.",
        "3. Deduplicate by DOI, then fuzzy title and first-author similarity.",
        "4. Apply warning, journal-pool, Research Article, year, quality, and topic rules.",
        "5. Check seed-paper recall and rank without treating citations as evidence.",
        "6. Download only metadata-identified lawful OA PDFs; queue all others.",
    ]
    feedback = [
        "# Tryout feedback", "", "Choose a next step:", "",
        "1. Continue gap-filling with expanded keywords and citation links.",
        "2. Acquire the selected full texts.",
        "3. Begin full-paper reading.", "",
        "Each next stage requires a separate researcher-approved handoff.", "",
        "- Were relevant papers missed?", "- Were irrelevant papers included?",
        "- Which records need metadata or access correction?",
    ]
    if errors:
        feedback.extend(["", "## Source errors", ""])
        feedback.extend(f"- {error.get('source', 'source')}: {error.get('error', 'unknown error')}" for error in errors)
    (output_dir / "00-intake.md").write_text("\n".join(intake) + "\n", encoding="utf-8")
    (output_dir / "01-search-plan.md").write_text("\n".join(plan) + "\n", encoding="utf-8")
    (output_dir / "05-tryout-feedback.md").write_text("\n".join(feedback) + "\n", encoding="utf-8")


def _protocol_groups(protocol_document: Mapping[str, Any]) -> dict[str, list[str]]:
    groups: dict[str, list[str]] = {}
    for role in ("required", "optional", "exclude"):
        for group in (protocol_document.get("concept_groups") or {}).get(role, []):
            name = normalize_space(group.get("name"))
            if not name:
                continue
            groups[f"{role}:{name}"] = [
                normalize_space(term) for term in group.get("terms", []) if normalize_space(term)
            ]
    return groups


def _topic_text(record: Mapping[str, Any]) -> str:
    value = " ".join(
        str(record.get(field) or "")
        for field in ("title", "abstract", "author_keywords", "concepts")
    )
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _contains_topic_term(text: str, term: str) -> bool:
    needle = " ".join(unicodedata.normalize("NFKC", term).casefold().split())
    if not needle:
        return False
    if re.search(r"[\u3400-\u9fff]", needle):
        return needle in text
    haystack = " " + re.sub(r"[^\w]+", " ", text).strip() + " "
    normalized_needle = re.sub(r"[^\w]+", " ", needle).strip()
    return bool(normalized_needle) and f" {normalized_needle} " in haystack


def apply_protocol_topic_policy(
    record: dict[str, str], protocol_document: Mapping[str, Any]
) -> dict[str, str]:
    """Apply auditable required/optional/exclude protocol semantics to one record."""

    question = normalize_space(protocol_document.get("research_question"))
    groups = _protocol_groups(protocol_document)
    apply_topic_policy(record, [question] if question else protocol_document.get("compiled_queries", []), groups)
    if record.get("screening_decision") == "exclude":
        return record
    text = _topic_text(record)
    concepts = protocol_document.get("concept_groups") or {}
    missing = []
    for group in concepts.get("required", []):
        terms = [normalize_space(term) for term in group.get("terms", []) if normalize_space(term)]
        if terms and not any(_contains_topic_term(text, term) for term in terms):
            missing.append(normalize_space(group.get("name")) or "unnamed")
    if missing:
        record.update(
            screening_decision="exclude",
            reason_code="required-concept-missing",
            screening_reason="Missing required topic group(s): " + "; ".join(missing),
        )
        return record
    criteria_text = " ".join(protocol_document.get("exclusion_criteria", [])).casefold()
    adjacent_terms: list[str] = []
    if "material modification" in criteria_text:
        adjacent_terms.extend(("material modification", "electrolyte modification", "electrode modification"))
    if "insulation" in criteria_text or "heat retention" in criteria_text:
        adjacent_terms.extend(("thermal insulation", "heat retention", "insulation"))
    if "charging strategy" in criteria_text:
        adjacent_terms.extend(("charging strategy", "charging protocol", "low-temperature charging"))
    active_heating = any(
        _contains_topic_term(text, term)
        for term in ("battery heating", "internal heating", "external heating", "hybrid heating", "preheating")
    )
    matched_adjacent = sorted({
        term for term in adjacent_terms if _contains_topic_term(text, term)
    })
    if matched_adjacent and not active_heating:
        record.update(
            screening_decision="exclude",
            reason_code="adjacent-strategy-only",
            screening_reason="Matched an excluded adjacent strategy without active heating evidence: "
            + "; ".join(matched_adjacent),
        )
        return record
    excluded = []
    for group in concepts.get("exclude", []):
        terms = [normalize_space(term) for term in group.get("terms", []) if normalize_space(term)]
        if any(_contains_topic_term(text, term) for term in terms):
            excluded.append(normalize_space(group.get("name")) or "unnamed")
    if excluded:
        record.update(
            screening_decision="exclude",
            reason_code="excluded-concept-match",
            screening_reason="Matched excluded topic group(s): " + "; ".join(excluded),
        )
    return record


def _protocol_path(output_dir: Path) -> Path:
    return output_dir / PROTOCOL_FILENAME


def _run_state_path(output_dir: Path) -> Path:
    return output_dir / run_state.RUN_STATE_FILENAME


def _input_document(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"cannot read intake JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise SystemExit("intake JSON must contain one object")
    return value


def _answers_document(path: Path) -> dict[str, Any]:
    value = _input_document(path)
    answers = value.get("answers", value)
    if not isinstance(answers, dict):
        raise SystemExit("answers JSON must contain an object keyed by scope question id")
    return answers


def _write_protocol_summary(output_dir: Path, protocol_document: Mapping[str, Any]) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    display_values = {
        "orientation": "快速了解研究进展",
        "core-evidence": "聚焦核心证据",
        "engineering-review": "工程研究综述",
        "institution-policy": "按自定义机构或项目规则",
        "lithium-ion battery": "锂离子电池",
        "lithium iron phosphate battery": "磷酸铁锂电池",
        "NMC battery": "镍锰钴三元锂离子电池",
        "battery cell": "电芯",
        "battery module": "电池模组",
        "battery pack": "电池包",
        "low temperature": "低温",
        "battery heating": "电池主动加热",
        "experimental validation required": "必须有实验验证",
        "experimental validation preferred": "实验优先，同时保留建模研究",
        "modeling and experimental evidence": "建模与实验同等保留",
        "experimental research": "实验研究",
        "modeling research": "建模研究",
        "Review": "综述",
        "Perspective": "观点与社论",
        "Conference Paper": "会议论文",
        "adjacent strategy only": "仅相邻策略、没有目标机理的研究",
        "charging strategy only": "仅优化充电策略的研究",
        "insulation only": "仅保温措施",
        "material modification only": "仅材料改性",
        "quick": "快速摸底",
        "enhanced": "增强检索",
        "systematic": "系统检索",
        "core-top": "核心重点期刊范围",
        "core-engineering": "核心与工程重点期刊范围",
        "broad-ranked": "默认重点期刊范围",
        "custom": "项目自定义期刊范围",
        "short": "较短",
        "medium": "中等",
        "long": "较长",
    }
    field_labels = {
        "battery_chemistries": "化学体系与材料",
        "materials": "材料与界面",
        "system_levels": "对象与系统层级",
        "operating_conditions": "运行条件",
        "interventions": "干预与机理",
        "outcomes": "关注结果",
        "evidence_types": "证据要求",
        "study_designs": "研究设计",
        "inclusion_criteria": "纳入边界",
        "exclusion_criteria": "排除边界",
    }
    plan = [
        "# 检索方案",
        "",
        "## 科学边界",
        "",
        f"- 研究问题：{protocol_document['research_question']}",
        f"- 研究目的：{display_values.get(protocol_document.get('research_purpose'), protocol_document.get('research_purpose', '未指定'))}",
    ]
    scope = protocol_document.get("scope_review") or {}
    questions = scope.get("questions") or []
    option_labels = {
        option["value"]: option["label"]
        for question in questions
        for option in question.get("options", [])
        if isinstance(option, Mapping)
        and normalize_space(option.get("value"))
        and normalize_space(option.get("label"))
    }
    for field, label in field_labels.items():
        values = protocol_document.get(field) or []
        if values:
            plan.append(
                f"- {label}："
                + "；".join(
                    option_labels.get(value, display_values.get(value, value))
                    for value in values
                )
            )
    plan.extend(["", "## 待确认的边界", ""])
    if questions:
        for item in questions:
            labels_by_value = {
                option["value"]: option["label"]
                for option in item.get("options", [])
            }
            choices = "；".join(labels_by_value.values())
            selected = item.get("answer") or item.get("default", [])
            selection = "；".join(
                labels_by_value.get(value, value) for value in selected
            )
            plan.extend(
                [
                    f"### {item['prompt']}",
                    "",
                    f"- 可选范围：{choices}",
                    f"- 当前范围：{selection}",
                    "",
                ]
            )
        plan.extend(
            [
                "下一步可接受当前快速检索边界，或先修改会改变检索与纳入结果的科学范围。",
                "",
            ]
        )
    else:
        plan.append("已提供足够的科学边界，可进入确认。")
    plan.extend(["", "## 假设与风险", ""])
    assumptions = protocol_document.get("assumptions") or []
    risks = scope.get("risks") or []
    if assumptions:
        plan.extend(f"- 假设：{item}" for item in assumptions)
    if risks:
        plan.extend(f"- 风险：{item.get('message', '')}" for item in risks)
    if not assumptions and not risks:
        plan.append("- 无待披露的范围假设或风险。")
    date_range = protocol_document.get("date_range") or {}
    plan.extend(
        [
            "",
            "## 日期范围",
            "",
            f"- 起始日期：{date_range.get('from') or '未限定'}",
            f"- 截止日期：{date_range.get('to') or '未限定'}",
            f"- 解释：{date_range.get('interpretation') or '未声明'}",
        ]
    )
    execution = protocol_document.get("execution_plan") or {}
    journal_scope = protocol_document.get("journal_scope") or {}
    profile_summary = _profile_user_summary(journal_scope) if journal_scope else {
        "review_status": "legacy", "pending": 0, "added": 0, "removed": 0, "preferred": 0,
    }
    review_label = {
        "unreviewed": "尚未审核",
        "partial": "部分审核",
        "reviewed": "已完整审核",
        "legacy": "旧版兼容范围",
    }.get(profile_summary["review_status"], "状态未知")
    source_summary = search_protocol.source_policy.user_facing_summary(
        {
            "strategy": protocol_document.get("source_strategy", "quick"),
            "coverage_claim": protocol_document.get("coverage_claim", ""),
            "sources": protocol_document.get("source_roles", []),
        }
    )
    plan.extend(
        [
            "",
            "## 期刊范围与来源覆盖",
            "",
            f"- 期刊范围：{journal_scope.get('candidate_label', 'legacy configured profile')}",
            f"- 期刊范围预设：{display_values.get(journal_scope.get('preset'), journal_scope.get('preset', protocol_document.get('journal_pool_mode', 'legacy')))}",
            f"- 使用方式：{'仅影响排序' if journal_scope.get('filter_mode') == 'ranking-only' else '按已审核范围筛选'}",
            f"- 审核状态：{review_label}",
            f"- 来源策略：{display_values.get(protocol_document.get('source_strategy'), protocol_document.get('source_strategy', 'legacy'))}",
            f"- 主发现来源：{' / '.join(source_summary['discovery']) or '无'}",
            f"- 元数据核验与降级：{' / '.join(dict.fromkeys([*source_summary['metadata_verification'], *source_summary['fallback_discovery']])) or '无'}",
            f"- 未启用：{' / '.join(source_summary['not_enabled']) or '无'}",
            f"- 未提供：{' / '.join(source_summary['not_provided']) or '无'}",
            f"- 适用范围：{source_summary['coverage_claim'] or protocol_document.get('coverage_claim', '未声明')}",
            "",
            "## 预计成本",
            "",
            f"- 耗时等级：{display_values.get(execution.get('duration_class'), execution.get('duration_class', 'unknown'))}",
            f"- 网络请求：最多 {execution.get('request_limit', 0)} 个请求单元",
            f"- 记录上限：{execution.get('record_limit', 0)}",
        ]
    )
    if profile_summary["review_status"] == "unreviewed" and journal_scope.get("preset") == "broad-ranked":
        plan.extend(
            [
                "",
                "已加载锂电研究默认重点期刊范围，共 51 本。",
                "这是通用起始名单，建议结合当前课题审核或补充；暂不审核不会阻塞本次快速检索。",
                "",
                "1. 按研究方向快速审核（推荐）",
                "2. 打开完整期刊列表",
                "3. 暂用默认范围，本次仅用于排序",
                "4. 导入已有期刊名单",
            ]
        )
    intake = [
        "# Finder 研究边界",
        "",
        f"- 研究问题：{protocol_document['research_question']}",
        f"- 研究目的：{display_values.get(protocol_document.get('research_purpose'), protocol_document.get('research_purpose', '未指定'))}",
        "",
        "详细边界、日期、来源覆盖、期刊范围与成本见检索方案。",
    ]
    (output_dir / "00-intake.md").write_text("\n".join(intake) + "\n", encoding="utf-8")
    (output_dir / "01-search-plan.md").write_text("\n".join(plan) + "\n", encoding="utf-8")
    brief = search_protocol.research_brief_from_protocol(protocol_document)
    brief_path = output_dir / RESEARCH_BRIEF_FILENAME
    if isinstance(brief, Mapping):
        brief_path.write_text(
            json.dumps(brief, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
            encoding="utf-8",
        )
    elif brief_path.exists():
        brief_path.unlink()


def create_protocol_plan(args: argparse.Namespace) -> int:
    intake = _input_document(args.intake)
    _inject_project_journal_scope(intake, (args.project_root or Path.cwd()).resolve())
    intake.setdefault("warning_profile", str(default_warning_profile()))
    protocol_document = search_protocol.normalize_intake(intake, base_dir=args.intake.parent)
    intake["journal_profile"] = str(
        _snapshot_for_scope(protocol_document["journal_scope"]).pool_path
    )
    protocol_document = search_protocol.normalize_intake(intake, base_dir=args.intake.parent)
    protocol_path = _protocol_path(args.output_dir)
    if protocol_path.exists():
        existing = search_protocol.load_protocol(protocol_path)
        if existing["protocol_id"] != protocol_document["protocol_id"]:
            raise SystemExit("output directory already contains a different protocol; use a new directory")
        state_path = _run_state_path(args.output_dir)
        if state_path.exists() and run_state.load_run_state(state_path).get("state") != "draft":
            raise SystemExit("output directory already contains a started run; plan in a new directory")
    search_protocol.save_protocol(protocol_path, protocol_document)
    state = run_state.create_run_state(
        protocol_document["protocol_id"],
        search_protocol.canonical_protocol_hash(protocol_document),
        initial_state="draft",
    )
    run_state.save_run_state(_run_state_path(args.output_dir), state)
    _write_protocol_summary(args.output_dir, protocol_document)
    print(json.dumps({
        "status": "draft",
        "questions": len(protocol_document["scope_review"]["questions"]),
        "research_purpose": protocol_document.get("research_purpose"),
        "journal_scope": protocol_document.get("journal_scope", {}).get("candidate_label"),
        "source_coverage": protocol_document.get("coverage_claim"),
        "cost": {
            "duration": protocol_document["execution_plan"].get("duration_class"),
            "request_limit": protocol_document["execution_plan"].get("request_limit"),
            "record_limit": protocol_document["execution_plan"].get("record_limit"),
        },
    }, ensure_ascii=False))
    return 0


def revise_protocol_plan(args: argparse.Namespace) -> int:
    path = _protocol_path(args.output_dir)
    protocol_document = search_protocol.load_protocol(path)
    answers = _answers_document(args.answers)
    protocol_document = search_protocol.revise_protocol(protocol_document, answers)
    search_protocol.save_protocol(path, protocol_document)
    state = run_state.create_run_state(
        protocol_document["protocol_id"],
        search_protocol.canonical_protocol_hash(protocol_document),
        initial_state="draft",
    )
    run_state.save_run_state(_run_state_path(args.output_dir), state)
    _write_protocol_summary(args.output_dir, protocol_document)
    print(json.dumps({
        "status": "draft",
        "remaining_questions": sum(
            item["status"] == "open" for item in protocol_document["scope_review"]["questions"]
        ),
    }, ensure_ascii=False))
    return 0


def confirm_protocol_plan(args: argparse.Namespace) -> int:
    path = _protocol_path(args.output_dir)
    protocol_document = search_protocol.load_protocol(path)
    if protocol_document["status"] != "confirmed":
        protocol_document = search_protocol.confirm_protocol(
            protocol_document, choice=args.choice, kind="explicit"
        )
        search_protocol.save_protocol(path, protocol_document, require_runnable=True)
    elif protocol_document.get("confirmation", {}).get("choice") != args.choice:
        raise SystemExit("protocol is already confirmed with a different choice")
    state_path = _run_state_path(args.output_dir)
    state = run_state.create_run_state(
        protocol_document["protocol_id"],
        search_protocol.canonical_protocol_hash(protocol_document),
        initial_state="confirmed",
    )
    run_state.save_run_state(state_path, state)
    _write_protocol_summary(args.output_dir, protocol_document)
    print(json.dumps({
        "status": "confirmed",
        "choice": protocol_document["confirmation"].get("choice"),
    }, ensure_ascii=False))
    return 0


def handoff_protocol_plan(args: argparse.Namespace) -> int:
    stages = [stage.strip() for stage in args.stages.split(",") if stage.strip()]
    try:
        path = workflow_consent.write_consent(
            args.output_dir, stages, allow_incomplete=args.allow_incomplete
        )
        document = json.loads(path.read_text(encoding="utf-8"))
    except workflow_consent.ConsentError as exc:
        raise SystemExit(str(exc)) from exc
    print(json.dumps({
        "workflow_consent": str(path),
        "approved_stages": document["approved_stages"],
        "completion_state": document["completion_state"],
    }))
    return 0


def _legacy_protocol(
    args: argparse.Namespace, queries: list[str], input_paths: list[Path]
) -> dict[str, Any]:
    explicit_groups = parse_concept_groups(args.concept_group)
    groups = [
        {"name": name, "terms": terms}
        for name, terms in sorted(explicit_groups.items())
    ]
    if not groups and queries:
        groups = [{"name": f"legacy-query-{index + 1}", "terms": [query]} for index, query in enumerate(queries)]
    intake = {
        "mode": args.mode or "quick",
        "compatibility_mode": "legacy-low-temperature",
        "research_question": " | ".join(queries) or "Screen imported lithium-battery records",
        "concept_groups": {"required": groups, "optional": [], "exclude": []},
        "input_files": [str(path) for path in input_paths],
        "inclusion_criteria": list(args.scope_note),
        "year_range": {"from": args.from_year, "to": args.to_year},
        "journal_pool_mode": "strict-only" if args.strict_only else "strict-and-supplement",
        "source_roles": [
            {"source": "OpenAlex", "tier": "T1", "role": "primary", "required": True},
            {"source": "Crossref", "tier": "T1", "role": "verification", "required": True},
            *([{"source": "Semantic Scholar", "tier": "T2", "role": "fallback", "required": False}] if args.semantic_scholar else []),
            *([{"source": "File import", "tier": "T3", "role": "import", "required": False}] if input_paths else []),
        ],
        "seed_papers": [{"doi": doi} for doi in args.seed_doi],
        "ranking": args.ranking,
        "pagination": {"limit": args.limit or (50 if (args.mode or "quick") == "quick" else 500), "per_page": args.per_page, "max_pages": args.max_pages or (1 if (args.mode or "quick") == "quick" else 5)},
        "assumptions": ["Generated by the Finder v0.2 CLI compatibility adapter."],
        "journal_profile": str(args.journal_profile),
        "warning_profile": str(args.warning_profile),
    }
    protocol_document = search_protocol.normalize_intake(intake, base_dir=Path.cwd())
    if args.confirm_scope:
        if intake["mode"] == "systematic":
            defaults = {
                item["id"]: item["default"]
                for item in protocol_document["scope_review"]["questions"]
            }
            if defaults:
                protocol_document = search_protocol.revise_protocol(protocol_document, defaults)
            protocol_document = search_protocol.confirm_protocol(
                protocol_document, choice="resolved", kind="explicit"
            )
        else:
            protocol_document = search_protocol.confirm_protocol(
                protocol_document, choice="defaults", kind="explicit"
            )
    return protocol_document


def verify_protocol_dependencies(
    protocol_document: Mapping[str, Any], output_dir: Path, journal_profile: Path, warning_profile: Path
) -> None:
    policies = protocol_document.get("policy_versions") or {}
    for key, path in (("journal_pool_sha256", journal_profile), ("warning_profile_sha256", warning_profile)):
        expected = normalize_space(policies.get(key))
        if expected and (not path.is_file() or file_sha256(path) != expected):
            raise SystemExit(f"protocol dependency changed: {path.name}; create and confirm a new protocol")
    try:
        search_protocol.resolve_input_files(protocol_document, verify=True)
    except search_protocol.ProtocolError as exc:
        raise SystemExit(f"protocol input changed or is unavailable: {exc}; create a new protocol") from exc
    if protocol_document.get("protocol_version") == search_protocol.PROTOCOL_VERSION:
        try:
            search_protocol.journal_profile.profile_rows_for_scope(
                protocol_document.get("journal_scope", {})
            )
        except search_protocol.journal_profile.JournalProfileError as exc:
            raise SystemExit(
                f"journal profile changed or is unavailable: {exc}; create a new protocol"
            ) from exc


def _seed_misses(records: list[dict[str, str]], seed_records: list[dict[str, str]]) -> list[str]:
    by_doi = {normalize_doi(record.get("doi")): record for record in records if normalize_doi(record.get("doi"))}
    misses = []
    for seed in seed_records:
        doi = normalize_doi(seed.get("doi"))
        match = by_doi.get(doi) if doi else next(
            (record for record in records if dedup_engine.token_jaccard(record.get("title"), seed.get("title")) >= 0.82), None
        )
        if match is None:
            misses.append(doi or normalize_space(seed.get("title")) or "unidentified seed")
    return misses


def _source_entries_for_protocol(
    source_report: SourceRunReport, protocol_document: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """Attach protocol roles and materialize configured sources that did not run."""

    entries = [dict(entry) for entry in source_report.records()]
    def source_key(value: Any) -> str:
        key = normalize_space(value).casefold()
        return re.sub(r"\s+import$", "", key)

    grouped: dict[str, list[Mapping[str, Any]]] = {}
    for role in protocol_document.get("source_roles", []):
        grouped.setdefault(source_key(role.get("source")), []).append(role)

    role_order = {
        "discovery": 0,
        "metadata-verification": 1,
        "fallback-discovery": 2,
        "citation-expansion": 3,
        "import": 4,
        "manual-access": 5,
    }
    for key, roles in grouped.items():
        source = normalize_space(roles[0].get("source"))
        tier = normalize_space(roles[0].get("tier")) or "manual"
        role_names = sorted(
            {normalize_space(role.get("role")) for role in roles},
            key=lambda value: (role_order.get(value, 99), value),
        )
        matches = [entry for entry in entries if source_key(entry["source"]) == key]
        if not matches:
            entries.append(
                {
                    "source": source or "unnamed source",
                    "tier": tier,
                    "status": "not-configured",
                    "availability": "not-checked",
                    "hits": 0,
                    "unique_additions": 0,
                    "failures": [],
                    "errors": [],
                    "fallback_used": False,
                }
            )
            matches = [entries[-1]]
        for entry in matches:
            entry["required"] = any(bool(role.get("required")) for role in roles)
            entry["role"] = role_names[0]
            entry["roles"] = role_names
            entry["planning_availability"] = sorted(
                {normalize_space(role.get("availability_hint")) or "enabled" for role in roles}
            )
            entry["counts_discovery_contribution"] = any(
                bool(role.get("counts_discovery_contribution")) for role in roles
            )
    tier_order = {"T1": 0, "T2": 1, "T3": 2, "manual": 3}
    return sorted(entries, key=lambda entry: (tier_order.get(entry.get("tier"), 9), entry["source"].casefold()))


def _hard_policy_violation(
    row: Mapping[str, str], decision: str, *, journal_filter_mode: str = "hard"
) -> str:
    if decision != "include":
        return ""
    if row.get("warning_status") == "listed":
        return "warning-listed records cannot be included"
    if row.get("publication_status") == "retracted":
        return "retracted records cannot be included"
    if journal_filter_mode == "hard" and row.get("journal_tier") == "outside-pool":
        return "out-of-pool records cannot be included"
    document_type = normalize_space(row.get("document_type")).casefold()
    if any(token in document_type for token in ("review", "perspective", "editorial", "conference")):
        return "non-Research Article records cannot be included"
    return ""


def apply_review_decisions(output_dir: Path, decisions_path: Path) -> dict[str, Any]:
    ledger_path = output_dir / "02-paper-ledger.csv"
    with ledger_path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        fields = list(reader.fieldnames or [])
        rows = list(reader)
    if fields != OUTPUT_LEDGER_FIELDS:
        raise SystemExit("论文清单与内部 schema v2 不匹配")
    with decisions_path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not {"record_id", "decision", "reason"}.issubset(reader.fieldnames or []):
            raise SystemExit("review decisions require record_id, decision, and reason columns")
        decisions = list(reader)
    by_id = {row["record_id"]: row for row in rows}
    protocol_document = search_protocol.load_protocol(_protocol_path(output_dir), require_runnable=True)
    applied = []
    seen = set()
    for item in decisions:
        record_id = normalize_space(item.get("record_id"))
        if not record_id or record_id in seen or record_id not in by_id:
            raise SystemExit(f"review decision has an unknown or duplicate record_id: {record_id or '<empty>'}")
        seen.add(record_id)
        try:
            decision = finder_schema.canonical_decision(item.get("decision"))
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc
        reason = normalize_space(item.get("reason"))
        if decision in {"exclude", "human-review"} and not reason:
            raise SystemExit(f"review reason is required for {decision}: {record_id}")
        row = by_id[record_id]
        if row["decision"] != "human-review":
            raise SystemExit(f"only human-review records may be adjudicated: {record_id}")
        violation = _hard_policy_violation(
            row,
            decision,
            journal_filter_mode=protocol_document.get("journal_scope", {}).get("filter_mode", "hard"),
        )
        if violation:
            raise SystemExit(f"hard policy violation for {record_id}: {violation}")
        row["decision"] = decision
        row["decision_reason"] = reason
        row["reason_code"] = "human-adjudication"
        applied.append({"protocol_id": protocol_document["protocol_id"], "record_id": record_id, "decision": decision, "reason": reason})
    write_csv(ledger_path, OUTPUT_LEDGER_FIELDS, rows)
    write_csv(output_dir / REVIEW_DECISIONS_FILENAME, REVIEW_DECISION_FIELDS, applied)
    review_rows = [row for row in rows if row["decision"] == "human-review"]
    checks = [f"- `{row['record_id']}` {row['title']}: {row['decision_reason'] or row['human_check']}" for row in review_rows]
    (output_dir / "04-human-check.md").write_text("# 待确认论文\n\n" + ("\n".join(checks) if checks else "无。\n"), encoding="utf-8")
    return {"applied": len(applied), "remaining_human_review": len(review_rows)}


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def merge_source_reports(target: SourceRunReport, incoming: SourceRunReport) -> SourceRunReport:
    for entry in incoming.records():
        availability = entry["availability"]
        if availability == "not-checked":
            continue
        if availability in {"unavailable", "partial"}:
            failures = entry.get("errors") or entry["failures"] or [availability]
            for failure in failures:
                target.record_failure(
                    entry["source"], entry["tier"], failure,
                    hits=entry["hits"], unique_additions=entry["unique_additions"],
                    fallback_used=entry["fallback_used"],
                )
        if availability in {"available", "partial"}:
            target.record_success(
                entry["source"], entry["tier"],
                hits=entry["hits"], unique_additions=entry["unique_additions"],
                fallback_used=entry["fallback_used"],
            )
    return target


def write_reproducibility_artifacts(
    output_dir: Path,
    *,
    mode: str,
    scope_confirmed: bool,
    scope_notes: list[str],
    queries: list[str],
    concept_groups: Mapping[str, Iterable[str]],
    from_year: int | None,
    to_year: int | None,
    strict_only: bool,
    journal_profile: Path,
    warning_profile: Path,
    per_page: int,
    max_pages: int,
    rounds: list[dict[str, Any]],
    records: list[dict[str, str]],
    source_report: SourceRunReport,
    seed_records: list[dict[str, str]],
    errors: list[dict[str, str]],
    citation_summary: Mapping[str, Any] | None = None,
    protocol_document: Mapping[str, Any] | None = None,
    input_paths: Iterable[Path] = (),
    limit: int | None = None,
    ranking: str = "composite",
    completion: Mapping[str, Any] | None = None,
    source_entries: list[dict[str, Any]] | None = None,
) -> None:
    decision_counts = {decision: 0 for decision in finder_schema.DECISIONS}
    for record in records:
        decision_counts[record.get("screening_decision", "human-review")] += 1
    stop_reason = "configured quick-search limit reached" if mode == "quick" else "configured pages completed"
    if errors:
        stop_reason += "; partial source failures are recorded"
    if citation_summary and (citation_summary.get("saturation") or {}).get("hint_reached"):
        stop_reason += "; citation-expansion low-yield stopping hint reached"
    protocol_document = dict(protocol_document or {})
    protocol_id = normalize_space(protocol_document.get("protocol_id"))
    request_fingerprints = []
    for item in rounds:
        query = normalize_space(item.get("query"))
        if not query:
            continue
        request = {
            "protocol_id": protocol_id,
            "query": query,
            "publication_years": {"from": from_year, "to": to_year},
            "pagination": {"per_page": per_page, "max_pages": max_pages, "limit": limit},
        }
        request_fingerprints.append(
            hashlib.sha256(
                json.dumps(request, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
            ).hexdigest()
        )
    manifest = {
        "schema_version": finder_schema.SCHEMA_VERSION,
        "protocol_version": protocol_document.get("protocol_version", "legacy"),
        "protocol_id": protocol_id,
        "protocol_hash": (
            search_protocol.canonical_protocol_hash(protocol_document) if protocol_document else ""
        ),
        "mode": mode,
        "research_purpose": protocol_document.get("research_purpose", ""),
        "source_strategy": protocol_document.get("source_strategy", ""),
        "coverage_claim": protocol_document.get("coverage_claim", ""),
        "queries": queries,
        "confirmed_scope": scope_confirmed,
        "scope_notes": scope_notes,
        "concept_groups": {name: list(values) for name, values in concept_groups.items()},
        "retrieved_at": utc_now(),
        "publication_years": {"from": from_year, "to": to_year},
        "journal_pool_mode": protocol_document.get(
            "journal_pool_mode",
            "strict-only" if strict_only else "strict-and-supplement",
        ),
        "journal_scope": dict(protocol_document.get("journal_scope") or {}),
        "journal_profile": {"name": journal_profile.name, "sha256": file_sha256(journal_profile)},
        "warning_profile": {"name": warning_profile.name, "sha256": file_sha256(warning_profile)},
        "code_version": "finder-v0.4.6",
        "pagination": {"per_page": per_page, "max_pages": max_pages, "limit": limit},
        "ranking": ranking,
        "seed_papers": list(protocol_document.get("seed_papers", [])),
        "inputs": [
            {"name": path.name, "sha256": file_sha256(path)}
            for path in sorted(input_paths, key=lambda value: value.name.casefold())
            if path.is_file()
        ],
        "request_fingerprints": sorted(set(request_fingerprints)),
        "rounds": rounds,
        "decision_counts": decision_counts,
        "stop_reason": stop_reason,
        "citation_expansion": dict(citation_summary or {}),
        "completion": dict(completion or {}),
    }
    (output_dir / "06-search-manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    source_status = {
        "schema_version": finder_schema.SCHEMA_VERSION,
        "sources": source_entries if source_entries is not None else source_report.records(),
        "errors": errors,
    }
    (output_dir / "07-source-status.json").write_text(
        json.dumps(source_status, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    by_doi = {normalize_doi(record.get("doi")): record for record in records if normalize_doi(record.get("doi"))}
    recall = ["# Seed-paper recall", ""]
    if not seed_records:
        recall.append("No seed papers were supplied.")
    for seed in seed_records:
        doi = normalize_doi(seed.get("doi"))
        label = doi or seed.get("title") or "unidentified seed"
        matched = by_doi.get(doi) if doi else next(
            (record for record in records if dedup_engine.token_jaccard(record.get("title"), seed.get("title")) >= 0.82),
            None,
        )
        if not matched:
            recall.append(f"- `{label}`: not retrieved; check keywords, year range, journal pool, source coverage, and document type.")
        elif matched.get("screening_decision") == "include":
            recall.append(f"- `{label}`: retrieved and included.")
        else:
            recall.append(
                f"- `{label}`: retrieved but {matched.get('screening_decision')}; "
                f"{matched.get('reason_code') or 'manual review required'}."
            )
    (output_dir / "08-recall-report.md").write_text("\n".join(recall) + "\n", encoding="utf-8")


def write_researcher_completion_summary(
    output_dir: Path,
    *,
    records: Sequence[Mapping[str, str]],
    source_entries: Sequence[Mapping[str, Any]],
    protocol_document: Mapping[str, Any],
    completion: Mapping[str, Any],
    errors: Sequence[Mapping[str, Any]],
) -> None:
    decisions = {"include": 0, "exclude": 0, "human-review": 0}
    exclusion_reasons: dict[str, int] = {}
    for record in records:
        public = public_record(record)
        decision = public["decision"]
        decisions[decision] = decisions.get(decision, 0) + 1
        if decision == "exclude":
            reason = public.get("reason_code") or "other"
            exclusion_reasons[reason] = exclusion_reasons.get(reason, 0) + 1

    strategy = protocol_document.get("source_strategy", "quick")
    completion_state = completion.get("state", "incomplete")
    result_level = {
        "quick": "快速摸底",
        "enhanced": "增强检索",
        "systematic": "系统检索" if completion_state == "complete" else "带限制系统检索",
    }.get(strategy, "检索结果")
    scope = protocol_document.get("journal_scope") or {}
    profile_summary = _profile_user_summary(scope) if scope else {
        "review_status": "legacy", "pending": 0, "added": 0, "removed": 0, "preferred": 0,
    }
    review_label = {
        "unreviewed": "尚未审核",
        "partial": "部分审核",
        "reviewed": "已完整审核",
        "legacy": "旧版兼容范围",
    }.get(profile_summary["review_status"], "状态未知")
    lines = [
        "# Finder 完成摘要",
        "",
        f"- 纳入论文：{decisions['include']} 篇",
        f"- 待确认论文：{decisions['human-review']} 篇",
        f"- 排除论文：{decisions['exclude']} 篇",
        f"- 当前结果层级：{result_level}",
        f"- 期刊范围：{scope.get('candidate_label', protocol_document.get('journal_pool_mode', 'configured profile'))}",
        f"- 期刊范围状态：{review_label}；{'仅用于排序' if scope.get('filter_mode') == 'ranking-only' else '用于硬筛选'}",
        f"- 期刊调整：新增 {profile_summary['added']} 本，优先关注 {profile_summary['preferred']} 本，移出范围 {profile_summary['removed']} 本，待定 {profile_summary['pending']} 本",
        f"- 下次复核：{scope.get('review_due', '未设置')}",
        f"- 适用范围：{protocol_document.get('coverage_claim', '未声明')}",
        f"- 完成状态：{completion_state}",
        "",
        "## 主要排除原因",
        "",
    ]
    if exclusion_reasons:
        lines.extend(
            f"- {reason}: {count} 篇"
            for reason, count in sorted(exclusion_reasons.items(), key=lambda item: (-item[1], item[0]))
        )
    else:
        lines.append("- 无")
    lines.extend(["", "## 来源状态", ""])
    visible_sources = [
        entry for entry in source_entries
        if entry.get("role") or entry.get("status") not in {"not-configured", "skipped"}
    ]
    for entry in visible_sources:
        roles = ", ".join(entry.get("roles") or [entry.get("role") or "unassigned"])
        lines.append(
            f"- {entry.get('source')}: {entry.get('status')}；角色 {roles}；"
            f"命中 {entry.get('hits', 0)}；独有新增 {entry.get('unique_additions', 0)}"
        )
    if errors:
        lines.extend(["", "来源失败不等于零结果；详细失败原因保存在来源状态文件中。"])
    if completion_state == "failed":
        stop_reason = "可用来源均未完成有效检索，运行已停止；来源失败不代表检索结果为零。"
    elif completion_state == "incomplete":
        stop_reason = "必需来源失败、未配置或未提供，当前结果未达到已确认检索范围；已保留可用结果。"
    else:
        stop_reason = (
            "已达到已确认的快速检索查询、分页或记录上限。"
            if strategy == "quick"
            else "已完成已确认的查询与分页；来源限制和种子状态已记录。"
        )
        if errors:
            stop_reason += " 部分来源失败，当前结果仅基于成功返回的来源。"
        if completion_state == "review-required":
            stop_reason += " 种子召回或待确认论文仍需研究者处理。"
    lines.extend(
        [
            "",
            "## 停止理由",
            "",
            stop_reason,
            "",
            "## 下一步",
            "",
            "以下操作均需单独确认：",
            "",
            "1. 扩展来源或加入种子论文继续查漏",
            "2. 审核或收紧期刊范围，或只保留实验研究",
            "3. 获取全文",
            "4. 开始结构化阅读",
            "5. 为已有文稿补充引用",
        ]
    )
    (output_dir / "05-tryout-feedback.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def validate_ledger(path: Path, pool: list[dict[str, str]] | None = None) -> dict[str, Any]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        headers = reader.fieldnames or []
        raw = list(reader)
    missing = [field for field in OUTPUT_LEDGER_FIELDS if field not in headers]
    issues = []
    seen_doi, seen_identity = {}, {}
    for number, row in enumerate(raw, 2):
        for contract_issue in finder_schema.validate_ledger_row(row):
            issues.append({"row": number, "field": contract_issue.field, "issue": contract_issue.message})
        doi = normalize_doi(row.get("doi"))
        if row.get("doi") and not doi:
            issues.append({"row": number, "field": "doi", "issue": "invalid DOI"})
        identity = f"{normalize_key(row.get('title'))}|{author_key(row.get('first_author'))}"
        if doi and doi in seen_doi:
            issues.append({"row": number, "field": "doi", "issue": f"duplicate of row {seen_doi[doi]}"})
        if identity != "|" and identity in seen_identity:
            issues.append({"row": number, "field": "title", "issue": f"duplicate title/author of row {seen_identity[identity]}"})
        if doi:
            seen_doi[doi] = number
        if identity != "|":
            seen_identity[identity] = number
        pool_view = {"journal": row.get("journal", ""), "journal_issn_eissn": row.get("issn", "")}
        if pool is not None and row.get("decision") == "include" and not match_pool(pool_view, pool):
            issues.append({"row": number, "field": "journal", "issue": "included journal is outside configured pool"})
        if row.get("decision") not in {"include", "exclude", "human-review"}:
            issues.append({"row": number, "field": "decision", "issue": "invalid decision"})
    return {"valid": not missing and not issues, "row_count": len(raw), "missing_columns": missing, "issues": issues}


def validate_output_dir(output_dir: Path) -> dict[str, Any]:
    expected = {
        "00-intake.md", "01-search-plan.md", "02-paper-ledger.csv", "03-download-queue.csv",
        "04-human-check.md", "05-tryout-feedback.md", "06-search-manifest.json",
        "07-source-status.json", "08-recall-report.md", "papers",
    }
    protocol_path = _protocol_path(output_dir)
    state_path = _run_state_path(output_dir)
    v03 = protocol_path.exists() or state_path.exists()
    if v03:
        expected.update({PROTOCOL_FILENAME, run_state.RUN_STATE_FILENAME})
    optional = {
        "checkpoints", "09-candidate-review.html", REVIEW_DECISIONS_FILENAME,
        RESEARCH_BRIEF_FILENAME, workflow_consent.CONSENT_FILENAME,
    }
    missing = sorted(name for name in expected if not (output_dir / name).exists())
    extra = sorted(path.name for path in output_dir.iterdir() if path.name not in expected | optional) if output_dir.exists() else []
    ledger_path = output_dir / "02-paper-ledger.csv"
    ledger = validate_ledger(ledger_path) if ledger_path.exists() else {"valid": False, "row_count": 0, "missing_columns": [], "issues": []}
    protocol_report: dict[str, Any] = {"present": protocol_path.exists(), "valid": not v03}
    state_report: dict[str, Any] = {"present": state_path.exists(), "valid": not v03, "state": "legacy-run" if not v03 else ""}
    protocol_document: dict[str, Any] | None = None
    if protocol_path.exists():
        try:
            protocol_document = search_protocol.load_protocol(protocol_path, require_runnable=True)
            protocol_report = {"present": True, "valid": True, "protocol_id": protocol_document["protocol_id"]}
            bound_brief = search_protocol.research_brief_from_protocol(
                protocol_document, require_current=True
            )
            if bound_brief is not None:
                brief_path = output_dir / RESEARCH_BRIEF_FILENAME
                if not brief_path.exists():
                    missing.append(RESEARCH_BRIEF_FILENAME)
                else:
                    saved_brief = json.loads(brief_path.read_text(encoding="utf-8"))
                    if saved_brief != bound_brief:
                        protocol_report = {
                            "present": True,
                            "valid": False,
                            "error": "research brief does not match the confirmed search scope",
                        }
        except (OSError, json.JSONDecodeError, search_protocol.ProtocolError) as exc:
            protocol_report = {"present": True, "valid": False, "error": str(exc)}
    if state_path.exists():
        try:
            state = run_state.load_run_state(state_path)
            report = run_state.validate_run_state(
                state,
                expected_protocol_id=protocol_document.get("protocol_id") if protocol_document else None,
                expected_protocol_hash=search_protocol.canonical_protocol_hash(protocol_document) if protocol_document else None,
            )
            state_report = {"present": True, **report, "state": state.get("state", "")}
        except (OSError, json.JSONDecodeError, run_state.RunStateError) as exc:
            state_report = {"present": True, "valid": False, "state": "", "issues": [str(exc)]}
    valid = not missing and not extra and ledger["valid"] and protocol_report["valid"] and state_report["valid"]
    return {
        "valid": valid,
        "missing_outputs": missing,
        "extra_outputs": extra,
        "ledger": ledger,
        "protocol": protocol_report,
        "run_state": state_report,
        "completion": state_report.get("state", "legacy-run"),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    plan = sub.add_parser("plan", help="Turn an intake into a draft Finder search plan")
    plan.add_argument("--intake", type=Path, required=True)
    plan.add_argument("--output-dir", type=Path, required=True)
    plan.add_argument("--project-root", type=Path)
    revise = sub.add_parser("revise", help="Apply structured answers to declared scope questions")
    revise.add_argument("--output-dir", type=Path, required=True)
    revise.add_argument("--answers", type=Path, required=True)
    confirm = sub.add_parser("confirm", help="Confirm the current search scope and expected cost")
    confirm.add_argument("--output-dir", type=Path, required=True)
    confirm.add_argument("--choice", choices=search_protocol.CONFIRMATION_CHOICES, required=True)
    run = sub.add_parser("run", help="Run search/import, screening, and deduplication")
    run.add_argument("--mode", choices=("quick", "systematic"))
    run.add_argument("--query", action="append")
    run.add_argument("--confirm-scope", action="store_true", help="Confirm the research boundary before systematic search")
    run.add_argument("--scope-note", action="append", default=[], help="Record an included or excluded research-boundary decision")
    run.add_argument("--concept-group", action="append", default=[], metavar="NAME=TERM1|TERM2")
    run.add_argument("--input", type=Path, nargs="+", action="append", default=[])
    run.add_argument("--search-with-import", action="store_true", help="Also query public APIs when import files are supplied")
    run.add_argument("--format", choices=("auto", "tabular", "csv", "tsv", "ris", "bibtex", "wos", "scopus"), default="auto")
    run.add_argument("--output-dir", type=Path, required=True)
    run.add_argument("--journal-profile", type=Path)
    run.add_argument("--warning-profile", type=Path)
    run.add_argument("--from-year", type=int)
    run.add_argument("--to-year", type=int)
    run.add_argument("--strict-only", action="store_true")
    run.add_argument("--offline-fixture", type=Path)
    run.add_argument("--skip-download", action="store_true")
    run.add_argument("--limit", type=int)
    run.add_argument("--per-page", type=int)
    run.add_argument("--max-pages", type=int)
    run.add_argument("--mailto")
    run.add_argument("--semantic-scholar", action="store_true")
    run.add_argument("--seed-doi", action="append", default=[])
    run.add_argument("--seed-file", type=Path, action="append", default=[])
    run.add_argument("--expand-citations", action="store_true")
    run.add_argument("--citation-direction", action="append", choices=("reference", "cited-by", "both"), default=[])
    run.add_argument("--citation-rounds", type=int)
    run.add_argument("--citation-pages", type=int)
    run.add_argument("--saturation-low-new", type=int)
    run.add_argument("--saturation-rounds", type=int)
    run.add_argument("--ranking", choices=tuple(RANKING_MODE_MAP))
    run.add_argument("--review-html", action=argparse.BooleanOptionalAction, default=None)
    run.add_argument("--min-pdf-bytes", type=int, default=1024)
    resume = sub.add_parser("resume", help="Resume a confirmed protocol from its checkpoints")
    resume.add_argument("--output-dir", type=Path, required=True)
    resume.add_argument("--offline-fixture", type=Path)
    resume.add_argument("--skip-download", action="store_true")
    resume.add_argument("--mailto")
    resume.add_argument("--review-html", action=argparse.BooleanOptionalAction, default=None)
    resume.add_argument("--min-pdf-bytes", type=int, default=1024)
    review = sub.add_parser("review", help="Generate review HTML or apply review decisions")
    review.add_argument("--output-dir", type=Path, required=True)
    review.add_argument("--apply", type=Path)
    handoff = sub.add_parser("handoff", help="Approve selected downstream Skills for this Finder paper list")
    handoff.add_argument("--output-dir", type=Path, required=True)
    handoff.add_argument("--stages", required=True, help="Comma-separated reader,citation,downloader stages")
    handoff.add_argument("--allow-incomplete", action="store_true")
    validate = sub.add_parser("validate", help="Validate the complete Finder output contract")
    validate.add_argument("--output-dir", type=Path, required=True)
    validate.add_argument("--report", type=Path)
    validate.add_argument("--completion", action="store_true", help="Also require a completed run state")
    journals = sub.add_parser(
        "journals", help="Manage the current project's journal priority range"
    )
    journal_commands = journals.add_subparsers(dest="journals_command", required=True)

    def journal_command(name: str, help_text: str) -> argparse.ArgumentParser:
        command = journal_commands.add_parser(name, help=help_text)
        command.add_argument(
            "--project-root", type=Path, default=Path.cwd(),
            help="Research project root; defaults to the current directory",
        )
        return command

    journals_init = journal_command("init", "Load the bundled 51-journal starting range")
    journals_init.add_argument("--base-profile", type=Path)
    journal_command("status", "Show review progress and available filtering mode")
    journals_add = journal_command("add", "Add a journal by name and/or ISSN")
    journals_add.add_argument("--journal")
    journals_add.add_argument("--issn")
    journals_add.add_argument("--priority", choices=journal_workspace.PRIORITIES, default="default")
    journals_add.add_argument("--topic-tags", default="unclassified")
    journals_set = journal_command("set", "Record one journal review decision")
    journals_set.add_argument("--journal")
    journals_set.add_argument("--issn")
    journals_set.add_argument("--decision", choices=journal_workspace.DECISIONS, required=True)
    journals_set.add_argument("--priority", choices=journal_workspace.PRIORITIES)
    journals_set.add_argument("--reason", default="")
    journals_import = journal_command("import", "Import a bounded review-decision CSV")
    journals_import.add_argument("--input", type=Path, required=True)
    journals_review = journal_command("review", "Generate the standalone offline review page")
    journals_review.add_argument("--output-dir", type=Path)
    journals_preview = journal_command("preview", "Preview counts before applying a profile")
    journals_preview.add_argument(
        "--filter-mode", choices=search_protocol.journal_profile.FILTER_MODES,
        default="ranking-only",
    )
    journals_apply = journal_command("apply", "Apply an immutable project profile version")
    journals_apply.add_argument("--profile-id", default="project-journals")
    journals_apply.add_argument("--profile-version")
    journals_apply.add_argument(
        "--filter-mode", choices=search_protocol.journal_profile.FILTER_MODES,
        default="ranking-only",
    )
    journals_apply.add_argument("--as-of")
    journals_apply.add_argument("--review-due")
    journals_apply.add_argument(
        "--confirm", action="store_true",
        help="Confirm the previewed decisions and create a new immutable profile version",
    )
    journals_export = journal_command("export", "Export review decisions for reuse")
    journals_export.add_argument("--output", type=Path)
    return parser


def parse_concept_groups(values: Iterable[str]) -> dict[str, list[str]]:
    groups: dict[str, list[str]] = {}
    for value in values:
        if "=" not in value:
            raise SystemExit("--concept-group must use NAME=TERM1|TERM2")
        name, terms = value.split("=", 1)
        name = normalize_space(name)
        parsed = [normalize_space(term) for term in terms.split("|") if normalize_space(term)]
        if not name or not parsed:
            raise SystemExit("--concept-group requires a non-empty name and at least one term")
        groups.setdefault(name, []).extend(term for term in parsed if term not in groups.get(name, []))
    return groups


def add_domain_concept_defaults(
    queries: Iterable[str], groups: dict[str, list[str]]
) -> dict[str, list[str]]:
    """Add auditable lithium-battery synonyms only when the query activates them."""
    text = " ".join(queries).casefold()
    defaults: list[tuple[str, tuple[str, ...], tuple[str, ...]]] = [
        (
            "battery-system",
            ("battery", "lithium ion", "lithium-ion", "cell", "pack"),
            ("battery", "lithium ion battery", "lithium-ion battery", "battery cell", "battery pack"),
        ),
        (
            "temperature-condition",
            ("low temperature", "low-temperature", "cold", "subzero"),
            ("low temperature", "low-temperature", "cold", "cold start", "cold-start", "subzero", "sub-zero"),
        ),
        (
            "thermal-process",
            ("heating", "thermal", "preheat", "warm"),
            ("heating", "preheating", "thermal", "warm up", "warm-up", "internal heating", "pulse heating"),
        ),
    ]
    for name, triggers, terms in defaults:
        if any(trigger in text for trigger in triggers):
            bucket = groups.setdefault(name, [])
            bucket.extend(term for term in terms if term not in bucket)
    return groups


def _execute_run(
    args: argparse.Namespace,
    protocol_document: Mapping[str, Any],
    *,
    legacy_invocation: bool,
) -> int:
    if args.command == "run":
        input_paths = [path for group in args.input for path in group]
        queries = [normalize_space(query) for query in (args.query or []) if normalize_space(query)]
        if not queries and not input_paths and not args.offline_fixture:
            raise SystemExit("run requires --query, --input, or --offline-fixture")
        if args.mode == "systematic" and not args.confirm_scope:
            raise SystemExit("systematic mode requires --confirm-scope after confirming the research boundary")
        if args.from_year and args.to_year and args.from_year > args.to_year:
            raise SystemExit("--from-year cannot be later than --to-year")
        if args.per_page < 1 or args.per_page > 200:
            raise SystemExit("--per-page must be between 1 and 200")
        concept_groups = (
            add_domain_concept_defaults(queries, parse_concept_groups(args.concept_group))
            if legacy_invocation
            else _protocol_groups(protocol_document)
        )
        limit = args.limit if args.limit is not None else (50 if args.mode == "quick" else 500)
        max_pages = args.max_pages if args.max_pages is not None else (1 if args.mode == "quick" else 5)
        if limit < 1 or max_pages < 1:
            raise SystemExit("--limit and --max-pages must be positive")
        pool = apply_warning_profile(load_journal_pool(args.journal_profile), args.warning_profile)
        records: list[dict[str, str]] = []
        errors: list[dict[str, str]] = []
        rounds: list[dict[str, Any]] = []
        source_report = SourceRunReport()
        runtime: RetryingHttp | None = None
        runtime_source_policy = getattr(args, "runtime_source_policy", {
            "openalex_discovery": True,
            "crossref_verification": True,
            "crossref_fallback": True,
            "semantic_scholar": bool(args.semantic_scholar),
            "citation_expansion": bool(args.expand_citations),
            "fallback_on_empty_discovery": True,
        })
        for path in input_paths:
            try:
                imported = import_path(path, args.format)
                records.extend(imported)
                source_label = "Scopus import" if "scopus" in f"{args.format} {path.name}".lower() else "WoS import" if "wos" in f"{args.format} {path.name}".lower() else "File import"
                source_report.record_success(source_label, "T3", hits=len(imported), unique_additions=len(imported))
            except Exception as exc:
                errors.append({"source": str(path), "operation": "import", "error": str(exc)})
                source_report.record_failure("File import", "T3", str(exc))
        if args.offline_fixture:
            try:
                found, fixture_errors = fixture_records(
                    args.offline_fixture,
                    pool,
                    args.strict_only,
                    journal_filter_mode=args.journal_filter_mode,
                    use_semantic_scholar=args.semantic_scholar,
                )
                records.extend(found)
                errors.extend(fixture_errors)
                fixture_payload = json.loads(args.offline_fixture.read_text(encoding="utf-8"))
                if isinstance(fixture_payload, Mapping) and "openalex" in fixture_payload:
                    openalex_raw = (fixture_payload.get("openalex") or {}).get("records") or []
                    semantic_raw = (fixture_payload.get("semantic_scholar") or {}).get("records") or []
                    crossref_raw = (fixture_payload.get("crossref") or {}).get("records") or []
                    openalex_fixture_records = [openalex_record(item) for item in openalex_raw]
                    semantic_fixture_records = [semantic_scholar_record(item) for item in semantic_raw] if args.semantic_scholar else []
                    openalex_unique = len(deduplicate(openalex_fixture_records))
                    semantic_unique = max(
                        0,
                        len(deduplicate([*openalex_fixture_records, *semantic_fixture_records])) - openalex_unique,
                    )
                    source_report.record_success(
                        "OpenAlex", "T1", hits=len(openalex_raw), unique_additions=openalex_unique
                    )
                    source_report.record_success(
                        "Crossref", "T1", hits=len(crossref_raw), unique_additions=0
                    )
                    if args.semantic_scholar:
                        source_report.record_success(
                            "Semantic Scholar", "T2", hits=len(semantic_raw), unique_additions=semantic_unique
                        )
                else:
                    source_report.record_success("OpenAlex", "T1", hits=len(found), unique_additions=len(found))
                if fixture_errors:
                    source_report.record_failure("Crossref", "T1", "; ".join(error.get("error", "unknown error") for error in fixture_errors))
            except Exception as exc:
                errors.append({"source": str(args.offline_fixture), "operation": "offline-fixture", "error": str(exc)})
                source_report.record_failure("OpenAlex", "T1", str(exc))
        elif queries and (not input_paths or args.search_with_import):
            runtime = RetryingHttp(mailto=args.mailto)
            source_report = preflight_sources(
                http=runtime,
                endpoints=_preflight_endpoints_for_policy(runtime_source_policy),
            )
            found, search_errors, rounds = search_records_paginated(
                queries,
                limit=limit,
                per_page=args.per_page,
                max_pages=max_pages,
                pool=pool,
                strict_only=args.strict_only,
                journal_filter_mode=args.journal_filter_mode,
                http_get=runtime.get,
                checkpoint_root=args.output_dir / "checkpoints",
                source_report=source_report,
                use_semantic_scholar=args.semantic_scholar,
                use_openalex=runtime_source_policy["openalex_discovery"],
                use_crossref_verification=runtime_source_policy["crossref_verification"],
                use_crossref_fallback=runtime_source_policy["crossref_fallback"],
                fallback_on_empty_discovery=runtime_source_policy["fallback_on_empty_discovery"],
                crossref_verification_limit=search_protocol.metadata_verification_limit(
                    protocol_document
                ),
                from_year=args.from_year,
                to_year=args.to_year,
                protocol_id=protocol_document["protocol_id"],
            )
            records.extend(found)
            errors.extend(search_errors)
        records = deduplicate(records)
        seed_records = [dict(default_record(), doi=normalize_doi(doi)) for doi in args.seed_doi]
        if not legacy_invocation:
            seed_records.extend(
                dict(
                    default_record(),
                    doi=normalize_doi(seed.get("doi")),
                    title=normalize_space(seed.get("title")),
                    first_author=normalize_space(seed.get("first_author")),
                    publication_date=normalize_space(seed.get("year")),
                )
                for seed in protocol_document.get("seed_papers", [])
            )
        for path in args.seed_file:
            try:
                seed_records.extend(import_path(path))
            except Exception as exc:
                errors.append({"source": path.name, "operation": "seed-import", "error": str(exc)})
        citation_summary: dict[str, Any] = {}
        if args.expand_citations:
            citation_seeds = sorted({
                seed
                for seed in [
                    *(normalize_doi(record.get("doi")) for record in seed_records),
                    *(citation_expansion.normalize_openalex_id(record.get("source_record_ids")) for record in seed_records),
                ]
                if seed
            })
            if not citation_seeds:
                raise SystemExit("--expand-citations requires at least one --seed-doi or seed-file DOI/OpenAlex ID")
            if args.citation_rounds < 1 or args.citation_pages < 1:
                raise SystemExit("--citation-rounds and --citation-pages must be positive")
            if args.saturation_low_new < 0 or args.saturation_rounds < 1:
                raise SystemExit("--saturation-low-new must be non-negative and --saturation-rounds positive")
            if runtime is None:
                runtime = RetryingHttp(mailto=args.mailto)
                merge_source_reports(
                    source_report,
                    preflight_sources(
                        http=runtime,
                        endpoints=_preflight_endpoints_for_policy(
                            runtime_source_policy, citation_only=True
                        ),
                    ),
                )
            expansion = citation_expansion.expand_citations(
                citation_seeds,
                http_get=runtime,
                directions=args.citation_direction or ("both",),
                rounds=args.citation_rounds,
                per_page=args.per_page,
                max_pages=args.citation_pages,
                known_records=records,
                checkpoint_store=CheckpointStore(
                    args.output_dir / "checkpoints" / "citations",
                    protocol_id=protocol_document["protocol_id"],
                ),
                low_new_threshold=args.saturation_low_new,
                consecutive_low_rounds=args.saturation_rounds,
            )
            records.extend(dict(candidate) for candidate in expansion["candidates"])
            records = deduplicate(records)
            errors.extend(dict(failure) for failure in expansion["failures"])
            rounds.extend({"phase": "citation-expansion", **item} for item in expansion["rounds"])
            citation_summary = {
                key: value for key, value in expansion.items() if key != "candidates"
            }
            citation_summary["candidate_count"] = len(expansion["candidates"])
            openalex = next(item for item in source_report.records() if item["source"] == "OpenAlex")
            expansion_hits = sum(int(item.get("hits", 0)) for item in expansion["rounds"])
            total_hits = openalex["hits"] + expansion_hits
            total_unique = min(total_hits, openalex["unique_additions"] + len(expansion["candidates"]))
            for failure in expansion["failures"]:
                source_report.record_failure(
                    "OpenAlex", "T1", str(failure.get("error") or "citation expansion failed"),
                    hits=total_hits, unique_additions=total_unique,
                )
            source_report.record_success("OpenAlex", "T1", hits=total_hits, unique_additions=total_unique)
        for record in records:
            apply_pool_policy(
                record,
                pool,
                args.strict_only,
                filter_mode=args.journal_filter_mode,
            )
            apply_year_range(record, args.from_year, args.to_year)
            apply_quality_policy(record)
            if not legacy_invocation:
                apply_protocol_topic_policy(record, protocol_document)
            elif queries or concept_groups:
                apply_topic_policy(record, queries, concept_groups)
        records = rank_records(
            records,
            args.ranking,
            seed_records,
            journal_scope=None if legacy_invocation else protocol_document.get("journal_scope"),
        )
        source_entries = _source_entries_for_protocol(source_report, protocol_document)
        assessment = run_state.assess_completion(
            "systematic" if args.mode == "systematic" else "quick",
            source_entries,
            record_count=len(records),
            missing_seeds=_seed_misses(records, seed_records),
            unresolved_reviews=sum(
                1 for record in records
                if public_record(record)["decision"] == "human-review"
            ),
        )
        write_outputs(args.output_dir, records, errors)
        write_run_context(args.output_dir, queries, input_paths, args.journal_profile, args.warning_profile, args.from_year, args.to_year, args.strict_only, args.offline_fixture, args.skip_download, errors, args.mode, args.scope_note)
        _write_protocol_summary(args.output_dir, protocol_document)
        write_reproducibility_artifacts(
            args.output_dir,
            mode=args.mode,
            scope_confirmed=args.mode == "quick" or args.confirm_scope,
            scope_notes=args.scope_note,
            queries=queries,
            concept_groups=concept_groups,
            from_year=args.from_year,
            to_year=args.to_year,
            strict_only=args.strict_only,
            journal_profile=args.journal_profile,
            warning_profile=args.warning_profile,
            per_page=args.per_page,
            max_pages=max_pages,
            rounds=rounds,
            records=records,
            source_report=source_report,
            seed_records=seed_records,
            errors=errors,
            citation_summary=citation_summary,
            protocol_document=protocol_document,
            input_paths=input_paths,
            limit=limit,
            ranking=args.ranking,
            completion=assessment.as_dict(),
            source_entries=source_entries,
        )
        write_researcher_completion_summary(
            args.output_dir,
            records=records,
            source_entries=source_entries,
            protocol_document=protocol_document,
            completion=assessment.as_dict(),
            errors=errors,
        )
        queue = []
        if not args.skip_download:
            records, queue = download_records(
                args.output_dir / "02-paper-ledger.csv",
                args.output_dir,
                args.min_pdf_bytes,
                http_get=runtime.get if runtime else urllib_get,
                prior_errors=errors,
                allow_local_urls=bool(args.offline_fixture),
            )
        create_review = args.review_html if args.review_html is not None else (args.mode == "systematic" or len(records) > 30)
        if create_review:
            review_html.generate_review_html(args.output_dir / "02-paper-ledger.csv")
        state_path = _run_state_path(args.output_dir)
        state = run_state.load_run_state(state_path)
        state = run_state.with_run_findings(
            state,
            limitations=assessment.limitations,
            review_reasons=assessment.review_reasons,
            errors=assessment.errors,
        )
        state = run_state.transition_run_state(
            state,
            assessment.state,
            reason="retrieval and screening completed",
            details={"records": len(records), "source_errors": len(errors)},
        )
        run_state.save_run_state(state_path, state)
        decision_counts = {"include": 0, "exclude": 0, "human-review": 0}
        for record in records:
            decision = public_record(record)["decision"]
            decision_counts[decision] += 1
        print(json.dumps({
            "records": len(records),
            "included_papers": decision_counts["include"],
            "papers_requiring_confirmation": decision_counts["human-review"],
            "excluded_papers": decision_counts["exclude"],
            "queued": len(queue),
            "source_errors": len(errors),
            "completion": assessment.state,
            "result_level": protocol_document.get("source_strategy", "quick"),
            "journal_scope_preset": protocol_document.get("journal_scope", {}).get("preset"),
            "protocol_id": protocol_document["protocol_id"],
            "output_dir": str(args.output_dir),
        }))
        return 0 if records or not errors else 1
    raise AssertionError("run dispatcher received a non-run command")


def _scientific_overrides(args: argparse.Namespace) -> list[str]:
    checks = {
        "--mode": getattr(args, "mode", None),
        "--confirm-scope": getattr(args, "confirm_scope", False),
        "--query": getattr(args, "query", None),
        "--scope-note": getattr(args, "scope_note", None),
        "--concept-group": getattr(args, "concept_group", None),
        "--input": getattr(args, "input", None),
        "--search-with-import": getattr(args, "search_with_import", False),
        "--format": getattr(args, "format", "auto") != "auto",
        "--from-year": getattr(args, "from_year", None),
        "--to-year": getattr(args, "to_year", None),
        "--strict-only": getattr(args, "strict_only", False),
        "--limit": getattr(args, "limit", None) is not None,
        "--per-page": getattr(args, "per_page", None) is not None,
        "--max-pages": getattr(args, "max_pages", None) is not None,
        "--semantic-scholar": getattr(args, "semantic_scholar", False),
        "--seed-doi": getattr(args, "seed_doi", None),
        "--seed-file": getattr(args, "seed_file", None),
        "--expand-citations": getattr(args, "expand_citations", False),
        "--citation-direction": getattr(args, "citation_direction", None),
        "--citation-rounds": getattr(args, "citation_rounds", None) is not None,
        "--citation-pages": getattr(args, "citation_pages", None) is not None,
        "--saturation-low-new": getattr(args, "saturation_low_new", None) is not None,
        "--saturation-rounds": getattr(args, "saturation_rounds", None) is not None,
        "--ranking": getattr(args, "ranking", None),
    }
    return [flag for flag, value in checks.items() if value]


def _configure_protocol_run(
    args: argparse.Namespace, protocol_document: Mapping[str, Any]
) -> None:
    pagination = protocol_document["pagination"]
    mode = protocol_document["mode"]
    args.command = "run"
    args.mode = "systematic" if mode == "systematic" else "quick"
    args.query = list(protocol_document.get("compiled_queries") or [])
    args.confirm_scope = True
    args.scope_note = [
        *(f"include: {value}" for value in protocol_document.get("inclusion_criteria", [])),
        *(f"exclude: {value}" for value in protocol_document.get("exclusion_criteria", [])),
        *(f"assumption: {value}" for value in protocol_document.get("assumptions", [])),
    ]
    args.concept_group = []
    inputs = list(search_protocol.resolve_input_files(protocol_document, verify=True))
    args.input = [inputs] if inputs else []
    has_public_discovery = any(
        item.get("tier") in {"T1", "T2"}
        and item.get("role") in {"primary", "fallback", "discovery", "fallback-discovery"}
        and item.get("availability_hint", "enabled") == "enabled"
        for item in protocol_document.get("source_roles", [])
    )
    args.search_with_import = bool(inputs and args.query and has_public_discovery)
    args.format = "auto"
    journal_scope = protocol_document.get("journal_scope") or {}
    if protocol_document.get("protocol_version") == search_protocol.PROTOCOL_VERSION:
        args.journal_profile = _snapshot_for_scope(journal_scope).pool_path
    else:
        args.journal_profile = getattr(args, "journal_profile", None) or default_journal_profile()
    args.warning_profile = getattr(args, "warning_profile", None) or default_warning_profile()
    args.from_year = protocol_document["year_range"].get("from")
    args.to_year = protocol_document["year_range"].get("to")
    args.strict_only = protocol_document["journal_pool_mode"] == "strict-only"
    args.journal_filter_mode = journal_scope.get("filter_mode", "hard")
    args.journal_scope = dict(journal_scope)
    args.source_strategy = protocol_document.get("source_strategy", "quick")
    args.runtime_source_policy = _runtime_source_policy(protocol_document)
    args.limit = pagination["limit"]
    args.per_page = pagination["per_page"]
    args.max_pages = pagination["max_pages"]
    args.semantic_scholar = args.runtime_source_policy["semantic_scholar"]
    args.seed_doi = []
    args.seed_file = []
    args.expand_citations = args.runtime_source_policy["citation_expansion"]
    args.citation_direction = []
    args.citation_rounds = 1
    args.citation_pages = 1
    args.saturation_low_new = 2
    args.saturation_rounds = int(protocol_document.get("stopping", {}).get("max_stagnant_rounds", 2)) or 1
    args.ranking = protocol_document["ranking"]
    args.offline_fixture = getattr(args, "offline_fixture", None)
    args.skip_download = (
        True
        if protocol_document.get("protocol_version") == search_protocol.PROTOCOL_VERSION
        else bool(getattr(args, "skip_download", False))
    )
    args.mailto = getattr(args, "mailto", None)
    args.review_html = getattr(args, "review_html", None)
    args.min_pdf_bytes = getattr(args, "min_pdf_bytes", 1024)


def _start_run_state(output_dir: Path, protocol_document: Mapping[str, Any]) -> None:
    state_path = _run_state_path(output_dir)
    protocol_hash = search_protocol.canonical_protocol_hash(protocol_document)
    if state_path.exists():
        state = run_state.load_run_state(state_path)
        run_state.assert_valid_run_state(
            state,
            expected_protocol_id=protocol_document["protocol_id"],
            expected_protocol_hash=protocol_hash,
        )
    else:
        state = run_state.create_run_state(
            protocol_document["protocol_id"], protocol_hash, initial_state="confirmed"
        )
    state = run_state.transition_run_state(state, "running", reason="execution started")
    run_state.save_run_state(state_path, state)


def _mark_run_interrupted(output_dir: Path, error: BaseException) -> None:
    path = _run_state_path(output_dir)
    if not path.exists():
        return
    try:
        state = run_state.load_run_state(path)
        target = "paused" if isinstance(error, KeyboardInterrupt) else "failed"
        state = run_state.transition_run_state(
            state,
            target,
            reason="execution interrupted" if target == "paused" else "execution failed",
            details={"error_type": type(error).__name__, "message": str(error)},
        )
        run_state.save_run_state(path, state)
    except (OSError, ValueError):
        return


def _review_command(args: argparse.Namespace) -> int:
    ledger_path = args.output_dir / "02-paper-ledger.csv"
    if args.apply is None:
        destination = review_html.generate_review_html(ledger_path)
        print(json.dumps({"review_html": str(destination)}))
        return 0
    result = apply_review_decisions(args.output_dir, args.apply)
    state_path = _run_state_path(args.output_dir)
    if state_path.exists():
        state = run_state.load_run_state(state_path)
        if state["state"] == "review-required":
            remaining_reasons = [
                reason for reason in state.get("review_reasons", [])
                if reason.startswith("seed not recalled:")
            ]
            if result["remaining_human_review"]:
                remaining_reasons.append(
                    f"{result['remaining_human_review']} unresolved human-review record(s)"
                )
            state = run_state.with_run_findings(
                state,
                limitations=state.get("limitations", []),
                review_reasons=remaining_reasons,
                errors=state.get("errors", []),
            )
            if not remaining_reasons:
                target = "complete-with-limitations" if state.get("limitations") else "complete"
                state = run_state.transition_run_state(
                    state, target, reason="human review decisions applied", details=result
                )
            run_state.save_run_state(state_path, state)
    print(json.dumps(result))
    return 0


def _next_project_profile_version(project_root: Path, profile_id: str) -> str:
    revisions: list[tuple[int, int]] = []
    root = journal_workspace.workspace_dir(project_root) / "profiles" / profile_id
    if root.is_dir():
        for descriptor in root.glob("*/journal-profile.json"):
            try:
                year, revision = descriptor.parent.name.split(".", 1)
                revisions.append((int(year), int(revision)))
            except (TypeError, ValueError):
                continue
    year = max([dt.date.today().year, *(item[0] for item in revisions)])
    revision = max((item[1] for item in revisions if item[0] == year), default=0) + 1
    return f"{year}.{revision}"


def _journals_command(args: argparse.Namespace) -> int:
    project_root = args.project_root.expanduser().resolve()
    command = args.journals_command
    try:
        if command == "init":
            result = journal_workspace.init_workspace(
                project_root,
                base_profile=args.base_profile or search_protocol.journal_profile.DEFAULT_PROFILE,
            )
        elif command == "status":
            result = journal_workspace.workspace_status(project_root)
        elif command == "add":
            result = journal_workspace.add_journal(
                project_root,
                journal=args.journal or "",
                issn=args.issn or "",
                priority=args.priority,
                topic_tags=args.topic_tags,
                resolver=_crossref_journal_identity,
            )
        elif command == "set":
            result = journal_workspace.set_decision(
                project_root,
                journal=args.journal or "",
                issn=args.issn or "",
                decision=args.decision,
                priority=args.priority,
                reason=args.reason,
            )
        elif command == "import":
            result = journal_workspace.import_decisions(
                project_root, args.input, resolver=_crossref_journal_identity
            )
        elif command == "review":
            output_dir = (
                args.output_dir.expanduser().resolve()
                if args.output_dir else journal_workspace.workspace_dir(project_root)
            )
            output_dir.mkdir(parents=True, exist_ok=True)
            csv_path = output_dir / "review-session.csv"
            export_result = journal_workspace.export_review(project_root, csv_path)
            html_path = journal_review_html.generate_journal_review_html(
                csv_path, output_dir / journal_review_html.DEFAULT_OUTPUT_NAME
            )
            result = {
                **export_result,
                "review_page": html_path.name,
                "progress_file": csv_path.name,
            }
        elif command == "preview":
            preview = journal_workspace.preview_profile(
                project_root, filter_mode=args.filter_mode
            )
            result = {key: value for key, value in preview.items() if key != "rows"}
        elif command == "apply":
            if not args.confirm:
                raise journal_workspace.JournalWorkspaceError(
                    "apply requires --confirm after reviewing the preview"
                )
            profile_version = args.profile_version or _next_project_profile_version(
                project_root, args.profile_id
            )
            result = journal_workspace.apply_profile(
                project_root,
                profile_id=args.profile_id,
                profile_version=profile_version,
                filter_mode=args.filter_mode,
                as_of=args.as_of,
                review_due=args.review_due,
            )
        elif command == "export":
            result = journal_workspace.export_review(project_root, args.output)
        else:  # pragma: no cover - argparse enforces the command set.
            raise journal_workspace.JournalWorkspaceError("unknown journals command")
    except (OSError, ValueError, search_protocol.journal_profile.JournalProfileError) as exc:
        raise SystemExit(str(exc)) from exc
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "plan":
        return create_protocol_plan(args)
    if args.command == "revise":
        return revise_protocol_plan(args)
    if args.command == "confirm":
        return confirm_protocol_plan(args)
    if args.command == "handoff":
        return handoff_protocol_plan(args)
    if args.command == "review":
        return _review_command(args)
    if args.command == "journals":
        return _journals_command(args)
    if args.command == "validate":
        report = validate_output_dir(args.output_dir)
        rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        if args.report:
            args.report.write_text(rendered, encoding="utf-8")
        else:
            print(rendered, end="")
        if not report["valid"]:
            return 1
        if args.completion and report["completion"] != "complete":
            return 2
        return 0

    original_command = args.command
    protocol_path = _protocol_path(args.output_dir)
    legacy_invocation = not protocol_path.exists()
    if original_command == "resume" and legacy_invocation:
        raise SystemExit("resume requires an existing search-protocol.json")
    if not legacy_invocation:
        overrides = _scientific_overrides(args)
        if overrides:
            raise SystemExit(
                "confirmed protocol runs do not accept scientific CLI overrides "
                f"({', '.join(overrides)}); create a new protocol"
            )
        protocol_document = search_protocol.load_protocol(protocol_path, require_runnable=True)
        if protocol_document.get("protocol_version") == search_protocol.LEGACY_PROTOCOL_VERSION:
            state = run_state.load_run_state(_run_state_path(args.output_dir))
            if original_command != "resume" or state.get("state") in {"draft", "confirmed"}:
                raise SystemExit(
                    "Search Protocol 1.0 may only resume a run that already started; "
                    "create and confirm a Search Protocol 1.1 draft for new retrieval"
                )
        _configure_protocol_run(args, protocol_document)
        verify_protocol_dependencies(
            protocol_document, args.output_dir, args.journal_profile, args.warning_profile
        )
    else:
        args.mode = args.mode or "quick"
        args.per_page = args.per_page or 100
        args.citation_rounds = args.citation_rounds or 1
        args.citation_pages = args.citation_pages or 1
        args.saturation_low_new = 2 if args.saturation_low_new is None else args.saturation_low_new
        args.saturation_rounds = args.saturation_rounds or 2
        args.ranking = args.ranking or "composite"
        args.journal_profile = args.journal_profile or default_journal_profile()
        args.warning_profile = args.warning_profile or default_warning_profile()
        args.journal_filter_mode = "hard"
        args.journal_scope = {}
        args.source_strategy = "quick" if args.mode == "quick" else "systematic"
        input_paths = [path for group in args.input for path in group]
        queries = [normalize_space(query) for query in (args.query or []) if normalize_space(query)]
        if not queries and not input_paths and not args.offline_fixture:
            raise SystemExit("run requires --query, --input, --offline-fixture, or a planned protocol")
        if args.mode == "systematic" and not args.confirm_scope:
            raise SystemExit("systematic mode requires --confirm-scope after confirming the research boundary")
        protocol_document = _legacy_protocol(args, queries, input_paths)
        search_protocol.save_protocol(
            protocol_path, protocol_document, require_runnable=protocol_document["status"] == "confirmed"
        )
        _write_protocol_summary(args.output_dir, protocol_document)
        if protocol_document["status"] != "confirmed":
            state = run_state.create_run_state(
                protocol_document["protocol_id"],
                search_protocol.canonical_protocol_hash(protocol_document),
                initial_state="draft",
            )
            run_state.save_run_state(_run_state_path(args.output_dir), state)
            print(json.dumps({
                "protocol_id": protocol_document["protocol_id"],
                "status": "draft",
                "deprecated_cli": True,
                "message": "Review the scope draft, then confirm it before retrieval.",
            }))
            return 0
    _start_run_state(args.output_dir, protocol_document)
    try:
        return _execute_run(args, protocol_document, legacy_invocation=legacy_invocation)
    except BaseException as exc:
        _mark_run_interrupted(args.output_dir, exc)
        raise


if __name__ == "__main__":
    raise SystemExit(main())
