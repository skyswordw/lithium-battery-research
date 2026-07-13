#!/usr/bin/env python3
"""Search, import, deduplicate, and acquire lawful OA research papers.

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
from typing import Any, Callable, Iterable, Mapping

try:
    from . import dedup as dedup_engine
    from . import finder_schema, quality, relevance
    from .preflight import preflight_sources
    from .source_runtime import CheckpointStore, RetryingHttp, SourceRunReport, run_paginated
except ImportError:  # Support direct execution and importlib-based tests.
    script_directory = str(Path(__file__).resolve().parent)
    if script_directory not in sys.path:
        sys.path.insert(0, script_directory)
    import dedup as dedup_engine
    import finder_schema
    import quality
    import relevance
    from preflight import preflight_sources
    from source_runtime import CheckpointStore, RetryingHttp, SourceRunReport, run_paginated

try:
    from . import citation_expansion, review_html
except ImportError:
    import citation_expansion
    import review_html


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
        if not journal:
            continue
        route = row.get("journal_tier") or row.get("pool_route") or row.get("tier") or ("strict" if row.get("group") else "supplement")
        basis = row.get("cas_basis") or row.get("candidate_zone") or row.get("candidate_ranking_label") or row.get("cas_zone_candidate") or ""
        zone_match = re.search(r"(?:zone[- ]?|大类)([12])", basis, re.I)
        zone = basis if basis else (f"2025-cas-major-zone-{zone_match.group(1)}-candidate" if zone_match else "")
        normalized.append({
            "journal": journal,
            "journal_key": normalize_key(journal),
            "issns": "|".join(parse_issns("/".join(v for v in (row.get("issn_eissn"), row.get("issn"), row.get("eissn")) if v))),
            "pool_tier": "strict" if route in {"strict", "zone-1", "major-zone-1"} or row.get("group") else "supplement",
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


def match_pool(record: Mapping[str, str], pool: list[dict[str, str]]) -> dict[str, str] | None:
    journal_key = normalize_key(record.get("journal"))
    record_issns = set(parse_issns(record.get("journal_issn_eissn")))
    for entry in pool:
        if journal_key and journal_key == entry["journal_key"]:
            return entry
        if record_issns and record_issns.intersection(entry["issns"].split("|")):
            return entry
    return None


def apply_pool_policy(record: dict[str, str], pool: list[dict[str, str]], strict_only: bool = False) -> dict[str, str]:
    match = match_pool(record, pool)
    if not match:
        record.update(screening_decision="exclude", reason_code="journal-outside-pool", screening_reason="Journal is not in the configured pool", human_check=record.get("human_check", ""))
        return record
    record.update({k: match[k] for k in ("pool_tier", "candidate_zone", "topic_tags", "warning_list_status", "warning_list_match_edition")})
    warning_status = match["warning_list_status"].lower()
    if warning_status and not (warning_status in {"clear", "no", "none", "not-listed"} or warning_status.startswith("clear-")):
        record.update(screening_decision="exclude", reason_code="warning-list", screening_reason="Journal matches the configured historical warning list")
    elif strict_only and match["pool_tier"] != "strict":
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
    http_get: HttpGet,
    checkpoint_root: Path,
    source_report: SourceRunReport,
    use_semantic_scholar: bool = False,
    from_year: int | None = None,
    to_year: int | None = None,
) -> tuple[list[dict[str, str]], list[dict[str, str]], list[dict[str, Any]]]:
    """Search public sources page by page while preserving partial results."""
    store = CheckpointStore(checkpoint_root)
    records: list[dict[str, str]] = []
    errors: list[dict[str, str]] = []
    rounds: list[dict[str, Any]] = []
    page_count = max(1, min(max_pages, (max(1, limit) + per_page - 1) // per_page))
    openalex_hits = crossref_hits = semantic_hits = 0
    openalex_failures: list[str] = []
    crossref_failures: list[str] = []
    semantic_failures: list[str] = []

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

        openalex_run = run_paginated(
            query=query,
            source="OpenAlex",
            tier="T1",
            pages=range(1, page_count + 1),
            fetch_page=fetch_openalex,
            checkpoint_store=store,
            parameters={"per_page": per_page, "limit": limit, "from_year": from_year, "to_year": to_year},
        )
        openalex_query_records: list[dict[str, str]] = []
        for payload in openalex_run.page_payloads.values():
            works = payload.get("results", []) if isinstance(payload, Mapping) else []
            openalex_hits += len(works)
            openalex_query_records.extend(openalex_record(work) for work in works)
        records.extend(openalex_query_records)
        if openalex_run.failure:
            openalex_failures.append(openalex_run.failure)
            errors.append({"source": "OpenAlex", "operation": "paginated-search", "query": query, "error": openalex_run.failure})

        need_crossref_fallback = not openalex_query_records or bool(openalex_run.failure)
        if need_crossref_fallback:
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
                records.extend(crossref_record(item) for item in items)
            if crossref_run.failure:
                crossref_failures.append(crossref_run.failure)
                errors.append({"source": "Crossref", "operation": "search-fallback", "query": query, "error": crossref_run.failure})
        else:
            for record in openalex_query_records:
                if not record["doi"]:
                    continue
                try:
                    url = "https://api.crossref.org/works/" + urllib.parse.quote(record["doi"], safe="")
                    payload = json_get(url, http_get)
                    merge_crossref(record, payload.get("message") or {})
                    crossref_hits += 1
                except Exception as exc:
                    message = f"{type(exc).__name__}: {exc}"
                    crossref_failures.append(message)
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
                records.extend(semantic_scholar_record(item) for item in items)
            if semantic_run.failure:
                semantic_failures.append(semantic_run.failure)
                errors.append({"source": "Semantic Scholar", "operation": "search", "query": query, "error": semantic_run.failure})

        after = len(deduplicate(records))
        rounds.append({
            "query": query,
            "pages_requested": page_count,
            "unique_before": before,
            "unique_after": after,
            "unique_added": max(0, after - before),
        })

    unique_records = deduplicate(records)
    if openalex_failures:
        source_report.record_failure("OpenAlex", "T1", "; ".join(sorted(set(openalex_failures))), hits=openalex_hits, unique_additions=min(openalex_hits, len(unique_records)))
    else:
        source_report.record_success("OpenAlex", "T1", hits=openalex_hits, unique_additions=min(openalex_hits, len(unique_records)))
    if crossref_failures:
        source_report.record_failure("Crossref", "T1", "; ".join(sorted(set(crossref_failures))), hits=crossref_hits, unique_additions=0, fallback_used=True)
    else:
        source_report.record_success("Crossref", "T1", hits=crossref_hits, unique_additions=0, fallback_used=not bool(openalex_hits))
    if use_semantic_scholar:
        if semantic_failures:
            source_report.record_failure("Semantic Scholar", "T2", "; ".join(sorted(set(semantic_failures))), hits=semantic_hits, unique_additions=min(semantic_hits, len(unique_records)))
        else:
            source_report.record_success("Semantic Scholar", "T2", hits=semantic_hits, unique_additions=min(semantic_hits, len(unique_records)))
    for record in unique_records:
        apply_pool_policy(record, pool, strict_only)
    return unique_records, errors, rounds


def fixture_records(path: Path, pool: list[dict[str, str]], strict_only: bool = False) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Read an OpenAlex-shaped JSON response without making network requests."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    errors = []
    if isinstance(payload, dict) and "openalex" in payload:
        works = (payload.get("openalex") or {}).get("records", [])
        crossref_error = (payload.get("crossref") or {}).get("error")
        if crossref_error:
            errors.append({"source": "Crossref", "operation": "metadata-check", "error": normalize_space(crossref_error.get("message") or crossref_error)})
    else:
        works = payload.get("results", []) if isinstance(payload, dict) else payload
    if not isinstance(works, list):
        raise ValueError("offline fixture must be an OpenAlex response or a list of works")
    records = [openalex_record(work) for work in works]
    for record in records:
        apply_pool_policy(record, pool, strict_only)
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
) -> list[dict[str, str]]:
    seed_rows = list(seeds)
    internal_mode = RANKING_MODE_MAP[mode]
    score_rows = quality.ranking_scores(records, seeds=seed_rows)
    for record, scores in zip(records, score_rows):
        record["ranking_mode"] = mode
        record["seed_similarity"] = f"{scores['seed-similarity']:.6f}" if seed_rows else ""
        record["rank_score"] = f"{scores[internal_mode]:.6f}"
    return [dict(record) for record in quality.sort_records(records, internal_mode, seeds=seed_rows)]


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
    (output_dir / "04-human-check.md").write_text("# Human checks\n\n" + ("\n".join(checks) if checks else "None.\n"), encoding="utf-8")


def pdf_identity_status(data: bytes, record: Mapping[str, str]) -> str:
    sample = data.lower()
    doi = record.get("doi", "").encode("utf-8").lower()
    title_words = [w.encode("utf-8") for w in re.findall(r"[A-Za-z0-9]{5,}", record.get("title", ""))[:5]]
    if doi and doi in sample:
        return "verified-doi"
    if title_words and sum(word.lower() in sample for word in title_words) >= min(3, len(title_words)):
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
            filename = f"{record['record_id']}.pdf"
            target = papers / filename
            with tempfile.NamedTemporaryFile(dir=papers, delete=False) as tmp:
                tmp.write(data)
                tmp_path = Path(tmp.name)
            shutil.move(str(tmp_path), target)
            identity = pdf_identity_status(data, record)
            record["full_text_path"] = str(target.relative_to(output_dir))
            record["full_text_status"] = "downloaded-validated" if identity != "needs-human-check" else "downloaded-needs-identity-check"
            if identity == "needs-human-check":
                record["human_check"] = append_note(record["human_check"], "Confirm downloaded PDF DOI/title")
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
    (output_dir / "04-human-check.md").write_text("# Human checks\n\n" + ("\n".join(checks) if checks else "None.\n"), encoding="utf-8")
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
        "2. Keep only experimental studies.",
        "3. Acquire and read the selected full texts.", "",
        "- Were relevant papers missed?", "- Were irrelevant papers included?",
        "- Which records need metadata or access correction?",
    ]
    if errors:
        feedback.extend(["", "## Source errors", ""])
        feedback.extend(f"- {error.get('source', 'source')}: {error.get('error', 'unknown error')}" for error in errors)
    (output_dir / "00-intake.md").write_text("\n".join(intake) + "\n", encoding="utf-8")
    (output_dir / "01-search-plan.md").write_text("\n".join(plan) + "\n", encoding="utf-8")
    (output_dir / "05-tryout-feedback.md").write_text("\n".join(feedback) + "\n", encoding="utf-8")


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
            failures = entry["failures"] or [availability]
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
) -> None:
    decision_counts = {decision: 0 for decision in finder_schema.DECISIONS}
    for record in records:
        decision_counts[record.get("screening_decision", "human-review")] += 1
    stop_reason = "configured quick-search limit reached" if mode == "quick" else "configured pages completed"
    if errors:
        stop_reason += "; partial source failures are recorded"
    if citation_summary and (citation_summary.get("saturation") or {}).get("hint_reached"):
        stop_reason += "; citation-expansion low-yield stopping hint reached"
    manifest = {
        "schema_version": finder_schema.SCHEMA_VERSION,
        "mode": mode,
        "queries": queries,
        "confirmed_scope": scope_confirmed,
        "scope_notes": scope_notes,
        "concept_groups": {name: list(values) for name, values in concept_groups.items()},
        "retrieved_at": utc_now(),
        "publication_years": {"from": from_year, "to": to_year},
        "journal_pool_mode": "strict-only" if strict_only else "strict-and-supplement",
        "journal_profile": {"name": journal_profile.name, "sha256": file_sha256(journal_profile)},
        "warning_profile": {"name": warning_profile.name, "sha256": file_sha256(warning_profile)},
        "code_version": "finder-v0.2",
        "pagination": {"per_page": per_page, "max_pages": max_pages},
        "rounds": rounds,
        "decision_counts": decision_counts,
        "stop_reason": stop_reason,
        "citation_expansion": dict(citation_summary or {}),
    }
    (output_dir / "06-search-manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    source_status = {
        "schema_version": finder_schema.SCHEMA_VERSION,
        "sources": source_report.records(),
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
    optional = {"checkpoints", "09-candidate-review.html"}
    missing = sorted(name for name in expected if not (output_dir / name).exists())
    extra = sorted(path.name for path in output_dir.iterdir() if path.name not in expected | optional) if output_dir.exists() else []
    ledger_path = output_dir / "02-paper-ledger.csv"
    ledger = validate_ledger(ledger_path) if ledger_path.exists() else {"valid": False, "row_count": 0, "missing_columns": [], "issues": []}
    return {"valid": not missing and not extra and ledger["valid"], "missing_outputs": missing, "extra_outputs": extra, "ledger": ledger}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="Run search/import, screening, deduplication, and OA acquisition")
    run.add_argument("--mode", choices=("quick", "systematic"), default="quick")
    run.add_argument("--query", action="append")
    run.add_argument("--confirm-scope", action="store_true", help="Confirm the research boundary before systematic search")
    run.add_argument("--scope-note", action="append", default=[], help="Record an included or excluded research-boundary decision")
    run.add_argument("--concept-group", action="append", default=[], metavar="NAME=TERM1|TERM2")
    run.add_argument("--input", type=Path, nargs="+", action="append", default=[])
    run.add_argument("--search-with-import", action="store_true", help="Also query public APIs when import files are supplied")
    run.add_argument("--format", choices=("auto", "tabular", "csv", "tsv", "ris", "bibtex", "wos", "scopus"), default="auto")
    run.add_argument("--output-dir", type=Path, required=True)
    run.add_argument("--journal-profile", type=Path, required=True)
    run.add_argument("--warning-profile", type=Path, required=True)
    run.add_argument("--from-year", type=int)
    run.add_argument("--to-year", type=int)
    run.add_argument("--strict-only", action="store_true")
    run.add_argument("--offline-fixture", type=Path)
    run.add_argument("--skip-download", action="store_true")
    run.add_argument("--limit", type=int)
    run.add_argument("--per-page", type=int, default=100)
    run.add_argument("--max-pages", type=int)
    run.add_argument("--mailto")
    run.add_argument("--semantic-scholar", action="store_true")
    run.add_argument("--seed-doi", action="append", default=[])
    run.add_argument("--seed-file", type=Path, action="append", default=[])
    run.add_argument("--expand-citations", action="store_true")
    run.add_argument("--citation-direction", action="append", choices=("reference", "cited-by", "both"), default=[])
    run.add_argument("--citation-rounds", type=int, default=1)
    run.add_argument("--citation-pages", type=int, default=1)
    run.add_argument("--saturation-low-new", type=int, default=2)
    run.add_argument("--saturation-rounds", type=int, default=2)
    run.add_argument("--ranking", choices=tuple(RANKING_MODE_MAP), default="composite")
    run.add_argument("--review-html", action=argparse.BooleanOptionalAction, default=None)
    run.add_argument("--min-pdf-bytes", type=int, default=1024)
    validate = sub.add_parser("validate", help="Validate the complete Finder output contract")
    validate.add_argument("--output-dir", type=Path, required=True)
    validate.add_argument("--report", type=Path)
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


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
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
        concept_groups = add_domain_concept_defaults(queries, parse_concept_groups(args.concept_group))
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
                found, fixture_errors = fixture_records(args.offline_fixture, pool, args.strict_only)
                records.extend(found)
                errors.extend(fixture_errors)
                source_report.record_success("OpenAlex", "T1", hits=len(found), unique_additions=len(found))
                if fixture_errors:
                    source_report.record_failure("Crossref", "T1", "; ".join(error.get("error", "unknown error") for error in fixture_errors))
            except Exception as exc:
                errors.append({"source": str(args.offline_fixture), "operation": "offline-fixture", "error": str(exc)})
                source_report.record_failure("OpenAlex", "T1", str(exc))
        elif queries and (not input_paths or args.search_with_import):
            runtime = RetryingHttp(mailto=args.mailto)
            source_report = preflight_sources(http=runtime)
            found, search_errors, rounds = search_records_paginated(
                queries,
                limit=limit,
                per_page=args.per_page,
                max_pages=max_pages,
                pool=pool,
                strict_only=args.strict_only,
                http_get=runtime.get,
                checkpoint_root=args.output_dir / "checkpoints",
                source_report=source_report,
                use_semantic_scholar=args.semantic_scholar,
                from_year=args.from_year,
                to_year=args.to_year,
            )
            records.extend(found)
            errors.extend(search_errors)
        records = deduplicate(records)
        seed_records = [dict(default_record(), doi=normalize_doi(doi)) for doi in args.seed_doi]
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
                merge_source_reports(source_report, preflight_sources(http=runtime))
            expansion = citation_expansion.expand_citations(
                citation_seeds,
                http_get=runtime,
                directions=args.citation_direction or ("both",),
                rounds=args.citation_rounds,
                per_page=args.per_page,
                max_pages=args.citation_pages,
                known_records=records,
                checkpoint_store=CheckpointStore(args.output_dir / "checkpoints" / "citations"),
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
            apply_pool_policy(record, pool, args.strict_only)
            apply_year_range(record, args.from_year, args.to_year)
            apply_quality_policy(record)
            if queries or concept_groups:
                apply_topic_policy(record, queries, concept_groups)
        records = rank_records(records, args.ranking, seed_records)
        write_outputs(args.output_dir, records, errors)
        write_run_context(args.output_dir, queries, input_paths, args.journal_profile, args.warning_profile, args.from_year, args.to_year, args.strict_only, args.offline_fixture, args.skip_download, errors, args.mode, args.scope_note)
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
        print(json.dumps({"records": len(records), "queued": len(queue), "source_errors": len(errors), "output_dir": str(args.output_dir)}))
        return 0 if records or not errors else 1
    report = validate_output_dir(args.output_dir)
    rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.report:
        args.report.write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
