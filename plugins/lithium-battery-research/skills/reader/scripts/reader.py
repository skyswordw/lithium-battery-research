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


def record_template(item: dict[str, str]) -> dict[str, Any]:
    status = "pending" if item["pdf_status"] == "available" else "blocked"
    return {
        "schema_version": "1.0",
        "paper_id": item["paper_id"],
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
        "dimensions": {
            name: {"summary": "", "claims": [], "unknowns": []} for name in DIMENSIONS
        },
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
    for item in items:
        record_path = output / item["record_path"]
        if not record_path.exists() or args.force:
            write_json(record_path, record_template(item))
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
        "- Framework: Problem -> Representation -> Input/Output -> Objective -> "
        "Computation -> Data -> Evidence -> Delta -> Limitation\n"
        "- Evidence rule: metadata is bibliographic context, not scientific support.\n",
        encoding="utf-8",
    )
    write_json(output / "synthesis.json", {"schema_version": "1.0", "scope": "", "comparisons": [], "gaps": []})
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


def validate_record(record: dict[str, Any], complete_required: bool) -> list[str]:
    errors: list[str] = []
    paper_id = clean(record.get("paper_id")) or "<missing-paper-id>"
    if record.get("schema_version") != "1.0":
        errors.append(f"{paper_id}: schema_version must be 1.0")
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
            if not location:
                errors.append(f"{prefix}: at least one source locator is required")
            if scope == "abstract" and "abstract" not in clean((locator or {}).get("section")).lower():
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
    if payload.get("schema_version") != "1.0":
        errors.append("synthesis: schema_version must be 1.0")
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
    return errors


def render_paper(record: dict[str, Any]) -> str:
    metadata = record.get("metadata", {})
    lines = [
        f"# {clean(metadata.get('title')) or clean(record.get('paper_id'))}",
        "",
        f"- Paper ID: `{clean(record.get('paper_id'))}`",
        f"- DOI: `{clean(metadata.get('doi')) or 'not available'}`",
        f"- Journal: {clean(metadata.get('journal')) or 'not available'}",
        f"- Year: {clean(metadata.get('year')) or 'not available'}",
        f"- Reading status: `{clean(record.get('reading_status'))}`",
        f"- PDF status: `{clean(record.get('pdf_status'))}`",
        "",
    ]
    for dimension in DIMENSIONS:
        block = record.get("dimensions", {}).get(dimension, {})
        lines.extend([f"## {DIMENSION_LABELS[dimension]}", "", clean(block.get("summary")) or "Unresolved.", ""])
        claims = block.get("claims", []) if isinstance(block, dict) else []
        for claim in claims:
            if not isinstance(claim, dict):
                continue
            lines.extend(
                [
                    f"- `{clean(claim.get('claim_id'))}` {clean(claim.get('statement'))}",
                    f"  - Evidence: `{clean(claim.get('evidence_scope'))}` / `{clean(claim.get('support'))}` / `{clean(claim.get('confidence'))}`",
                    f"  - Locator: {locator_text(claim.get('locator')) or 'missing'}",
                ]
            )
            if clean(claim.get("notes")):
                lines.append(f"  - Notes: {clean(claim.get('notes'))}")
        unknowns = block.get("unknowns", []) if isinstance(block, dict) else []
        for unknown in unknowns:
            if clean(unknown):
                lines.append(f"- Unknown: {clean(unknown)}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def render_synthesis(payload: dict[str, Any]) -> str:
    lines = ["# Cross-Paper Synthesis", ""]
    if clean(payload.get("scope")):
        lines.extend([clean(payload.get("scope")), ""])
    comparisons = payload.get("comparisons", [])
    if not comparisons:
        lines.extend(["No evidence-linked cross-paper comparison has been recorded.", ""])
    for item in comparisons:
        if not isinstance(item, dict):
            continue
        lines.extend([f"## {clean(item.get('theme'))}", "", clean(item.get("statement")), ""])
        for label, field in (("Supporting", "supporting_claim_ids"), ("Contradicting", "contradicting_claim_ids")):
            refs = item.get(field, [])
            if refs:
                lines.append(f"- {label}: " + ", ".join(f"`{clean(ref)}`" for ref in refs))
        lines.extend([f"- Confidence: `{clean(item.get('confidence'))}`", ""])
    gaps = payload.get("gaps", [])
    lines.extend(["## Evidence Gaps", ""])
    if gaps:
        lines.extend(f"- {clean(gap)}" for gap in gaps if clean(gap))
    else:
        lines.append("- No cross-paper gap has been recorded.")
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
    (output / "03-cross-paper-synthesis.md").write_text(render_synthesis(synthesis), encoding="utf-8")

    checks = ["# Human Check", ""]
    for record in records:
        status = clean(record.get("reading_status"))
        if status != "complete":
            checks.append(f"- `{clean(record.get('paper_id'))}` reading status is `{status}`.")
        if clean(record.get("pdf_status")) != "available":
            checks.append(f"- `{clean(record.get('paper_id'))}` PDF is `{clean(record.get('pdf_status'))}`.")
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
