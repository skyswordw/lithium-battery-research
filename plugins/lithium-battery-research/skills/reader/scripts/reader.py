#!/usr/bin/env python3
"""Prepare, render, and validate evidence-grounded paper-reading workspaces."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Iterable


SHARED_DIR = Path(__file__).resolve().parents[3] / "shared"
if str(SHARED_DIR) not in sys.path:
    sys.path.insert(0, str(SHARED_DIR))

from workflow_consent import ConsentError, validate_consent


DIMENSIONS = (
    "problem",
    "representation",
    "input_output",
    "objective",
    "computation",
    "data",
    "evidence",
    "delta",
    "limitation",
)
DIMENSION_LABELS = {
    "problem": "Problem",
    "representation": "Representation",
    "input_output": "Input / Output",
    "objective": "Objective",
    "computation": "Computation",
    "data": "Data",
    "evidence": "Evidence",
    "delta": "Delta",
    "limitation": "Limitation",
}
READING_TASKS = {"structured", "bilingual", "combined", "comparison"}
SOURCE_FORMATS = {"pdf-text", "scanned-pdf", "html", "doi-arxiv", "pasted-text"}
DOMAIN_FIELDS = (
    "battery_context",
    "system_context",
    "test_conditions",
    "intervention",
    "model_validation",
    "outcomes",
    "evidence_maturity",
)
DOMAIN_LABELS = {
    "battery_context": "电芯背景",
    "system_context": "系统背景",
    "test_conditions": "测试条件",
    "intervention": "干预或加热方案",
    "model_validation": "模型验证",
    "outcomes": "结果指标",
    "evidence_maturity": "证据成熟度",
}
QUEUE_FIELDS = (
    "paper_id",
    "title",
    "doi",
    "journal",
    "year",
    "finder_decision",
    "pdf_status",
    "source_pdf",
    "record_path",
    "analysis_status",
)
EVIDENCE_FIELDS = (
    "paper_id",
    "dimension",
    "claim_id",
    "statement",
    "evidence_scope",
    "support",
    "locator",
    "excerpt",
    "confidence",
    "notes",
)
REQUIRED_OUTPUTS = (
    "00-reader-intake.md",
    "01-reading-queue.csv",
    "02-evidence-ledger.csv",
    "03-cross-paper-synthesis.md",
    "04-human-check.md",
    "synthesis.json",
    "records",
    "papers",
)
READING_STATUSES = {"pending", "partial", "complete", "blocked"}
PDF_STATUSES = {"available", "missing", "invalid"}
EVIDENCE_SCOPES = {"abstract", "full_text"}
SUPPORT_LABELS = {"direct", "inferred", "contradictory"}
CONFIDENCE_LABELS = {"high", "medium", "low"}
LOCATOR_FIELDS = ("section", "page", "figure", "table", "supplement")
INCLUDE_DECISIONS = {"include", "included", "accept", "accepted"}
NATURE_DOWNLOADER_PDF_STATUSES = {
    "downloaded",
    "downloaded_with_si",
    "open_access_downloaded",
}
DOMAIN_STATUSES = {"reported", "derived", "not-reported", "not-applicable"}
COMPARABILITY_VALUES = {
    "comparable",
    "partially-comparable",
    "not-comparable",
    "insufficient-reporting",
}
SOURCE_ID_PATTERN = re.compile(r"^[SCFT][0-9]{3,}$")


class ReaderError(Exception):
    """Expected user-facing validation or input error."""


def clean(value: Any) -> str:
    return "" if value is None else str(value).strip()


def normalize_doi(value: str) -> str:
    doi = clean(value).lower()
    doi = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", doi)
    return re.sub(r"^doi:\s*", "", doi).strip().rstrip(".,;)")


def stable_paper_id(doi: str, title: str, source: str) -> str:
    key = normalize_doi(doi) or re.sub(r"\W+", " ", title.lower()).strip() or source
    return "p-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]


def is_pdf(path: Path) -> bool:
    try:
        if not path.is_file() or path.stat().st_size < 5:
            return False
        with path.open("rb") as handle:
            return handle.read(5) == b"%PDF-"
    except OSError:
        return False


def display_path(path: Path, base: Path | None = None) -> str:
    resolved = path.expanduser().resolve()
    if base is not None:
        try:
            return resolved.relative_to(base.resolve()).as_posix()
        except ValueError:
            pass
    return str(resolved)


def resolve_pdf(raw: str, finder_dir: Path | None) -> tuple[Path | None, str, str]:
    if not clean(raw):
        return None, "missing", ""
    supplied = Path(raw).expanduser()
    candidates = [supplied]
    if finder_dir is not None and not supplied.is_absolute():
        candidates.insert(0, finder_dir / supplied)
    for candidate in candidates:
        if candidate.exists():
            status = "available" if is_pdf(candidate) else "invalid"
            return candidate.resolve(), status, display_path(candidate)
    return candidates[0], "missing", clean(raw)


def read_csv(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        raise ReaderError(f"ledger not found: {path}")
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ReaderError(f"ledger has no header: {path}")
        return [{clean(k): clean(v) for k, v in row.items() if k is not None} for row in reader]


def write_csv(path: Path, fields: Iterable[str], rows: Iterable[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(fields), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def unresolved_domain_value() -> dict[str, Any]:
    return {
        "value": "",
        "unit": "",
        "status": "not-reported",
        "source_ids": [],
    }


def empty_source_map() -> dict[str, Any]:
    return {
        "blocks": [],
        "pages": [],
        "figures": [],
        "tables": [],
        "glossary": [],
    }


def record_template(
    item: dict[str, str], reading_task: str = "structured", source_format: str = "pdf-text"
) -> dict[str, Any]:
    status = "pending" if item["pdf_status"] == "available" else "blocked"
    return {
        "schema_version": "1.1",
        "paper_id": item["paper_id"],
        "reading_task": reading_task,
        "source_format": source_format,
        "metadata": {
            "title": item["title"],
            "doi": item["doi"],
            "journal": item["journal"],
            "year": item["year"],
        },
        "source_pdf": item["source_pdf"],
        "pdf_status": item["pdf_status"],
        "reading_status": status,
        "coverage": {"pages_read": [], "sections_read": [], "notes": ""},
        "source_map": empty_source_map(),
        "dimensions": {
            name: {"summary": "", "claims": [], "unknowns": []} for name in DIMENSIONS
        },
        **{name: [unresolved_domain_value()] for name in DOMAIN_FIELDS},
    }


def read_download_mapping(path: Path) -> dict[str, dict[str, str]]:
    rows = read_csv(path)
    required = {"record_id", "doi", "file_path", "status"}
    if rows:
        missing = sorted(required - set(rows[0]))
        if missing:
            raise ReaderError("full-text file map is missing fields: " + ", ".join(missing))
    mapping: dict[str, dict[str, str]] = {}
    for row in rows:
        record_id = clean(row.get("record_id"))
        if not record_id or record_id in mapping:
            raise ReaderError("full-text file map has a missing or duplicate record_id")
        mapping[record_id] = row
    return mapping


def finder_items(
    ledger: Path,
    finder_dir: Path,
    download_mapping: Path | None = None,
) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    mapping = read_download_mapping(download_mapping) if download_mapping else None
    for row in read_csv(ledger):
        ledger_version = clean(row.get("schema_version"))
        if ledger_version and ledger_version != "2.0":
            raise ReaderError(f"unsupported Finder ledger schema_version: {ledger_version}")
        decision = clean(row.get("decision")).lower()
        if decision not in INCLUDE_DECISIONS:
            continue
        if mapping is not None:
            record_id = clean(row.get("record_id"))
            downloaded = mapping.get(record_id)
            if (
                downloaded is None
                or clean(downloaded.get("status")).casefold() not in NATURE_DOWNLOADER_PDF_STATUSES
                or not clean(downloaded.get("file_path"))
            ):
                continue
            _, pdf_status, pdf_ref = resolve_pdf(
                downloaded["file_path"], download_mapping.parent
            )
        else:
            _, pdf_status, pdf_ref = resolve_pdf(row.get("fulltext_path", ""), finder_dir)
        title = clean(row.get("title")) or "Untitled paper"
        doi = normalize_doi(row.get("doi", ""))
        paper_id = stable_paper_id(doi, title, pdf_ref)
        items.append(
            {
                "paper_id": paper_id,
                "title": title,
                "doi": doi,
                "journal": clean(row.get("journal")),
                "year": clean(row.get("year")),
                "finder_decision": decision,
                "pdf_status": pdf_status,
                "source_pdf": pdf_ref,
                "record_path": f"records/{paper_id}.json",
                "analysis_status": "pending" if pdf_status == "available" else "blocked",
            }
        )
    return items


def standalone_item(path: Path) -> dict[str, str]:
    resolved = path.expanduser().resolve()
    status = "available" if is_pdf(resolved) else ("invalid" if resolved.exists() else "missing")
    title = resolved.stem or "Untitled paper"
    paper_id = stable_paper_id("", title, str(resolved))
    return {
        "paper_id": paper_id,
        "title": title,
        "doi": "",
        "journal": "",
        "year": "",
        "finder_decision": "user-supplied",
        "pdf_status": status,
        "source_pdf": str(resolved),
        "record_path": f"records/{paper_id}.json",
        "analysis_status": "pending" if status == "available" else "blocked",
    }


def deduplicate_items(items: list[dict[str, str]]) -> list[dict[str, str]]:
    seen: set[str] = set()
    result: list[dict[str, str]] = []
    for item in items:
        key = normalize_doi(item["doi"]) or item["source_pdf"] or item["paper_id"]
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result


def prepare(args: argparse.Namespace) -> int:
    output = Path(args.output_dir).expanduser().resolve()
    finder_dir = Path(args.finder_dir).expanduser().resolve() if args.finder_dir else None
    ledger = Path(args.ledger).expanduser().resolve() if args.ledger else None
    download_mapping = (
        Path(args.download_mapping).expanduser().resolve() if args.download_mapping else None
    )
    if finder_dir is not None and ledger is None:
        ledger = finder_dir / "02-paper-ledger.csv"
    inferred_finder_dir = finder_dir
    if inferred_finder_dir is None and ledger is not None and (ledger.parent / "search-protocol.json").is_file():
        inferred_finder_dir = ledger.parent
    if inferred_finder_dir is not None:
        consent_path = Path(args.workflow_consent).expanduser().resolve() if args.workflow_consent else None
        try:
            validate_consent(inferred_finder_dir, "reader", consent_path)
        except ConsentError as exc:
            raise ReaderError(f"Finder handoff is not authorized for Reader: {exc}") from exc
    if ledger is None and not args.pdf:
        raise ReaderError("provide --finder-dir, --ledger, or at least one --pdf")
    if download_mapping is not None and ledger is None:
        raise ReaderError("--download-mapping requires a Finder ledger")
    if output.exists() and any((output / name).exists() for name in REQUIRED_OUTPUTS) and not args.force:
        raise ReaderError(f"reader workspace already exists: {output}; use --force to refresh templates")

    items: list[dict[str, str]] = []
    if ledger is not None:
        base = finder_dir or ledger.parent
        items.extend(finder_items(ledger, base, download_mapping))
    items.extend(standalone_item(Path(value)) for value in args.pdf)
    items = deduplicate_items(items)
    if not items:
        raise ReaderError("no included Finder records with successful PDFs or supplied PDFs were found")

    (output / "records").mkdir(parents=True, exist_ok=True)
    (output / "papers").mkdir(parents=True, exist_ok=True)
    (output / "assets").mkdir(parents=True, exist_ok=True)
    for item in items:
        record_path = output / item["record_path"]
        if not record_path.exists() or args.force:
            write_json(record_path, record_template(item, args.task, args.source_format))
    write_csv(output / "01-reading-queue.csv", QUEUE_FIELDS, items)
    write_csv(output / "02-evidence-ledger.csv", EVIDENCE_FIELDS, [])
    source_line = display_path(ledger) if ledger is not None else "user-supplied PDFs"
    if download_mapping is not None:
        source_line += f"; full-text file map: {display_path(download_mapping)}"
    handoff_line = "verified" if inferred_finder_dir is not None else "not applicable"
    available = sum(item["pdf_status"] == "available" for item in items)
    output.joinpath("00-reader-intake.md").write_text(
        "# Reader Intake\n\n"
        f"- Source: `{source_line}`\n"
        f"- Papers queued: {len(items)}\n"
        f"- Valid PDFs available: {available}\n"
        f"- Finder handoff: {handoff_line}\n"
        f"- Reading task: `{args.task}`\n"
        f"- Source format: `{args.source_format}`\n"
        "- Framework: Problem -> Representation -> Input/Output -> Objective -> "
        "Computation -> Data -> Evidence -> Delta -> Limitation\n"
        "- Evidence rule: metadata is bibliographic context, not scientific support.\n",
        encoding="utf-8",
    )
    write_json(
        output / "synthesis.json",
        {"schema_version": "1.1", "scope": "", "comparisons": [], "gaps": []},
    )
    render_workspace(output, allow_invalid=True)
    print(f"prepared {len(items)} paper record(s) in {output}")
    return 0


def load_records(output: Path) -> list[dict[str, Any]]:
    records_dir = output / "records"
    if not records_dir.is_dir():
        raise ReaderError(f"records directory not found: {records_dir}")
    records: list[dict[str, Any]] = []
    for path in sorted(records_dir.glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ReaderError(f"invalid record JSON {path}: {exc}") from exc
        payload["_record_path"] = path
        records.append(payload)
    if not records:
        raise ReaderError(f"no paper records found in {records_dir}")
    return records


def locator_text(locator: Any) -> str:
    if not isinstance(locator, dict):
        return ""
    return "; ".join(
        f"{field}={clean(locator.get(field))}" for field in LOCATOR_FIELDS if clean(locator.get(field))
    )


def source_map_ids(source_map: Any) -> set[str]:
    if not isinstance(source_map, dict):
        return set()
    result: set[str] = set()
    for collection in ("blocks", "figures", "tables"):
        values = source_map.get(collection, [])
        if isinstance(values, list):
            result.update(
                clean(item.get("id"))
                for item in values
                if isinstance(item, dict) and clean(item.get("id"))
            )
    return result


def validate_source_map(paper_id: str, source_map: Any) -> list[str]:
    prefix = f"{paper_id}/source_map"
    if not isinstance(source_map, dict):
        return [f"{prefix}: source_map must be an object"]
    errors: list[str] = []
    ids: list[str] = []
    block_orders: list[int] = []
    for collection, expected_prefix in (("blocks", None), ("figures", "F"), ("tables", "T")):
        values = source_map.get(collection)
        if not isinstance(values, list):
            errors.append(f"{prefix}: {collection} must be a list")
            continue
        for index, item in enumerate(values, start=1):
            item_prefix = f"{prefix}/{collection}-{index}"
            if not isinstance(item, dict):
                errors.append(f"{item_prefix}: entry must be an object")
                continue
            source_id = clean(item.get("id"))
            if not SOURCE_ID_PATTERN.fullmatch(source_id):
                errors.append(f"{item_prefix}: id must be a stable S/C/F/T block ID")
            elif expected_prefix and not source_id.startswith(expected_prefix):
                errors.append(f"{item_prefix}: id must start with {expected_prefix}")
            ids.append(source_id)
            if collection == "blocks":
                if source_id.startswith(("F", "T")):
                    errors.append(f"{item_prefix}: F/T entries belong in figures/tables")
                confidence = clean(item.get("confidence"))
                if confidence and confidence not in CONFIDENCE_LABELS:
                    errors.append(f"{item_prefix}: invalid confidence {confidence!r}")
                order = item.get("order")
                if not isinstance(order, int) or order < 1:
                    errors.append(f"{item_prefix}: order must be a positive integer")
                else:
                    block_orders.append(order)
            for field in ("refs",):
                refs = item.get(field, [])
                if not isinstance(refs, list):
                    errors.append(f"{item_prefix}: {field} must be a list")
            for field in ("insert_after", "caption_id", "placed_after"):
                ref = clean(item.get(field))
                if ref and not SOURCE_ID_PATTERN.fullmatch(ref):
                    errors.append(f"{item_prefix}: {field} must be an S/C/F/T block ID")
    known_ids = {source_id for source_id in ids if source_id}
    if len(known_ids) != len([source_id for source_id in ids if source_id]):
        errors.append(f"{prefix}: block IDs must be unique")
    if len(set(block_orders)) != len(block_orders):
        errors.append(f"{prefix}: block reading-order values must be unique")
    for collection in ("blocks", "figures", "tables"):
        for item in source_map.get(collection, []) if isinstance(source_map.get(collection), list) else []:
            if not isinstance(item, dict):
                continue
            refs = item.get("refs", [])
            refs = refs if isinstance(refs, list) else []
            for ref in [*refs, item.get("insert_after"), item.get("caption_id"), item.get("placed_after")]:
                value = clean(ref)
                if value and value not in known_ids:
                    errors.append(f"{prefix}: {clean(item.get('id'))} references unknown source ID {value}")
    pages = source_map.get("pages")
    if not isinstance(pages, list):
        errors.append(f"{prefix}: pages must be a list")
    else:
        for index, page in enumerate(pages, start=1):
            if not isinstance(page, dict) or not isinstance(page.get("block_ids"), list):
                errors.append(f"{prefix}/page-{index}: page must contain block_ids list")
                continue
            for ref in page["block_ids"]:
                if clean(ref) not in known_ids:
                    errors.append(f"{prefix}/page-{index}: unknown source ID {clean(ref)}")
    glossary = source_map.get("glossary")
    if not isinstance(glossary, list):
        errors.append(f"{prefix}: glossary must be a list")
    return errors


def validate_domain_fields(record: dict[str, Any], source_ids: set[str]) -> list[str]:
    paper_id = clean(record.get("paper_id")) or "<missing-paper-id>"
    errors: list[str] = []
    for field in DOMAIN_FIELDS:
        values = record.get(field)
        if not isinstance(values, list):
            errors.append(f"{paper_id}/{field}: must be a list of domain values")
            continue
        for index, item in enumerate(values, start=1):
            prefix = f"{paper_id}/{field}-{index}"
            if not isinstance(item, dict):
                errors.append(f"{prefix}: domain value must be an object")
                continue
            missing_keys = {"value", "unit", "status", "source_ids"} - set(item)
            if missing_keys:
                errors.append(f"{prefix}: missing fields {sorted(missing_keys)}")
            status = clean(item.get("status"))
            if status not in DOMAIN_STATUSES:
                errors.append(f"{prefix}: invalid status {status!r}")
            if status in {"reported", "derived"} and not clean(item.get("value")):
                errors.append(f"{prefix}: {status} value is required")
            if status == "derived" and not clean(item.get("formula")):
                errors.append(f"{prefix}: derived values require formula")
            refs = item.get("source_ids")
            if not isinstance(refs, list):
                errors.append(f"{prefix}: source_ids must be a list")
                continue
            if status in {"reported", "derived"} and not refs:
                errors.append(f"{prefix}: {status} values require source_ids")
            for ref in refs:
                if clean(ref) not in source_ids:
                    errors.append(f"{prefix}: unknown source ID {clean(ref)}")
    return errors


def validate_record(record: dict[str, Any], complete_required: bool) -> list[str]:
    errors: list[str] = []
    paper_id = clean(record.get("paper_id")) or "<missing-paper-id>"
    schema_version = clean(record.get("schema_version"))
    if schema_version not in {"1.0", "1.1"}:
        errors.append(f"{paper_id}: schema_version must be 1.0 or 1.1")
    if schema_version == "1.1":
        reading_task = clean(record.get("reading_task"))
        source_format = clean(record.get("source_format"))
        if reading_task not in READING_TASKS:
            errors.append(f"{paper_id}: invalid reading_task {reading_task!r}")
        if source_format not in SOURCE_FORMATS:
            errors.append(f"{paper_id}: invalid source_format {source_format!r}")
        errors.extend(validate_source_map(paper_id, record.get("source_map")))
        errors.extend(validate_domain_fields(record, source_map_ids(record.get("source_map"))))
    status = clean(record.get("reading_status"))
    if status not in READING_STATUSES:
        errors.append(f"{paper_id}: invalid reading_status {status!r}")
    pdf_status = clean(record.get("pdf_status"))
    if pdf_status not in PDF_STATUSES:
        errors.append(f"{paper_id}: invalid pdf_status {pdf_status!r}")
    if status == "complete" and pdf_status != "available":
        errors.append(f"{paper_id}: complete reading requires an available PDF")
    if pdf_status == "available" and not is_pdf(Path(clean(record.get("source_pdf"))).expanduser()):
        errors.append(f"{paper_id}: declared available source PDF is missing or invalid")
    if complete_required and status != "complete":
        errors.append(f"{paper_id}: reading_status is {status!r}, expected 'complete'")

    dimensions = record.get("dimensions")
    if not isinstance(dimensions, dict):
        return errors + [f"{paper_id}: dimensions must be an object"]
    if set(dimensions) != set(DIMENSIONS):
        missing = sorted(set(DIMENSIONS) - set(dimensions))
        extra = sorted(set(dimensions) - set(DIMENSIONS))
        errors.append(f"{paper_id}: dimension keys differ; missing={missing}, extra={extra}")

    seen_claim_ids: set[str] = set()
    for dimension in DIMENSIONS:
        block = dimensions.get(dimension)
        if not isinstance(block, dict):
            errors.append(f"{paper_id}/{dimension}: dimension must be an object")
            continue
        summary = clean(block.get("summary"))
        claims = block.get("claims")
        unknowns = block.get("unknowns")
        if not isinstance(claims, list):
            errors.append(f"{paper_id}/{dimension}: claims must be a list")
            claims = []
        if not isinstance(unknowns, list) or any(not clean(value) for value in unknowns):
            errors.append(f"{paper_id}/{dimension}: unknowns must be a list of non-empty strings")
            unknowns = []
        if status == "complete" and (not summary or (not claims and not unknowns)):
            errors.append(f"{paper_id}/{dimension}: complete reading requires a summary and a claim or unknown")
        for index, claim in enumerate(claims, start=1):
            prefix = f"{paper_id}/{dimension}/claim-{index}"
            if not isinstance(claim, dict):
                errors.append(f"{prefix}: claim must be an object")
                continue
            claim_id = clean(claim.get("claim_id"))
            if not claim_id:
                errors.append(f"{prefix}: claim_id is required")
            elif claim_id in seen_claim_ids:
                errors.append(f"{prefix}: duplicate claim_id {claim_id}")
            else:
                seen_claim_ids.add(claim_id)
            if not clean(claim.get("statement")):
                errors.append(f"{prefix}: statement is required")
            scope = clean(claim.get("evidence_scope"))
            if scope not in EVIDENCE_SCOPES:
                errors.append(f"{prefix}: scientific evidence_scope must be abstract or full_text")
            support = clean(claim.get("support"))
            if support not in SUPPORT_LABELS:
                errors.append(f"{prefix}: invalid support label {support!r}")
            confidence = clean(claim.get("confidence"))
            if confidence not in CONFIDENCE_LABELS:
                errors.append(f"{prefix}: invalid confidence {confidence!r}")
            if support == "inferred" and confidence == "high":
                errors.append(f"{prefix}: inferred support cannot have high confidence")
            locator = claim.get("locator")
            location = locator_text(locator)
            claim_source_ids = claim.get("source_ids", [])
            if not isinstance(claim_source_ids, list):
                errors.append(f"{prefix}: source_ids must be a list")
                claim_source_ids = []
            known_source_ids = source_map_ids(record.get("source_map"))
            for source_id in claim_source_ids:
                if clean(source_id) not in known_source_ids:
                    errors.append(f"{prefix}: unknown source ID {clean(source_id)}")
            if not location and not claim_source_ids:
                errors.append(f"{prefix}: at least one source locator is required (or a source_id)")
            if scope == "abstract" and "abstract" not in clean((locator or {}).get("section")).lower():
                if not claim_source_ids:
                    errors.append(f"{prefix}: abstract evidence must use an Abstract section locator")
    return errors


def collect_claims(records: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    claims: dict[str, dict[str, Any]] = {}
    for record in records:
        paper_id = clean(record.get("paper_id"))
        for dimension in DIMENSIONS:
            block = record.get("dimensions", {}).get(dimension, {})
            for claim in block.get("claims", []) if isinstance(block, dict) else []:
                if isinstance(claim, dict) and clean(claim.get("claim_id")):
                    enriched = dict(claim)
                    enriched["paper_id"] = paper_id
                    enriched["paper_title"] = clean(record.get("metadata", {}).get("title"))
                    enriched["dimension"] = dimension
                    claims[clean(claim["claim_id"])] = enriched
    return claims


def load_synthesis(output: Path) -> dict[str, Any]:
    path = output / "synthesis.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ReaderError(f"invalid synthesis JSON {path}: {exc}") from exc


def validate_synthesis(payload: dict[str, Any], claim_ids: set[str]) -> list[str]:
    errors: list[str] = []
    schema_version = clean(payload.get("schema_version"))
    if schema_version not in {"1.0", "1.1"}:
        errors.append("synthesis: schema_version must be 1.0 or 1.1")
    comparisons = payload.get("comparisons")
    if not isinstance(comparisons, list):
        return errors + ["synthesis: comparisons must be a list"]
    gaps = payload.get("gaps")
    if not isinstance(gaps, list) or any(not clean(value) for value in gaps):
        errors.append("synthesis: gaps must be a list of non-empty strings")
    for index, comparison in enumerate(comparisons, start=1):
        prefix = f"synthesis/comparison-{index}"
        if not isinstance(comparison, dict):
            errors.append(f"{prefix}: comparison must be an object")
            continue
        if not clean(comparison.get("theme")) or not clean(comparison.get("statement")):
            errors.append(f"{prefix}: theme and statement are required")
        refs: list[str] = []
        for field in ("supporting_claim_ids", "contradicting_claim_ids"):
            values = comparison.get(field, [])
            if not isinstance(values, list):
                errors.append(f"{prefix}: {field} must be a list")
                continue
            refs.extend(clean(value) for value in values if clean(value))
        if not refs:
            errors.append(f"{prefix}: at least one supporting or contradicting claim ID is required")
        for ref in refs:
            if ref not in claim_ids:
                errors.append(f"{prefix}: unknown claim ID {ref}")
        if clean(comparison.get("confidence")) not in CONFIDENCE_LABELS:
            errors.append(f"{prefix}: confidence must be high, medium, or low")
        if schema_version == "1.1":
            comparability = clean(comparison.get("comparability"))
            if comparability not in COMPARABILITY_VALUES:
                errors.append(
                    f"{prefix}: comparability must be one of {sorted(COMPARABILITY_VALUES)}"
                )
            incompatible = comparison.get("incompatible_conditions", [])
            if not isinstance(incompatible, list) or any(not clean(value) for value in incompatible):
                errors.append(f"{prefix}: incompatible_conditions must be a list of non-empty strings")
                incompatible = []
            ranking = comparison.get("ranking", [])
            if not isinstance(ranking, list) or any(not clean(value) for value in ranking):
                errors.append(f"{prefix}: ranking must be a list of non-empty strings")
                ranking = []
            if ranking and (comparability != "comparable" or incompatible):
                errors.append(f"{prefix}: incompatible or non-comparable conditions must not be ranked")
    return errors


def dimension_block(record: dict[str, Any], name: str) -> dict[str, Any]:
    block = record.get("dimensions", {}).get(name, {})
    return block if isinstance(block, dict) else {}


def dimension_summary(record: dict[str, Any], name: str) -> str:
    return clean(dimension_block(record, name).get("summary"))


def domain_value_text(item: dict[str, Any]) -> str:
    status = clean(item.get("status"))
    if status in {"not-reported", "not-applicable"}:
        return {"not-reported": "未报告", "not-applicable": "不适用"}[status]
    value = clean(item.get("value"))
    unit = clean(item.get("unit"))
    rendered = " ".join(part for part in (value, unit) if part)
    if status == "derived":
        rendered += f"（派生值：{clean(item.get('formula')) or '缺少公式'}）"
    return rendered or "待确认"


def render_domain_groups(record: dict[str, Any], fields: Iterable[str]) -> list[str]:
    lines: list[str] = []
    for field in fields:
        values = record.get(field, [])
        if not isinstance(values, list) or not values:
            lines.append(f"- {DOMAIN_LABELS[field]}：待确认")
            continue
        for item in values:
            if isinstance(item, dict):
                lines.append(f"- {DOMAIN_LABELS[field]}：{domain_value_text(item)}")
    return lines


def claim_source_locations(record: dict[str, Any]) -> list[str]:
    locations: list[str] = []
    for dimension in DIMENSIONS:
        for claim in dimension_block(record, dimension).get("claims", []):
            if not isinstance(claim, dict):
                continue
            refs = claim.get("source_ids", [])
            if isinstance(refs, list) and refs:
                locations.extend(clean(ref) for ref in refs if clean(ref))
            else:
                locator = locator_text(claim.get("locator"))
                if locator:
                    locations.append(locator)
    for field in DOMAIN_FIELDS:
        values = record.get(field, [])
        for item in values if isinstance(values, list) else []:
            if isinstance(item, dict) and isinstance(item.get("source_ids"), list):
                locations.extend(clean(ref) for ref in item["source_ids"] if clean(ref))
    return list(dict.fromkeys(locations))


def missing_items(record: dict[str, Any]) -> list[str]:
    missing: list[str] = []
    for dimension in DIMENSIONS:
        unknowns = dimension_block(record, dimension).get("unknowns", [])
        if isinstance(unknowns, list):
            missing.extend(clean(value) for value in unknowns if clean(value))
    for field in DOMAIN_FIELDS:
        values = record.get(field, [])
        if not isinstance(values, list) or not values:
            missing.append(f"{DOMAIN_LABELS[field]} unresolved")
            continue
        if all(isinstance(item, dict) and clean(item.get("status")) == "not-reported" for item in values):
            missing.append(f"{DOMAIN_LABELS[field]} not reported")
    return list(dict.fromkeys(missing))


def render_researcher_analysis(record: dict[str, Any]) -> list[str]:
    conclusion = dimension_summary(record, "delta") or dimension_summary(record, "evidence") or "待确认。"
    boundary = dimension_summary(record, "limitation") or "待确认。"
    method_parts = [
        value for value in (
            dimension_summary(record, "representation"),
            dimension_summary(record, "computation"),
        ) if value
    ]
    significance_parts = [
        value for value in (
            dimension_summary(record, "problem"),
            dimension_summary(record, "objective"),
            dimension_summary(record, "delta"),
        ) if value
    ]
    lines = ["## 结论", "", conclusion, "", "## 适用边界", "", boundary, ""]
    lines.extend(["## 研究对象与工况", ""])
    lines.extend(render_domain_groups(record, ("battery_context", "system_context", "test_conditions", "intervention")))
    lines.extend(["", "## 方法或模型", "", " ".join(method_parts) or "待确认。", ""])
    lines.extend(["## 定量结果", ""])
    lines.extend(render_domain_groups(record, ("outcomes",)))
    lines.extend(["", "## 证据强度", ""])
    lines.extend(render_domain_groups(record, ("model_validation", "evidence_maturity")))
    evidence_summary = dimension_summary(record, "evidence")
    if evidence_summary:
        lines.extend(["", evidence_summary])
    lines.extend(["", "## 研究意义", "", " ".join(significance_parts) or "待确认。", ""])
    lines.extend(["## 原文定位", ""])
    locations = claim_source_locations(record)
    lines.extend(f"- {location}" for location in locations)
    if not locations:
        lines.append("- 尚未记录原文位置。")
    lines.extend(["", "## 未报告与待确认项", ""])
    missing = missing_items(record)
    lines.extend(f"- {item}" for item in missing)
    if not missing:
        lines.append("- 当前没有未解决项。")
    lines.append("")
    return lines


def render_media_item(item: dict[str, Any], captions: dict[str, dict[str, Any]]) -> list[str]:
    source_id = clean(item.get("id"))
    caption = captions.get(clean(item.get("caption_id")), {})
    label = "图" if source_id.startswith("F") else "表"
    title = clean(item.get("alt_text")) or source_id
    lines = [f'<a id="{source_id}"></a>', f"### {label}: {title}", ""]
    placed_after = clean(item.get("placed_after"))
    if placed_after:
        lines.extend([f"**Placed near:** {placed_after}", ""])
    image_path = clean(item.get("image_path"))
    if image_path:
        lines.extend([f"![{title}]({image_path})", ""])
    else:
        lines.extend([f"_{label} asset pending manual extraction._", ""])
    lines.extend(
        [
            f"**Original caption:** {clean(caption.get('original_text')) or '未提供。'}",
            "",
            f"**中文图注:** {clean(caption.get('translation')) or '未提供。'}",
            "",
        ]
    )
    return lines


def render_bilingual_body(record: dict[str, Any]) -> list[str]:
    source_map = record.get("source_map", {})
    blocks = source_map.get("blocks", []) if isinstance(source_map, dict) else []
    figures = source_map.get("figures", []) if isinstance(source_map, dict) else []
    tables = source_map.get("tables", []) if isinstance(source_map, dict) else []
    valid_blocks = [item for item in blocks if isinstance(item, dict)]
    captions = {clean(item.get("id")): item for item in valid_blocks if clean(item.get("id")).startswith("C")}
    media = [item for item in [*figures, *tables] if isinstance(item, dict)]
    by_placement: dict[str, list[dict[str, Any]]] = {}
    for item in media:
        by_placement.setdefault(clean(item.get("placed_after")), []).append(item)
    lines = ["## 逐段中英对照", ""]
    if not valid_blocks:
        lines.extend(["_尚未建立原文块；当前视图仍为草稿。_", ""])
        return lines
    emitted_media: set[str] = set()
    for block in sorted(valid_blocks, key=lambda item: (item.get("order", 0), clean(item.get("id")))):
        source_id = clean(block.get("id"))
        if source_id.startswith("C") and source_id in {clean(item.get("caption_id")) for item in media}:
            continue
        page = clean(block.get("page")) or "页码未知"
        lines.extend(
            [
                f'<a id="{source_id}"></a>',
                f"**Source:** p.{page} {source_id}",
                "",
                f"**Original:** {clean(block.get('original_text')) or '[unavailable]'}",
                "",
                f"**中文:** {clean(block.get('translation')) or '[待翻译]'}",
                "",
            ]
        )
        for item in by_placement.get(source_id, []):
            lines.extend(render_media_item(item, captions))
            emitted_media.add(clean(item.get("id")))
    for item in media:
        if clean(item.get("id")) not in emitted_media:
            lines.extend(render_media_item(item, captions))
    return lines


def render_paper(record: dict[str, Any]) -> str:
    metadata = record.get("metadata", {})
    task = clean(record.get("reading_task")) or "structured"
    lines = [
        f"# {clean(metadata.get('title')) or clean(record.get('paper_id'))}",
        "",
        f"- DOI: `{clean(metadata.get('doi')) or 'not available'}`",
        f"- 期刊：{clean(metadata.get('journal')) or '未提供'}",
        f"- 年份：{clean(metadata.get('year')) or '未提供'}",
        f"- 阅读状态：`{clean(record.get('reading_status'))}`",
        "",
    ]
    if task in {"structured", "combined", "comparison"}:
        lines.extend(render_researcher_analysis(record))
    if task in {"bilingual", "combined"}:
        lines.extend(render_bilingual_body(record))
    return "\n".join(lines).rstrip() + "\n"


def render_index(records: list[dict[str, Any]], synthesis: dict[str, Any]) -> str:
    task = clean(records[0].get("reading_task")) or "structured"
    task_label = {
        "structured": "结构化精读",
        "bilingual": "全文中英对照",
        "combined": "结构化精读与中英对照",
        "comparison": "跨论文比较",
    }.get(task, task)
    lines = ["# 锂电文献阅读", "", f"阅读方式：{task_label}", ""]
    if task == "comparison":
        scope = clean(synthesis.get("scope"))
        lines.extend(["## 跨论文比较", "", scope or "尚未记录比较范围。", ""])
        lines.append("查看[跨论文综合](03-cross-paper-synthesis.md)。")
        lines.append("")
    lines.extend(["## 论文", ""])
    for record in records:
        metadata = record.get("metadata", {})
        title = clean(metadata.get("title")) or "题名缺失"
        paper_id = clean(record.get("paper_id"))
        conclusion = dimension_summary(record, "delta") or dimension_summary(record, "evidence")
        boundary = dimension_summary(record, "limitation")
        lines.extend(
            [
                f"### [{title}](papers/{paper_id}.md)",
                "",
                conclusion or "分析待完成。",
                "",
                f"适用边界：{boundary or '待确认。'}",
                "",
                f"状态：{clean(record.get('reading_status')) or '未知'}",
                "",
            ]
        )
    return "\n".join(lines).rstrip() + "\n"


def render_synthesis(payload: dict[str, Any], claims: Mapping[str, dict[str, Any]] | None = None) -> str:
    claims = claims or {}
    lines = ["# 跨论文综合", ""]
    if clean(payload.get("scope")):
        lines.extend([clean(payload.get("scope")), ""])
    comparisons = payload.get("comparisons", [])
    if not comparisons:
        lines.extend(["尚未记录有原文证据支持的跨论文比较。", ""])
    for item in comparisons:
        if not isinstance(item, dict):
            continue
        lines.extend([f"## {clean(item.get('theme'))}", "", clean(item.get("statement")), ""])
        for label, field in (("支持证据", "supporting_claim_ids"), ("相反证据", "contradicting_claim_ids")):
            refs = item.get(field, [])
            if refs:
                pointers = []
                for ref in refs:
                    claim = claims.get(clean(ref), {})
                    title = clean(claim.get("paper_title")) or "题名缺失"
                    source_ids = claim.get("source_ids", [])
                    location = ", ".join(clean(value) for value in source_ids if clean(value))
                    location = location or locator_text(claim.get("locator")) or "原文位置待补充"
                    pointers.append(f"{title}（{location}）")
                lines.append(f"- {label}：" + "；".join(pointers))
        comparability = clean(item.get("comparability"))
        if comparability:
            lines.append(f"- 可比性：`{comparability}`")
        incompatible = item.get("incompatible_conditions", [])
        if isinstance(incompatible, list) and incompatible:
            lines.append("- 不相容条件：" + "；".join(clean(value) for value in incompatible))
        ranking = item.get("ranking", [])
        if isinstance(ranking, list) and ranking:
            lines.append("- 排序：" + " > ".join(clean(value) for value in ranking))
        elif comparability and comparability != "comparable":
            lines.append("- 排序：因条件不完全可比而不作排序。")
        lines.extend([f"- 置信度：`{clean(item.get('confidence'))}`", ""])
    gaps = payload.get("gaps", [])
    lines.extend(["## 证据缺口", ""])
    if gaps:
        lines.extend(f"- {clean(gap)}" for gap in gaps if clean(gap))
    else:
        lines.append("- 尚未记录跨论文证据缺口。")
    lines.append("")
    return "\n".join(lines)


def render_workspace(output: Path, allow_invalid: bool = False) -> list[str]:
    records = load_records(output)
    errors: list[str] = []
    evidence_rows: list[dict[str, str]] = []
    queue_rows: list[dict[str, str]] = []
    for record in records:
        errors.extend(validate_record(record, complete_required=False))
        paper_id = clean(record.get("paper_id"))
        metadata = record.get("metadata", {})
        record_path = Path(record["_record_path"])
        queue_rows.append(
            {
                "paper_id": paper_id,
                "title": clean(metadata.get("title")),
                "doi": clean(metadata.get("doi")),
                "journal": clean(metadata.get("journal")),
                "year": clean(metadata.get("year")),
                "finder_decision": "include",
                "pdf_status": clean(record.get("pdf_status")),
                "source_pdf": clean(record.get("source_pdf")),
                "record_path": f"records/{record_path.name}",
                "analysis_status": clean(record.get("reading_status")),
            }
        )
        for dimension in DIMENSIONS:
            block = record.get("dimensions", {}).get(dimension, {})
            for claim in block.get("claims", []) if isinstance(block, dict) else []:
                if not isinstance(claim, dict):
                    continue
                evidence_rows.append(
                    {
                        "paper_id": paper_id,
                        "dimension": dimension,
                        "claim_id": clean(claim.get("claim_id")),
                        "statement": clean(claim.get("statement")),
                        "evidence_scope": clean(claim.get("evidence_scope")),
                        "support": clean(claim.get("support")),
                        "locator": locator_text(claim.get("locator")),
                        "excerpt": clean(claim.get("excerpt")),
                        "confidence": clean(claim.get("confidence")),
                        "notes": clean(claim.get("notes")),
                    }
                )
        (output / "papers" / f"{paper_id}.md").write_text(render_paper(record), encoding="utf-8")

    claims = collect_claims(records)
    synthesis = load_synthesis(output)
    errors.extend(validate_synthesis(synthesis, set(claims)))
    write_csv(output / "01-reading-queue.csv", QUEUE_FIELDS, queue_rows)
    write_csv(output / "02-evidence-ledger.csv", EVIDENCE_FIELDS, evidence_rows)
    (output / "03-cross-paper-synthesis.md").write_text(render_synthesis(synthesis, claims), encoding="utf-8")
    (output / "index.md").write_text(render_index(records, synthesis), encoding="utf-8")

    checks = ["# Human Check", ""]
    for record in records:
        status = clean(record.get("reading_status"))
        if status != "complete":
            checks.append(f"- `{clean(record.get('paper_id'))}` reading status is `{status}`.")
        if clean(record.get("pdf_status")) != "available":
            checks.append(f"- `{clean(record.get('paper_id'))}` PDF is `{clean(record.get('pdf_status'))}`.")
        task = clean(record.get("reading_task")) or "structured"
        source_map = record.get("source_map", {})
        blocks = source_map.get("blocks", []) if isinstance(source_map, dict) else []
        figures = source_map.get("figures", []) if isinstance(source_map, dict) else []
        tables = source_map.get("tables", []) if isinstance(source_map, dict) else []
        if clean(record.get("source_format")) == "scanned-pdf":
            checks.append(
                f"- `{clean(record.get('paper_id'))}` requires manual OCR confidence review; Reader does not run an OCR backend."
            )
        if task in {"bilingual", "combined"}:
            if not blocks:
                checks.append(
                    f"- `{clean(record.get('paper_id'))}` has no bilingual source blocks; extraction/translation remains pending."
                )
            for block in blocks if isinstance(blocks, list) else []:
                if isinstance(block, dict) and (
                    not clean(block.get("original_text")) or not clean(block.get("translation"))
                ):
                    checks.append(
                        f"- `{clean(record.get('paper_id'))}` bilingual block {clean(block.get('id'))} is incomplete."
                    )
            for item in [
                *(figures if isinstance(figures, list) else []),
                *(tables if isinstance(tables, list) else []),
            ]:
                if not isinstance(item, dict):
                    continue
                image_path = clean(item.get("image_path"))
                asset_path = output / "papers" / image_path if image_path else None
                if not image_path or asset_path is None or not asset_path.resolve().is_file():
                    checks.append(
                        f"- `{clean(record.get('paper_id'))}` {clean(item.get('id'))} needs manual figure/table extraction and placement review."
                    )
    checks.extend(f"- Validation: {error}" for error in errors)
    if len(checks) == 2:
        checks.append("- No unresolved checks.")
    (output / "04-human-check.md").write_text("\n".join(checks) + "\n", encoding="utf-8")
    if errors and not allow_invalid:
        raise ReaderError("rendered with validation errors:\n- " + "\n- ".join(errors))
    return errors


def validate_workspace(output: Path, allow_incomplete: bool) -> list[str]:
    errors: list[str] = []
    for name in REQUIRED_OUTPUTS:
        if not (output / name).exists():
            errors.append(f"missing required output: {name}")
    if errors:
        return errors
    records = load_records(output)
    if any(clean(record.get("schema_version")) == "1.1" for record in records):
        if not (output / "index.md").is_file():
            errors.append("missing required output: index.md")
        if not (output / "assets").is_dir():
            errors.append("missing required output: assets")
    for record in records:
        errors.extend(validate_record(record, complete_required=not allow_incomplete))
    claims = collect_claims(records)
    if len(claims) != sum(
        len(record.get("dimensions", {}).get(dimension, {}).get("claims", []))
        for record in records
        for dimension in DIMENSIONS
    ):
        errors.append("claim IDs must be unique across the workspace")
    errors.extend(validate_synthesis(load_synthesis(output), set(claims)))
    return errors


def render_command(args: argparse.Namespace) -> int:
    output = Path(args.output_dir).expanduser().resolve()
    errors = render_workspace(output, allow_invalid=args.allow_invalid)
    print(f"rendered reader workspace in {output}; validation_errors={len(errors)}")
    return 0


def validate_command(args: argparse.Namespace) -> int:
    output = Path(args.output_dir).expanduser().resolve()
    errors = validate_workspace(output, allow_incomplete=args.allow_incomplete)
    if errors:
        print("reader workspace validation failed:", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 1
    print(f"reader workspace valid: {output}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    prepare_parser = subparsers.add_parser("prepare", help="create a reader workspace")
    prepare_parser.add_argument("--finder-dir", help="Finder output directory")
    prepare_parser.add_argument("--ledger", help="Finder-compatible paper list CSV")
    prepare_parser.add_argument("--workflow-consent", help="explicit Finder workflow-consent.json path")
    prepare_parser.add_argument(
        "--download-mapping",
        help="Nature Downloader record_id,doi,file_path,status mapping",
    )
    prepare_parser.add_argument("--pdf", action="append", default=[], help="additional PDF; repeatable")
    prepare_parser.add_argument(
        "--task",
        choices=sorted(READING_TASKS),
        default="structured",
        help="reader view to prepare (default: structured)",
    )
    prepare_parser.add_argument(
        "--source-format",
        choices=sorted(SOURCE_FORMATS),
        default="pdf-text",
        help="source routing hint from manifest.yaml (default: pdf-text)",
    )
    prepare_parser.add_argument("--output-dir", required=True)
    prepare_parser.add_argument("--force", action="store_true", help="refresh generated templates")
    prepare_parser.set_defaults(func=prepare)

    render_parser = subparsers.add_parser("render", help="render JSON records to reviewable outputs")
    render_parser.add_argument("--output-dir", required=True)
    render_parser.add_argument("--allow-invalid", action="store_true", help="render while preserving validation errors")
    render_parser.set_defaults(func=render_command)

    validate_parser = subparsers.add_parser("validate", help="validate a reader workspace")
    validate_parser.add_argument("--output-dir", required=True)
    validate_parser.add_argument("--allow-incomplete", action="store_true")
    validate_parser.set_defaults(func=validate_command)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except ReaderError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
