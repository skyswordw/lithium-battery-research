"""Versioned public paper-ledger contract helpers.

The CSV ledger deliberately uses strings for every cell.  These helpers keep
field order and enums deterministic without adding a JSON Schema dependency to
Finder.  The JSON Schema in ``shared/paper-ledger.schema.json`` remains the
machine-readable public contract.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Iterable, Mapping


SCHEMA_VERSION = "2.0"
CSV_LIST_SEPARATOR = "; "

DECISIONS = ("include", "exclude", "human-review")
TOPIC_RELEVANCE_LEVELS = ("high", "medium", "low", "unclear")
EVIDENCE_LEVELS = ("title", "abstract", "metadata")
QUALITY_STATUSES = ("clear", "flagged", "unchecked", "unclear")
PUBLICATION_STATUSES = (
    "normal",
    "retracted",
    "correction",
    "expression-of-concern",
    "replaced",
    "unclear",
)
SOURCE_TIERS = ("T1", "T2", "T3", "manual", "mixed", "unknown")
RANKING_MODES = (
    "relevance",
    "latest",
    "citations",
    "composite",
    "seed-similarity",
    "unranked",
)

LEDGER_FIELDS = (
    "schema_version",
    "record_id",
    "title",
    "abstract",
    "doi",
    "authors",
    "first_author",
    "issn",
    "journal",
    "year",
    "journal_tier",
    "cas_zone_candidate",
    "warning_status",
    "warning_list_match_edition",
    "document_type",
    "author_keywords",
    "concepts",
    "topic_tags",
    "matched_topic_groups",
    "matched_keywords",
    "topic_relevance",
    "evidence_level",
    "relevance_score",
    "publication_status",
    "quality_status",
    "quality_alert",
    "replacement_doi",
    "decision",
    "decision_reason",
    "reason_code",
    "source_tier",
    "source",
    "source_record_ids",
    "source_count",
    "retrieved_at",
    "ranking_mode",
    "citation_count",
    "seed_similarity",
    "rank_score",
    "oa_status",
    "pdf_url",
    "fulltext_status",
    "fulltext_path",
    "human_check",
    "source_errors",
)

LIST_FIELDS = frozenset(
    {
        "authors",
        "issn",
        "warning_list_match_edition",
        "author_keywords",
        "concepts",
        "topic_tags",
        "matched_topic_groups",
        "matched_keywords",
        "quality_alert",
        "source",
        "source_record_ids",
        "human_check",
        "source_errors",
    }
)

ENUM_FIELDS = {
    "decision": DECISIONS,
    "topic_relevance": TOPIC_RELEVANCE_LEVELS,
    "evidence_level": EVIDENCE_LEVELS,
    "publication_status": PUBLICATION_STATUSES,
    "quality_status": QUALITY_STATUSES,
    "source_tier": SOURCE_TIERS,
    "ranking_mode": RANKING_MODES,
    "journal_tier": ("strict", "supplement", "outside-pool", "unknown"),
    "warning_status": ("clear", "listed", "unclear"),
}

DEFAULTS = {
    "schema_version": SCHEMA_VERSION,
    "journal_tier": "unknown",
    "warning_status": "unclear",
    "topic_relevance": "unclear",
    "evidence_level": "metadata",
    "relevance_score": "0.00",
    "publication_status": "unclear",
    "quality_status": "unchecked",
    "decision": "human-review",
    "source_tier": "unknown",
    "source_count": "1",
    "ranking_mode": "unranked",
}

_DECISION_ALIASES = {
    "include": "include",
    "included": "include",
    "exclude": "exclude",
    "excluded": "exclude",
    "human-review": "human-review",
    "human_review": "human-review",
    "maybe": "human-review",
}
_INTEGER = re.compile(r"^(?:0|[1-9]\d*)$")
_POSITIVE_INTEGER = re.compile(r"^[1-9]\d*$")
_YEAR = re.compile(r"^(?:19|20)\d{2}$")


@dataclass(frozen=True)
class ContractIssue:
    """One stable, machine-readable ledger contract violation."""

    field: str
    code: str
    message: str


def canonical_decision(value: Any) -> str:
    """Return the v2 decision value, accepting v1 spellings at the boundary."""

    key = str(value or "").strip().casefold().replace(" ", "-")
    try:
        return _DECISION_ALIASES[key]
    except KeyError as exc:
        raise ValueError(f"unsupported screening decision: {value!r}") from exc


def join_list(values: str | Iterable[Any]) -> str:
    """Serialize a list-valued CSV cell with stable order and no duplicates."""

    if isinstance(values, str):
        raw_values: Iterable[Any] = re.split(r"\s*;\s*", values)
    else:
        raw_values = values
    unique: dict[str, str] = {}
    for raw in raw_values:
        value = " ".join(str(raw or "").split())
        if value:
            unique.setdefault(value.casefold(), value)
    return CSV_LIST_SEPARATOR.join(unique[key] for key in sorted(unique))


def split_list(value: Any) -> tuple[str, ...]:
    """Parse a semicolon-separated CSV cell into normalized unique values."""

    normalized = join_list(str(value or ""))
    return tuple(normalized.split(CSV_LIST_SEPARATOR)) if normalized else ()


def empty_ledger_row(**overrides: Any) -> dict[str, str]:
    """Create a complete v2 row with explicit uncertainty defaults."""

    row = {field: "" for field in LEDGER_FIELDS}
    row.update(DEFAULTS)
    row.update({key: str(value) for key, value in overrides.items()})
    return row


def validate_ledger_row(
    row: Mapping[str, Any], *, allow_extra: bool = False
) -> tuple[ContractIssue, ...]:
    """Validate one CSV row against invariants needed by downstream Skills."""

    issues: list[ContractIssue] = []
    missing = [field for field in LEDGER_FIELDS if field not in row]
    for field in missing:
        issues.append(ContractIssue(field, "missing-field", f"missing field: {field}"))

    if not allow_extra:
        for field in sorted(set(row) - set(LEDGER_FIELDS)):
            issues.append(ContractIssue(field, "extra-field", f"unexpected field: {field}"))

    values = {field: str(row.get(field, "")).strip() for field in LEDGER_FIELDS}
    if values["schema_version"] != SCHEMA_VERSION:
        issues.append(
            ContractIssue(
                "schema_version",
                "unsupported-version",
                f"schema_version must be {SCHEMA_VERSION}",
            )
        )
    for field in ("record_id", "title", "source"):
        if not values[field]:
            issues.append(ContractIssue(field, "required-value", f"{field} is required"))

    for field, allowed in ENUM_FIELDS.items():
        if values[field] not in allowed:
            choices = ", ".join(allowed)
            issues.append(
                ContractIssue(field, "invalid-enum", f"{field} must be one of: {choices}")
            )

    year = values["year"]
    if year and not _YEAR.fullmatch(year):
        issues.append(ContractIssue("year", "invalid-year", "year must be empty or four digits"))
    try:
        relevance_score = float(values["relevance_score"])
    except ValueError:
        relevance_score = -1.0
    if not 0.0 <= relevance_score <= 1.0:
        issues.append(
            ContractIssue(
                "relevance_score",
                "out-of-range",
                "relevance_score must be between 0 and 1",
            )
        )
    if not _POSITIVE_INTEGER.fullmatch(values["source_count"]):
        issues.append(
            ContractIssue(
                "source_count",
                "invalid-count",
                "source_count must be a positive integer",
            )
        )
    citation_count = values["citation_count"]
    if citation_count and not _INTEGER.fullmatch(citation_count):
        issues.append(
            ContractIssue(
                "citation_count",
                "invalid-count",
                "citation_count must be empty or a non-negative integer",
            )
        )
    seed_similarity = values["seed_similarity"]
    if seed_similarity:
        try:
            similarity = float(seed_similarity)
        except ValueError:
            similarity = -1.0
        if not 0.0 <= similarity <= 1.0:
            issues.append(
                ContractIssue(
                    "seed_similarity",
                    "out-of-range",
                    "seed_similarity must be between 0 and 1",
                )
            )

    decision = values["decision"]
    if decision in {"exclude", "human-review"} and not values["decision_reason"]:
        issues.append(
            ContractIssue(
                "decision_reason",
                "required-value",
                "decision_reason is required for exclude and human-review",
            )
        )
    if values["publication_status"] == "retracted" and decision != "exclude":
        issues.append(
            ContractIssue(
                "decision",
                "retracted-not-excluded",
                "retracted records must be excluded",
            )
        )
    if values["topic_relevance"] in {"high", "medium"}:
        if not values["matched_topic_groups"] or not values["matched_keywords"]:
            issues.append(
                ContractIssue(
                    "topic_relevance",
                    "missing-topic-evidence",
                    "high or medium relevance requires matched groups and keywords",
                )
            )

    return tuple(issues)
