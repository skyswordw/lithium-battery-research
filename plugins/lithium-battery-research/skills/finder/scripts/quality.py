#!/usr/bin/env python3
"""Metadata-level document quality gates and ranking for Finder.

These helpers never treat citation count as evidence.  Citation count is used
only as one optional ranking signal.
"""

from __future__ import annotations

import math
import re
from typing import Any, Iterable, Mapping, Sequence

from dedup import normalize_doi, token_jaccard


REVIEW_PATTERN = re.compile(
    r"(?:^\s*review\b|\b(?:systematic review|scoping review|literature review|review article|review of|"
    r"meta[- ]analysis|bibliometric (?:analysis|review)|perspective|commentary|editorial)\b)",
    re.I,
)
NOTICE_PATTERNS = {
    "retracted": re.compile(r"^\s*(retracted(?: article)?|retraction)(?:\s*:|\s+of|\s+note)?\b", re.I),
    "expression-of-concern": re.compile(r"^\s*expression of concern\b", re.I),
    "correction": re.compile(r"^\s*(correction|corrigendum|erratum)(?:\s*:|\s+to)?\b", re.I),
}
EXPLICIT_RESEARCH_TYPES = {
    "original article", "original research", "original research article",
    "research article", "full paper", "rapid communication",
}
GENERIC_ARTICLE_TYPES = {"article", "journal article"}
REVIEW_TYPES = {
    "review", "review article", "systematic review", "meta-analysis", "perspective",
}
NON_RESEARCH_TYPES = {
    "conference paper", "proceedings article", "editorial", "commentary",
    "book chapter", "letter", "preprint",
}
RESEARCH_ABSTRACT_PATTERNS = (
    re.compile(r"\b(?:we|this (?:study|work|paper))\s+(?:investigat|develop|propos|present|demonstrat|evaluat|validat|measur|test|design|model)", re.I),
    re.compile(r"\b(?:experiment(?:al(?:ly)?|s)?|methodology|materials and methods|test bench|prototype|dataset)\b", re.I),
    re.compile(r"\b(?:results (?:show|indicate|demonstrate)|was measured|were measured|is validated|was validated)\b", re.I),
)
REVIEW_ABSTRACT_PATTERN = re.compile(
    r"\b(?:this (?:paper|article|review) reviews|we review|systematically review|"
    r"summari[sz]es (?:recent|the) (?:literature|advances)|literature was searched)\b",
    re.I,
)
RELEVANCE_VALUES = {"high": 1.0, "medium": 0.6, "low": 0.2, "unclear": 0.4}


def _text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _fold(value: Any) -> str:
    return _text(value).casefold()


def _canonical_type(value: Any) -> str:
    return re.sub(r"[-_]+", " ", _fold(value))


def _field_values(record: Mapping[str, Any], fields: Sequence[str]) -> list[str]:
    values: list[str] = []
    for field in fields:
        raw = record.get(field)
        if isinstance(raw, Mapping):
            values.extend(_text(value) for value in raw.values() if _text(value))
        elif isinstance(raw, (list, tuple, set)):
            values.extend(_text(value) for value in raw if _text(value))
        elif _text(raw):
            values.append(_text(raw))
    return values


def classify_document_type(record: Mapping[str, Any]) -> dict[str, Any]:
    """Classify article type without equating generic metadata with research."""
    title = _text(record.get("title"))
    abstract = _text(record.get("abstract"))
    explicit_values = _field_values(
        record,
        ("publisher_type", "subtype", "document_subtype", "document_type", "type", "crossref_type", "openalex_type"),
    )
    explicit = {_canonical_type(value) for value in explicit_values}
    evidence: list[str] = []

    notice = classify_publication_status(record)
    if notice["status"] in {"retracted", "correction", "expression-of-concern"}:
        return {
            "document_type": notice["status"], "confidence": "high",
            "evidence": [f"publication-status:{notice['status']}"],
        }
    if explicit & REVIEW_TYPES or REVIEW_PATTERN.search(title):
        evidence.extend(f"explicit-type:{value}" for value in sorted(explicit & REVIEW_TYPES))
        if REVIEW_PATTERN.search(title):
            evidence.append("title-pattern:review-or-opinion")
        return {"document_type": "review", "confidence": "high", "evidence": evidence}
    if explicit & NON_RESEARCH_TYPES:
        value = sorted(explicit & NON_RESEARCH_TYPES)[0]
        return {"document_type": value, "confidence": "high", "evidence": [f"explicit-type:{value}"]}
    if explicit & EXPLICIT_RESEARCH_TYPES:
        value = sorted(explicit & EXPLICIT_RESEARCH_TYPES)[0]
        return {
            "document_type": "research-article", "confidence": "high",
            "evidence": [f"explicit-type:{value}"],
        }
    if REVIEW_ABSTRACT_PATTERN.search(abstract):
        return {
            "document_type": "review", "confidence": "medium",
            "evidence": ["abstract-pattern:review"],
        }

    research_signals = [pattern.pattern for pattern in RESEARCH_ABSTRACT_PATTERNS if pattern.search(abstract)]
    if research_signals and (explicit & GENERIC_ARTICLE_TYPES or len(research_signals) >= 2):
        evidence.extend(f"explicit-type:{value}" for value in sorted(explicit & GENERIC_ARTICLE_TYPES))
        evidence.extend(f"abstract-signal:{index + 1}" for index, _ in enumerate(research_signals))
        return {
            "document_type": "research-article", "confidence": "medium",
            "evidence": evidence,
        }
    if explicit & GENERIC_ARTICLE_TYPES:
        return {
            "document_type": "unclear", "confidence": "low",
            "evidence": [f"generic-type:{value}" for value in sorted(explicit & GENERIC_ARTICLE_TYPES)],
        }
    return {"document_type": "unclear", "confidence": "low", "evidence": ["insufficient-metadata"]}


def _relation_text(record: Mapping[str, Any]) -> str:
    values: list[str] = []
    for field in ("relation", "relations"):
        relation = record.get(field)
        if isinstance(relation, Mapping):
            values.extend(_text(key) for key in relation)
            for value in relation.values():
                candidates = value if isinstance(value, (list, tuple, set)) else [value]
                for candidate in candidates:
                    if isinstance(candidate, Mapping):
                        values.extend(_text(item) for item in candidate.values() if _text(item))
                    elif _text(candidate):
                        values.append(_text(candidate))
    values.extend(
        _field_values(
            record,
            ("update_to", "updated_by", "crossmark", "status", "publication_status"),
        )
    )
    return re.sub(r"[-_]+", " ", " ".join(values))


def _replacement_doi(record: Mapping[str, Any]) -> str:
    for field in ("replaced_by", "replacement_doi", "updated_doi", "new_doi"):
        doi = normalize_doi(record.get(field))
        if doi:
            return doi
    relations = record.get("relation") or record.get("relations")
    if isinstance(relations, Mapping):
        for key, value in relations.items():
            if "replac" not in _fold(key) and "update" not in _fold(key):
                continue
            candidates = value if isinstance(value, (list, tuple)) else [value]
            for candidate in candidates:
                if isinstance(candidate, Mapping):
                    candidate = candidate.get("id") or candidate.get("doi")
                doi = normalize_doi(candidate)
                if doi:
                    return doi
    return ""


def classify_publication_status(record: Mapping[str, Any]) -> dict[str, Any]:
    """Detect retractions, corrections, concerns, and DOI replacement metadata."""
    title = _text(record.get("title"))
    relation = _relation_text(record)
    replacement = _replacement_doi(record)
    explicit_retracted = record.get("is_retracted") is True or _fold(record.get("retracted")) in {"true", "yes", "1"}

    relation_retracted = bool(re.search(r"\b(?:is[- ]?)?retracted(?:[- ]by)?\b|\bretraction\b", relation, re.I))
    if explicit_retracted or NOTICE_PATTERNS["retracted"].search(title) or relation_retracted:
        return {
            "status": "retracted", "action": "exclude", "replacement_doi": replacement,
            "alerts": ["Retracted work; exclude by default"],
        }
    if NOTICE_PATTERNS["expression-of-concern"].search(title) or re.search(r"\bexpression of concern\b", relation, re.I):
        return {
            "status": "expression-of-concern", "action": "retain-with-alert",
            "replacement_doi": replacement, "alerts": ["Expression of concern detected"],
        }
    if NOTICE_PATTERNS["correction"].search(title) or re.search(r"\b(?:correction|corrected|corrigendum|erratum)\b", relation, re.I):
        return {
            "status": "correction", "action": "retain-with-alert", "replacement_doi": replacement,
            "alerts": ["Correction or erratum detected; retain with an explicit alert"],
        }
    if replacement or re.search(r"\b(replaced by|is replaced by|updated doi)\b", relation, re.I):
        return {
            "status": "replaced", "action": "retain-with-alert", "replacement_doi": replacement,
            "alerts": ["A replacement or updated DOI was detected"],
        }
    return {"status": "normal", "action": "retain", "replacement_doi": "", "alerts": []}


def assess_record_quality(record: Mapping[str, Any]) -> dict[str, Any]:
    """Combine document-type and publication-status gates into one decision."""
    document = classify_document_type(record)
    publication = classify_publication_status(record)
    if publication["action"] == "exclude":
        action, reason = "exclude", "retracted"
    elif publication["action"] == "retain-with-alert":
        action, reason = "retain-with-alert", publication["status"]
    elif document["document_type"] == "research-article":
        action, reason = "include", "research-article"
    elif document["document_type"] == "unclear":
        action, reason = "human-review", "document-type-unclear"
    else:
        action, reason = "exclude", "non-research-article"
    return {
        "action": action,
        "reason_code": reason,
        "document_type": document["document_type"],
        "document_type_confidence": document["confidence"],
        "document_type_evidence": document["evidence"],
        "publication_status": publication["status"],
        "replacement_doi": publication["replacement_doi"],
        "quality_alerts": publication["alerts"],
    }


def _year(record: Mapping[str, Any]) -> int:
    for field in ("year", "publication_year", "publication_date", "published"):
        match = re.search(r"\b(?:19|20)\d{2}\b", _text(record.get(field)))
        if match:
            return int(match.group(0))
    return 0


def _citations(record: Mapping[str, Any]) -> int:
    for field in ("cited_by_count", "citation_count", "is_referenced_by_count", "citations"):
        try:
            return max(0, int(float(record.get(field, 0) or 0)))
        except (TypeError, ValueError):
            continue
    return 0


def _relevance(record: Mapping[str, Any]) -> float:
    for field in ("topic_relevance_score", "relevance_score", "score"):
        try:
            value = float(record.get(field))
            if math.isfinite(value):
                return max(0.0, min(1.0, value))
        except (TypeError, ValueError):
            pass
    return RELEVANCE_VALUES.get(_fold(record.get("topic_relevance")), 0.0)


def _semantic_text(record: Mapping[str, Any]) -> str:
    values = _field_values(record, ("title", "abstract", "keywords", "concepts", "topic_tags"))
    return " ".join(values)


def seed_similarity(record: Mapping[str, Any], seeds: Iterable[Mapping[str, Any]]) -> float:
    """Return the maximum metadata similarity to any seed paper."""
    record_doi = normalize_doi(record.get("doi"))
    record_title = record.get("title")
    record_semantic = _semantic_text(record)
    best = 0.0
    for seed in seeds:
        seed_doi = normalize_doi(seed.get("doi"))
        if record_doi and seed_doi and record_doi == seed_doi:
            return 1.0
        title_score = token_jaccard(record_title, seed.get("title"))
        semantic_score = token_jaccard(record_semantic, _semantic_text(seed))
        score = 0.7 * title_score + 0.3 * semantic_score
        best = max(best, score)
    return round(best, 6)


def ranking_scores(
    records: Sequence[Mapping[str, Any]],
    *,
    seeds: Iterable[Mapping[str, Any]] = (),
) -> list[dict[str, float]]:
    """Calculate normalized ranking signals without changing screening state."""
    seed_list = list(seeds)
    years = [_year(record) for record in records]
    valid_years = [year for year in years if year]
    min_year, max_year = (min(valid_years), max(valid_years)) if valid_years else (0, 0)
    citations = [_citations(record) for record in records]
    max_log_citations = math.log1p(max(citations)) if citations else 0.0
    scores: list[dict[str, float]] = []
    for index, record in enumerate(records):
        recency = 0.0
        if years[index]:
            recency = 1.0 if max_year == min_year else (years[index] - min_year) / (max_year - min_year)
        citation = math.log1p(citations[index]) / max_log_citations if max_log_citations else 0.0
        relevance = _relevance(record)
        seed = seed_similarity(record, seed_list) if seed_list else 0.0
        scores.append({
            "relevance": relevance,
            "newest": recency,
            "cited": citation,
            "balanced": 0.55 * relevance + 0.25 * recency + 0.20 * citation,
            "seed-similarity": seed,
        })
    return scores


def sort_records(
    records: Iterable[Mapping[str, Any]],
    mode: str = "balanced",
    *,
    seeds: Iterable[Mapping[str, Any]] = (),
) -> list[Mapping[str, Any]]:
    """Sort records by a supported ranking mode without mutating them."""
    allowed = {"relevance", "newest", "cited", "balanced", "seed-similarity"}
    if mode not in allowed:
        raise ValueError(f"unsupported ranking mode: {mode}")
    rows = list(records)
    scores = ranking_scores(rows, seeds=seeds)
    indexed = list(enumerate(rows))
    indexed.sort(
        key=lambda item: (
            scores[item[0]][mode],
            scores[item[0]]["relevance"],
            _year(item[1]),
            _citations(item[1]),
            -item[0],
        ),
        reverse=True,
    )
    return [record for _, record in indexed]
