"""Deterministic title/abstract/keyword/concept relevance assessment.

This module is intentionally lexical and auditable.  It never uses journal,
year, citation count, ranking labels, or access state as topical evidence.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re
import unicodedata
from typing import Any, Iterable, Mapping


_SEPARATOR_RE = re.compile(r"[^\w\u3400-\u9fff]+", re.UNICODE)
_CJK_RE = re.compile(r"[\u3400-\u9fff]")
_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "by",
        "for",
        "from",
        "in",
        "into",
        "is",
        "of",
        "on",
        "or",
        "the",
        "to",
        "using",
        "with",
    }
)


def _normalize(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return " ".join(_SEPARATOR_RE.sub(" ", text).split())


def _stable_unique(values: Iterable[Any]) -> tuple[str, ...]:
    normalized = {_normalize(value) for value in values}
    normalized.discard("")
    return tuple(sorted(normalized))


def _coerce_terms(value: str | Iterable[Any] | None) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        pieces = re.split(r"\s*[;|]\s*", value)
    else:
        pieces = value
    return _stable_unique(pieces)


def _query_terms(query: str) -> tuple[str, ...]:
    normalized = _normalize(query)
    if not normalized:
        return ()
    tokens = [
        token
        for token in normalized.split()
        if token not in _STOPWORDS and (len(token) >= 3 or _CJK_RE.search(token))
    ]
    return _stable_unique([normalized, *tokens])


def _contains(haystack: str, needle: str) -> bool:
    if not haystack or not needle:
        return False
    if _CJK_RE.search(needle):
        return needle in haystack
    return f" {needle} " in f" {haystack} "


@dataclass(frozen=True)
class RelevanceThresholds:
    """Auditable score weights and category thresholds."""

    high: float = 7.0
    medium: float = 4.0
    low: float = 1.0
    title_weight: float = 3.0
    abstract_weight: float = 2.0
    author_keywords_weight: float = 2.0
    concepts_weight: float = 1.0
    query_phrase_bonus: float = 1.0
    additional_group_bonus: float = 1.0
    additional_field_bonus: float = 0.5

    def __post_init__(self) -> None:
        if not self.high > self.medium > self.low > 0:
            raise ValueError("thresholds must satisfy high > medium > low > 0")
        weights = (
            self.title_weight,
            self.abstract_weight,
            self.author_keywords_weight,
            self.concepts_weight,
            self.query_phrase_bonus,
            self.additional_group_bonus,
            self.additional_field_bonus,
        )
        if any(weight < 0 for weight in weights):
            raise ValueError("relevance weights and bonuses must be non-negative")

    def as_dict(self) -> dict[str, float]:
        return {
            "high": self.high,
            "medium": self.medium,
            "low": self.low,
            "title_weight": self.title_weight,
            "abstract_weight": self.abstract_weight,
            "author_keywords_weight": self.author_keywords_weight,
            "concepts_weight": self.concepts_weight,
            "query_phrase_bonus": self.query_phrase_bonus,
            "additional_group_bonus": self.additional_group_bonus,
            "additional_field_bonus": self.additional_field_bonus,
        }


DEFAULT_THRESHOLDS = RelevanceThresholds()


@dataclass(frozen=True)
class RelevanceAssessment:
    """Complete explainable result for one paper record."""

    topic_relevance: str
    evidence_level: str
    score: float
    matched_topic_groups: tuple[str, ...] = ()
    matched_keywords: tuple[str, ...] = ()
    matched_by_field: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    reasons: tuple[str, ...] = ()
    thresholds: RelevanceThresholds = DEFAULT_THRESHOLDS

    @property
    def normalized_score(self) -> float:
        """Return a stable 0..1 ranking signal without hiding the raw score."""

        return min(1.0, max(0.0, self.score / self.thresholds.high))

    def to_ledger_fields(self) -> dict[str, str]:
        return {
            "matched_topic_groups": "; ".join(self.matched_topic_groups),
            "matched_keywords": "; ".join(self.matched_keywords),
            "topic_relevance": self.topic_relevance,
            "evidence_level": self.evidence_level,
            "relevance_score": f"{self.normalized_score:.6f}",
        }

    def as_dict(self) -> dict[str, Any]:
        return {
            **self.to_ledger_fields(),
            "score": self.score,
            "normalized_score": self.normalized_score,
            "matched_by_field": dict(self.matched_by_field),
            "reasons": list(self.reasons),
            "thresholds": self.thresholds.as_dict(),
        }


def _criteria(
    query: str,
    concept_groups: Mapping[str, str | Iterable[Any]] | None,
) -> dict[str, tuple[str, ...]]:
    groups: dict[str, tuple[str, ...]] = {}
    for raw_name, raw_terms in (concept_groups or {}).items():
        name = " ".join(str(raw_name or "").split())
        if not name:
            raise ValueError("concept-group names must not be empty")
        terms = _coerce_terms(raw_terms)
        if terms:
            groups[name] = terms
    query_terms = _query_terms(query)
    if query_terms:
        existing_name = next((name for name in groups if name.casefold() == "query"), None)
        if existing_name:
            groups[existing_name] = _stable_unique([*groups[existing_name], *query_terms])
        else:
            groups["query"] = query_terms
    return dict(sorted(groups.items(), key=lambda item: item[0].casefold()))


def assess_topic_relevance(
    *,
    query: str = "",
    concept_groups: Mapping[str, str | Iterable[Any]] | None = None,
    title: str = "",
    abstract: str = "",
    author_keywords: str | Iterable[Any] | None = None,
    concepts: str | Iterable[Any] | None = None,
    thresholds: RelevanceThresholds = DEFAULT_THRESHOLDS,
) -> RelevanceAssessment:
    """Score topical relevance from explicitly allowed evidence fields.

    Each concept group contributes at most once per evidence field, so repeated
    terms and repeated occurrences cannot inflate the score.  Author keywords
    and controlled concepts are topical metadata; journal and year are absent
    by design and therefore cannot affect the result.
    """

    groups = _criteria(query, concept_groups)
    evidence = {
        "title": _normalize(title),
        "abstract": _normalize(abstract),
        "author_keywords": " ".join(_coerce_terms(author_keywords)),
        "concepts": " ".join(_coerce_terms(concepts)),
    }
    field_weights = {
        "title": thresholds.title_weight,
        "abstract": thresholds.abstract_weight,
        "author_keywords": thresholds.author_keywords_weight,
        "concepts": thresholds.concepts_weight,
    }

    matched_groups: set[str] = set()
    matched_terms: set[str] = set()
    matched_by_field: dict[str, tuple[str, ...]] = {}
    field_group_counts: dict[str, int] = {}
    score = 0.0

    for field_name, text in evidence.items():
        field_terms: set[str] = set()
        groups_in_field = 0
        for group_name, terms in groups.items():
            hits = {term for term in terms if _contains(text, term)}
            if hits:
                groups_in_field += 1
                matched_groups.add(group_name)
                field_terms.update(hits)
                matched_terms.update(hits)
        if groups_in_field:
            field_group_counts[field_name] = groups_in_field
            matched_by_field[field_name] = tuple(sorted(field_terms))
            score += field_weights[field_name] * groups_in_field

    normalized_query = _normalize(query)
    if normalized_query:
        for field_name in ("title", "abstract"):
            if _contains(evidence[field_name], normalized_query):
                score += thresholds.query_phrase_bonus

    if len(matched_groups) > 1:
        score += thresholds.additional_group_bonus * (len(matched_groups) - 1)
    if len(field_group_counts) > 1:
        score += thresholds.additional_field_bonus * (len(field_group_counts) - 1)

    textual_match = "title" in matched_by_field or "abstract" in matched_by_field
    if "abstract" in matched_by_field:
        evidence_level = "abstract"
    elif "title" in matched_by_field:
        evidence_level = "title"
    else:
        evidence_level = "metadata"

    if not groups:
        relevance = "unclear"
    elif not matched_terms:
        relevance = "low" if evidence["title"] or evidence["abstract"] else "unclear"
    elif score >= thresholds.high:
        relevance = "high"
    elif score >= thresholds.medium:
        relevance = "medium"
    elif score >= thresholds.low:
        relevance = "low"
    else:
        relevance = "unclear"

    if not textual_match and relevance == "high":
        relevance = "medium"

    ordered_groups = tuple(sorted(matched_groups, key=str.casefold))
    ordered_terms = tuple(sorted(matched_terms))
    reasons: list[str] = []
    if not groups:
        reasons.append("no query or concept groups were supplied")
    elif not matched_terms:
        reasons.append(
            "no query or concept-group terms matched title, abstract, author keywords, or concepts"
        )
    else:
        reasons.append(
            f"matched {len(ordered_groups)} topic group(s): {', '.join(ordered_groups)}"
        )
        reasons.append(f"topic evidence fields: {', '.join(matched_by_field)}")
    reasons.append(
        "score "
        f"{score:.2f} (high>={thresholds.high:.2f}, "
        f"medium>={thresholds.medium:.2f}, low>={thresholds.low:.2f})"
    )

    return RelevanceAssessment(
        topic_relevance=relevance,
        evidence_level=evidence_level,
        score=score,
        matched_topic_groups=ordered_groups,
        matched_keywords=ordered_terms,
        matched_by_field=matched_by_field,
        reasons=tuple(reasons),
        thresholds=thresholds,
    )


def assess_record(
    record: Mapping[str, Any],
    *,
    query: str = "",
    concept_groups: Mapping[str, str | Iterable[Any]] | None = None,
    thresholds: RelevanceThresholds = DEFAULT_THRESHOLDS,
) -> RelevanceAssessment:
    """Assess a record while intentionally ignoring non-topical metadata."""

    return assess_topic_relevance(
        query=query,
        concept_groups=concept_groups,
        title=str(record.get("title", "")),
        abstract=str(record.get("abstract", "")),
        author_keywords=record.get("author_keywords") or record.get("keywords"),
        concepts=record.get("concepts"),
        thresholds=thresholds,
    )
