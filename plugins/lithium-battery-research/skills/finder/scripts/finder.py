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
import tempfile
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping


LEDGER_FIELDS = [
    "record_id", "title", "doi", "authors", "first_author", "journal",
    "journal_issn_eissn", "publication_date", "document_type", "pool_tier",
    "candidate_zone", "warning_list_status", "warning_list_match_edition",
    "topic_tags", "screening_decision", "reason_code", "screening_reason",
    "metadata_source", "source_record_ids", "retrieved_at", "oa_status",
    "pdf_url", "full_text_status", "full_text_path", "human_check",
    "source_errors",
]

OUTPUT_LEDGER_FIELDS = [
    "record_id", "title", "doi", "authors", "first_author", "issn", "journal",
    "year", "journal_tier", "cas_zone_candidate", "warning_status",
    "warning_list_match_edition", "document_type", "topic_tags", "decision",
    "decision_reason", "reason_code", "source", "source_record_ids", "retrieved_at",
    "oa_status", "pdf_url", "fulltext_status", "fulltext_path", "human_check",
    "source_errors",
]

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
    return {field: "" for field in LEDGER_FIELDS}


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
        record.update(screening_decision="excluded", reason_code="journal-outside-pool", screening_reason="Journal is not in the configured pool", human_check=record.get("human_check", ""))
        return record
    record.update({k: match[k] for k in ("pool_tier", "candidate_zone", "topic_tags", "warning_list_status", "warning_list_match_edition")})
    warning_status = match["warning_list_status"].lower()
    if warning_status and not (warning_status in {"clear", "no", "none", "not-listed"} or warning_status.startswith("clear-")):
        record.update(screening_decision="excluded", reason_code="warning-list", screening_reason="Journal matches the configured historical warning list")
    elif strict_only and match["pool_tier"] != "strict":
        record.update(screening_decision="excluded", reason_code="strict-pool-only", screening_reason="Journal is outside the configured strict pool")
    else:
        doc_type = normalize_space(record.get("document_type")).lower()
        if "DOI link mismatch" in record.get("human_check", ""):
            record.update(screening_decision="maybe", reason_code="doi-link-mismatch", screening_reason="doi-link-mismatch: DOI field and DOI URL disagree")
        elif doc_type in EXCLUDED_TYPES or REVIEW_RE.search(record.get("title", "")):
            record.update(screening_decision="excluded", reason_code="non-research-article", screening_reason=f"Excluded document type: {doc_type or 'title indicates review'}")
        elif not doc_type or doc_type not in RESEARCH_TYPES:
            record.update(screening_decision="maybe", reason_code="document-type-unclear", screening_reason="Document type requires human confirmation", human_check=append_note(record.get("human_check"), "Confirm document type"))
        else:
            record.update(screening_decision="included", reason_code="", screening_reason="")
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
            "abstract": fields.get("abstract", ""), "pdf_url": fields.get("url", ""),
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
        "metadata_source": append_note(normalize_space(row.get("source", "")), source), "source_record_ids": "", "retrieved_at": utc_now(),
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
    record.update({
        "title": normalize_space(work.get("title")), "doi": normalize_doi(work.get("doi")),
        "authors": "; ".join(a for a in authors if a), "first_author": authors[0] if authors else "",
        "journal": normalize_space(source.get("display_name") or work.get("journal")), "journal_issn_eissn": "/".join(parse_issns(source.get("issn") or work.get("issn") or [])),
        "publication_date": normalize_space(work.get("publication_date") or work.get("year")), "document_type": normalize_space(work.get("type") or work.get("document_type")).lower(),
        "metadata_source": "OpenAlex", "source_record_ids": normalize_space(work.get("id")), "retrieved_at": utc_now(),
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
    record["metadata_source"] = append_note(record["metadata_source"], "Crossref")
    for note in checks:
        record["human_check"] = append_note(record["human_check"], note)
    return record


def crossref_record(message: Mapping[str, Any]) -> dict[str, str]:
    record = default_record()
    authors = [normalize_space(f"{a.get('given', '')} {a.get('family', '')}") for a in message.get("author", [])]
    date_parts = ((message.get("published-print") or message.get("published-online") or message.get("issued") or {}).get("date-parts") or [[]])[0]
    date = "-".join(str(part) for part in date_parts if part)
    record.update({
        "title": normalize_space((message.get("title") or [""])[0]), "doi": normalize_doi(message.get("DOI")),
        "authors": "; ".join(authors), "first_author": authors[0] if authors else "",
        "journal": normalize_space((message.get("container-title") or [""])[0]),
        "journal_issn_eissn": "/".join(parse_issns(message.get("ISSN") or [])),
        "publication_date": date, "document_type": normalize_space(message.get("type")).lower(),
        "metadata_source": "Crossref", "source_record_ids": normalize_space(message.get("URL")),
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
        if record.get("screening_decision") == "included":
            record.update(screening_decision="maybe", reason_code="publication-year-unclear", screening_reason="Publication year requires human confirmation")
        return record
    year = int(match.group(0))
    if (
        record.get("screening_decision") != "excluded"
        and ((from_year is not None and year < from_year) or (to_year is not None and year > to_year))
    ):
        record.update(screening_decision="excluded", reason_code="date-outside-range", screening_reason=f"date-outside-range: publication year {year} is outside the configured range")
    return record


def merge_records(primary: dict[str, str], other: dict[str, str]) -> dict[str, str]:
    conflict_fields = {"title", "doi", "journal", "publication_date"}
    for field in LEDGER_FIELDS:
        left, right = primary.get(field, ""), other.get(field, "")
        if not left and right:
            primary[field] = right
        elif left and right and field in conflict_fields and normalize_key(left) != normalize_key(right):
            primary["human_check"] = append_note(primary.get("human_check"), f"Conflicting {field}")
    primary["metadata_source"] = append_note(primary.get("metadata_source"), other.get("metadata_source", ""))
    primary["source_record_ids"] = append_note(primary.get("source_record_ids"), other.get("source_record_ids", ""))
    primary["source_errors"] = append_note(primary.get("source_errors"), other.get("source_errors", ""))
    return primary


def deduplicate(records: Iterable[dict[str, str]]) -> list[dict[str, str]]:
    unique: list[dict[str, str]] = []
    doi_index: dict[str, int] = {}
    title_index: dict[str, int] = {}
    for raw in records:
        record = {field: normalize_space(raw.get(field, "")) for field in LEDGER_FIELDS}
        record["doi"] = normalize_doi(record["doi"])
        record["first_author"] = record["first_author"] or first_author(record["authors"])
        doi_key = record["doi"]
        title_key = f"{normalize_key(record['title'])}|{author_key(record['first_author'])}" if record["title"] and record["first_author"] else ""
        index = doi_index.get(doi_key) if doi_key else None
        if index is None and title_key:
            index = title_index.get(title_key)
        if index is None:
            record["record_id"] = stable_id(record)
            index = len(unique)
            unique.append(record)
        else:
            if unique[index]["doi"] and record["doi"] and unique[index]["doi"] != record["doi"]:
                unique[index]["human_check"] = append_note(unique[index]["human_check"], "Same title/author has conflicting DOI")
            merge_records(unique[index], record)
        if doi_key:
            doi_index[doi_key] = index
        if title_key:
            title_index[title_key] = index
    return unique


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
            })
            record["screening_decision"] = {"include": "included", "exclude": "excluded", "human-review": "maybe"}.get(record["screening_decision"], record["screening_decision"])
            records.append(record)
        return records


def write_csv(path: Path, fields: list[str], rows: Iterable[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def public_record(record: Mapping[str, str]) -> dict[str, str]:
    decision = {"included": "include", "excluded": "exclude", "maybe": "human-review"}.get(record.get("screening_decision", ""), record.get("screening_decision", ""))
    return {
        "record_id": record.get("record_id", ""), "title": record.get("title", ""), "doi": record.get("doi", ""),
        "authors": record.get("authors", ""), "first_author": record.get("first_author", ""),
        "issn": record.get("journal_issn_eissn", ""), "journal": record.get("journal", ""),
        "year": first_date_part(record.get("publication_date", ""))[:4], "journal_tier": record.get("pool_tier", ""),
        "cas_zone_candidate": record.get("candidate_zone", ""), "warning_status": record.get("warning_list_status", ""),
        "warning_list_match_edition": record.get("warning_list_match_edition", ""), "document_type": record.get("document_type", ""),
        "topic_tags": record.get("topic_tags", ""), "decision": decision,
        "decision_reason": append_note(record.get("reason_code", ""), record.get("screening_reason", "")),
        "reason_code": record.get("reason_code", ""), "source": record.get("metadata_source", ""),
        "source_record_ids": record.get("source_record_ids", ""), "retrieved_at": record.get("retrieved_at", ""),
        "oa_status": record.get("oa_status", ""), "pdf_url": record.get("pdf_url", ""),
        "fulltext_status": record.get("full_text_status", ""), "fulltext_path": record.get("full_text_path", ""),
        "human_check": record.get("human_check", ""), "source_errors": record.get("source_errors", ""),
    }


def write_ledger(path: Path, records: Iterable[Mapping[str, str]]) -> None:
    write_csv(path, OUTPUT_LEDGER_FIELDS, (public_record(record) for record in records))


def write_outputs(output_dir: Path, records: list[dict[str, str]], errors: list[dict[str, str]] | None = None) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "papers").mkdir(exist_ok=True)
    write_ledger(output_dir / "02-paper-ledger.csv", records)
    queue = []
    for row in records:
        if row["screening_decision"] != "excluded" and (row["oa_status"] != "open" or not row["pdf_url"]):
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
        if record["screening_decision"] == "excluded":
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
    output_dir: Path, query: str | None, inputs: list[Path], journal_profile: Path,
    warning_profile: Path, from_year: int | None, to_year: int | None,
    strict_only: bool, offline_fixture: Path | None, skip_download: bool,
    errors: list[dict[str, str]],
) -> None:
    intake = [
        "# Finder intake", "", f"- Query: {query or 'none'}",
        f"- Imports: {', '.join(str(p) for p in inputs) or 'none'}",
        f"- Publication years: {from_year or 'open'} to {to_year or 'open'}",
        f"- Pool mode: {'strict only' if strict_only else 'strict and supplement'}",
        f"- Journal profile: {journal_profile}", f"- Warning profile: {warning_profile}",
        f"- Offline fixture: {offline_fixture or 'none'}", f"- OA download: {'skipped' if skip_download else 'enabled'}",
    ]
    plan = [
        "# Search plan", "", f"Query: {query or 'none'}", "",
        "1. Import supplied records and/or search OpenAlex.",
        "2. Check online DOI metadata against Crossref when online search is used.",
        "3. Deduplicate by DOI, then normalized title and first author.",
        "4. Apply warning, journal-pool, document-type, and year rules.",
        "5. Download only metadata-identified lawful OA PDFs; queue all others.",
    ]
    feedback = [
        "# Tryout feedback", "", "- Were relevant papers missed?", "- Were irrelevant papers included?",
        "- Which journal or topic routes should change?", "- Which records need metadata or access correction?",
    ]
    if errors:
        feedback.extend(["", "## Source errors", ""])
        feedback.extend(f"- {error.get('source', 'source')}: {error.get('error', 'unknown error')}" for error in errors)
    (output_dir / "00-intake.md").write_text("\n".join(intake) + "\n", encoding="utf-8")
    (output_dir / "01-search-plan.md").write_text("\n".join(plan) + "\n", encoding="utf-8")
    (output_dir / "05-tryout-feedback.md").write_text("\n".join(feedback) + "\n", encoding="utf-8")


def validate_ledger(path: Path, pool: list[dict[str, str]] | None = None) -> dict[str, Any]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        headers = reader.fieldnames or []
        raw = list(reader)
    missing = [field for field in OUTPUT_LEDGER_FIELDS if field not in headers]
    issues = []
    seen_doi, seen_identity = {}, {}
    for number, row in enumerate(raw, 2):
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
    expected = {"00-intake.md", "01-search-plan.md", "02-paper-ledger.csv", "03-download-queue.csv", "04-human-check.md", "05-tryout-feedback.md", "papers"}
    missing = sorted(name for name in expected if not (output_dir / name).exists())
    extra = sorted(path.name for path in output_dir.iterdir() if path.name not in expected) if output_dir.exists() else []
    ledger_path = output_dir / "02-paper-ledger.csv"
    ledger = validate_ledger(ledger_path) if ledger_path.exists() else {"valid": False, "row_count": 0, "missing_columns": [], "issues": []}
    return {"valid": not missing and not extra and ledger["valid"], "missing_outputs": missing, "extra_outputs": extra, "ledger": ledger}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="Run search/import, screening, deduplication, and OA acquisition")
    run.add_argument("--query")
    run.add_argument("--input", type=Path, nargs="+", action="append", default=[])
    run.add_argument("--format", choices=("auto", "tabular", "csv", "tsv", "ris", "bibtex", "wos", "scopus"), default="auto")
    run.add_argument("--output-dir", type=Path, required=True)
    run.add_argument("--journal-profile", type=Path, required=True)
    run.add_argument("--warning-profile", type=Path, required=True)
    run.add_argument("--from-year", type=int)
    run.add_argument("--to-year", type=int)
    run.add_argument("--strict-only", action="store_true")
    run.add_argument("--offline-fixture", type=Path)
    run.add_argument("--skip-download", action="store_true")
    run.add_argument("--limit", type=int, default=50)
    run.add_argument("--min-pdf-bytes", type=int, default=1024)
    validate = sub.add_parser("validate", help="Validate the complete Finder output contract")
    validate.add_argument("--output-dir", type=Path, required=True)
    validate.add_argument("--report", type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "run":
        input_paths = [path for group in args.input for path in group]
        if not args.query and not input_paths and not args.offline_fixture:
            raise SystemExit("run requires --query, --input, or --offline-fixture")
        if args.from_year and args.to_year and args.from_year > args.to_year:
            raise SystemExit("--from-year cannot be later than --to-year")
        pool = apply_warning_profile(load_journal_pool(args.journal_profile), args.warning_profile)
        records = []
        errors = []
        for path in input_paths:
            try:
                records.extend(import_path(path, args.format))
            except Exception as exc:
                errors.append({"source": str(path), "operation": "import", "error": str(exc)})
        if args.offline_fixture:
            try:
                found, fixture_errors = fixture_records(args.offline_fixture, pool, args.strict_only)
                records.extend(found)
                errors.extend(fixture_errors)
            except Exception as exc:
                errors.append({"source": str(args.offline_fixture), "operation": "offline-fixture", "error": str(exc)})
        elif args.query:
            found, search_errors = search_records(args.query, args.limit, pool, args.strict_only)
            records.extend(found)
            errors.extend(search_errors)
        records = deduplicate(records)
        for record in records:
            apply_pool_policy(record, pool, args.strict_only)
            apply_year_range(record, args.from_year, args.to_year)
        write_outputs(args.output_dir, records, errors)
        write_run_context(args.output_dir, args.query, input_paths, args.journal_profile, args.warning_profile, args.from_year, args.to_year, args.strict_only, args.offline_fixture, args.skip_download, errors)
        queue = []
        if not args.skip_download:
            records, queue = download_records(args.output_dir / "02-paper-ledger.csv", args.output_dir, args.min_pdf_bytes, prior_errors=errors, allow_local_urls=bool(args.offline_fixture))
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
