#!/usr/bin/env python3
"""Deterministic metadata deduplication for Finder records.

All public functions accept ordinary mappings.  The module deliberately avoids
depending on Finder's ledger schema so import adapters can use it before records
are projected into a versioned output contract.
"""

from __future__ import annotations

import copy
import re
import unicodedata
import urllib.parse
from difflib import SequenceMatcher
from typing import Any, Iterable, Mapping


DOI_RE = re.compile(r"10\.\d{4,9}/[-._;()/:A-Z0-9]+", re.I)
WORD_RE = re.compile(r"[\w]+", re.UNICODE)
PREPRINT_MARKERS = {
    "arxiv", "biorxiv", "chemrxiv", "medrxiv", "preprint", "research square",
    "ssrn", "techrxiv",
}
PUBLISHER_VERSION_MARKERS = {
    "published", "publisher", "version of record", "version-of-record", "vor",
}
IDENTITY_FIELDS = ("doi", "title", "journal")
IGNORED_COMPLETENESS_FIELDS = {
    "human_check", "human_review", "merge_conflicts", "requires_human_review",
    "screening_decision", "decision", "reason_code", "screening_reason",
}


def _text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _fold(value: Any) -> str:
    return unicodedata.normalize("NFKC", _text(value)).casefold()


def _present(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, (Mapping, list, tuple, set)):
        return bool(value)
    return bool(_text(value))


def normalize_doi(value: Any) -> str:
    """Return a bare, lower-case DOI or an empty string."""
    text = urllib.parse.unquote(_fold(value))
    text = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", text)
    match = DOI_RE.search(text)
    return match.group(0).rstrip(".,;)]}") if match else ""


def title_tokens(value: Any) -> set[str]:
    """Tokenize a title for order-independent similarity comparisons."""
    return {token for token in WORD_RE.findall(_fold(value)) if len(token) > 1}


def token_jaccard(left: Any, right: Any) -> float:
    a, b = title_tokens(left), title_tokens(right)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _first_author(record: Mapping[str, Any]) -> str:
    author = _text(record.get("first_author"))
    if author:
        return author
    authors = record.get("authors", "")
    if isinstance(authors, (list, tuple)):
        return _text(authors[0]) if authors else ""
    text = _text(authors)
    return re.split(r"\s*;\s*|\s+and\s+", text, maxsplit=1, flags=re.I)[0]


def author_surname(value: Any) -> str:
    """Extract a normalized surname from common ``Family, Given`` forms."""
    text = _fold(value)
    if not text:
        return ""
    if "," in text:
        family = text.split(",", 1)[0]
    else:
        parts = WORD_RE.findall(text)
        family = parts[-1] if parts else ""
    return "".join(WORD_RE.findall(family))


def author_surname_similarity(left: Any, right: Any) -> float:
    a, b = author_surname(left), author_surname(right)
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def is_preprint(record: Mapping[str, Any]) -> bool:
    fields = (
        record.get("version"), record.get("version_type"), record.get("document_type"),
        record.get("type"), record.get("journal"), record.get("venue"),
        record.get("metadata_source"), record.get("source"),
    )
    haystack = " ".join(_fold(value) for value in fields)
    return any(marker in haystack for marker in PREPRINT_MARKERS)


def version_rank(record: Mapping[str, Any]) -> int:
    """Rank versions, preferring a publisher version over a preprint."""
    if is_preprint(record):
        return 0
    version = " ".join(
        _fold(record.get(field)) for field in ("version", "version_type", "publication_status")
    )
    if any(marker in version for marker in PUBLISHER_VERSION_MARKERS):
        return 3
    if _text(record.get("journal")) or _text(record.get("publisher")):
        return 2
    return 1


def metadata_completeness(record: Mapping[str, Any]) -> int:
    """Count populated research metadata fields, excluding workflow state."""
    score = 0
    for key, value in record.items():
        if key in IGNORED_COMPLETENESS_FIELDS or key.startswith("_"):
            continue
        if isinstance(value, Mapping):
            score += bool(value)
        elif isinstance(value, (list, tuple, set)):
            score += bool(value)
        else:
            score += bool(_text(value))
    return score


def compare_records(
    left: Mapping[str, Any],
    right: Mapping[str, Any],
    *,
    title_threshold: float = 0.82,
    author_threshold: float = 0.80,
) -> dict[str, Any]:
    """Classify two records as duplicate, conflict, or unrelated.

    Different DOIs are merged only when one record is a preprint and the other
    is a publisher version.  Similar formal records with different DOIs are
    retained separately and flagged for human review.
    """
    left_doi, right_doi = normalize_doi(left.get("doi")), normalize_doi(right.get("doi"))
    title_score = token_jaccard(left.get("title"), right.get("title"))
    author_score = author_surname_similarity(_first_author(left), _first_author(right))
    same_title_author = title_score >= title_threshold and author_score >= author_threshold

    if left_doi and right_doi and left_doi == right_doi:
        return {
            "duplicate": True, "conflict_only": False, "method": "doi",
            "title_similarity": title_score, "author_similarity": author_score,
        }
    if same_title_author and left_doi and right_doi and left_doi != right_doi:
        version_pair = is_preprint(left) != is_preprint(right)
        return {
            "duplicate": version_pair,
            "conflict_only": not version_pair,
            "method": "preprint-publisher-version" if version_pair else "doi-conflict",
            "title_similarity": title_score,
            "author_similarity": author_score,
        }
    if same_title_author:
        return {
            "duplicate": True, "conflict_only": False, "method": "title-author",
            "title_similarity": title_score, "author_similarity": author_score,
        }
    return {
        "duplicate": False, "conflict_only": False, "method": "none",
        "title_similarity": title_score, "author_similarity": author_score,
    }


def is_duplicate(left: Mapping[str, Any], right: Mapping[str, Any], **kwargs: Any) -> bool:
    return bool(compare_records(left, right, **kwargs)["duplicate"])


def _conflict(field: str, preferred: Any, alternate: Any) -> dict[str, str]:
    return {"field": field, "preferred": _text(preferred), "alternate": _text(alternate)}


def _append_human_check(record: dict[str, Any], note: str) -> None:
    field = "human_check" if "human_check" in record else "human_review"
    existing = _text(record.get(field))
    if note not in existing:
        record[field] = "; ".join(value for value in (existing, note) if value)


def _merge_sources(preferred: dict[str, Any], alternate: Mapping[str, Any]) -> None:
    for field in ("metadata_source", "source"):
        values: list[str] = []
        for raw in (preferred.get(field), alternate.get(field)):
            if isinstance(raw, (list, tuple, set)):
                candidates = [_text(item) for item in raw]
            else:
                candidates = re.split(r"\s*[;|]\s*", _text(raw)) if _text(raw) else []
            for candidate in candidates:
                if candidate and candidate not in values:
                    values.append(candidate)
        if values:
            preferred[field] = "; ".join(values)


def merge_records(left: Mapping[str, Any], right: Mapping[str, Any]) -> dict[str, Any]:
    """Merge duplicate mappings while retaining identity conflicts.

    The returned mapping is independent of both inputs.  Publisher versions win
    over preprints; otherwise the more complete record is the base.
    """
    left_priority = (version_rank(left), metadata_completeness(left))
    right_priority = (version_rank(right), metadata_completeness(right))
    primary, alternate = (left, right) if left_priority >= right_priority else (right, left)
    merged: dict[str, Any] = copy.deepcopy(dict(primary))
    conflicts = copy.deepcopy(list(merged.get("merge_conflicts") or []))
    for item in alternate.get("merge_conflicts") or []:
        copied = copy.deepcopy(item)
        if copied not in conflicts:
            conflicts.append(copied)

    for field in IDENTITY_FIELDS:
        primary_value, alternate_value = merged.get(field), alternate.get(field)
        if not _text(primary_value) or not _text(alternate_value):
            continue
        if field == "doi":
            differs = normalize_doi(primary_value) != normalize_doi(alternate_value)
        else:
            differs = _fold(primary_value) != _fold(alternate_value)
        if differs:
            item = _conflict(field, primary_value, alternate_value)
            if item not in conflicts:
                conflicts.append(item)

    for field, value in alternate.items():
        if field in {"merge_conflicts", "requires_human_review"}:
            continue
        if not _present(merged.get(field)) and _present(value):
            merged[field] = copy.deepcopy(value)
        elif field in {"abstract", "keywords", "concepts"} and len(_text(value)) > len(_text(merged.get(field))):
            merged[field] = copy.deepcopy(value)

    _merge_sources(merged, alternate)
    if conflicts:
        merged["merge_conflicts"] = conflicts
        merged["requires_human_review"] = True
        fields = ", ".join(sorted({item["field"] for item in conflicts}))
        _append_human_check(merged, f"Merged records have conflicting {fields}")
    return merged


def _flag_conflict_pair(
    left: dict[str, Any], right: dict[str, Any], comparison: Mapping[str, Any]
) -> None:
    for current, alternate in ((left, right), (right, left)):
        current["requires_human_review"] = True
        conflicts = list(current.get("merge_conflicts") or [])
        for field in IDENTITY_FIELDS:
            current_value, alternate_value = current.get(field), alternate.get(field)
            if not _present(current_value) or not _present(alternate_value):
                continue
            if field == "doi":
                differs = normalize_doi(current_value) != normalize_doi(alternate_value)
            else:
                differs = _fold(current_value) != _fold(alternate_value)
            if not differs:
                continue
            item = _conflict(field, current_value, alternate_value)
            if item not in conflicts:
                item["match_method"] = _text(comparison.get("method"))
                conflicts.append(item)
        current["merge_conflicts"] = conflicts
        fields = ", ".join(sorted({item["field"] for item in conflicts}))
        _append_human_check(current, f"Similar records have conflicting {fields}")


def deduplicate_records(
    records: Iterable[Mapping[str, Any]],
    *,
    title_threshold: float = 0.82,
    author_threshold: float = 0.80,
) -> list[dict[str, Any]]:
    """Return deduplicated copies of records, preserving reviewable conflicts."""
    unique: list[dict[str, Any]] = []
    for source_record in records:
        record = copy.deepcopy(dict(source_record))
        duplicate_index: int | None = None
        for index, candidate in enumerate(unique):
            comparison = compare_records(
                candidate, record,
                title_threshold=title_threshold,
                author_threshold=author_threshold,
            )
            if comparison["duplicate"]:
                duplicate_index = index
                break
            if comparison["conflict_only"]:
                _flag_conflict_pair(candidate, record, comparison)
        if duplicate_index is None:
            unique.append(record)
        else:
            unique[duplicate_index] = merge_records(unique[duplicate_index], record)
    return unique
