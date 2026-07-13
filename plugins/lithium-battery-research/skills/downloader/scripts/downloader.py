#!/usr/bin/env python3
"""Acquire and validate lawful full-text PDFs from Finder schema v2 outputs."""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import ipaddress
import json
import re
import shutil
import socket
import sys
import tempfile
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zlib
from collections import Counter
from pathlib import Path
from typing import Callable, Iterable, Mapping


FINDER_SCHEMA_VERSION = "2.0"
DOWNLOADER_SCHEMA_VERSION = "1.0"
DOWNLOAD_FIELDS = (
    "schema_version",
    "record_id",
    "title",
    "doi",
    "journal",
    "finder_decision",
    "oa_status",
    "requested_route",
    "source_url",
    "acquisition_method",
    "validation_status",
    "identity_status",
    "file_path",
    "file_size",
    "sha256",
    "status",
    "status_reason",
    "attempted_at",
)
MANUAL_FIELDS = (
    "schema_version",
    "task_id",
    "record_id",
    "title",
    "doi",
    "journal",
    "access_route",
    "url",
    "reason",
    "action",
    "status",
    "created_at",
)
REQUIRED_OUTPUTS = (
    "00-download-intake.md",
    "01-download-ledger.csv",
    "02-manual-queue.csv",
    "03-download-status.json",
    "papers",
)
DOWNLOAD_STATUSES = {
    "acquired",
    "needs-human-review",
    "manual-required",
    "failed",
    "not-eligible",
}
IDENTITY_STATUSES = {
    "verified-doi",
    "verified-title",
    "conflict-doi",
    "unclear",
    "not-checked",
}
MANUAL_STATUSES = {"pending", "imported", "needs-human-review"}
OPEN_ACCESS_STATES = {
    "open",
    "oa",
    "true",
    "gold",
    "green",
    "hybrid",
    "bronze",
    "diamond",
}
DOI_RE = re.compile(rb"10\.\d{4,9}/[-._;()/:A-Z0-9]+", re.I)
STREAM_RE = re.compile(rb"stream\r?\n(.*?)\r?\nendstream", re.S)
HTML_MARKERS = (
    b"captcha",
    b"access denied",
    b"enable javascript",
    b"verify you are human",
    b"unusual traffic",
    b"robot check",
    b"sign in",
)
DECISION_ALIASES = {
    "include": "include",
    "included": "include",
    "exclude": "exclude",
    "excluded": "exclude",
    "human-review": "human-review",
    "human_review": "human-review",
    "maybe": "human-review",
}
HttpGet = Callable[[str, Mapping[str, str], int], tuple[int, Mapping[str, str], bytes]]


class DownloaderError(RuntimeError):
    """Expected input, policy, or workspace error."""


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def normalize_space(value: object) -> str:
    return " ".join(str(value or "").split())


def normalize_doi(value: object) -> str:
    text = urllib.parse.unquote(normalize_space(value)).lower()
    text = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", text)
    match = re.search(r"10\.\d{4,9}/[-._;()/:a-z0-9]+", text, re.I)
    return match.group(0).rstrip(".,;)]}").lower() if match else ""


def normalize_title(value: object) -> str:
    text = unicodedata.normalize("NFKD", normalize_space(value)).casefold()
    return re.sub(r"[^a-z0-9]+", "", text)


def canonical_decision(value: object) -> str:
    key = normalize_space(value).casefold().replace(" ", "-")
    try:
        return DECISION_ALIASES[key]
    except KeyError as exc:
        raise DownloaderError(f"unsupported Finder decision: {value!r}") from exc


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    if not path.is_file():
        raise DownloaderError(f"CSV file not found: {path}")
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        fields = list(reader.fieldnames or [])
        return fields, [{key: normalize_space(value) for key, value in row.items()} for row in reader]


def write_csv(path: Path, fields: Iterable[str], rows: Iterable[Mapping[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(fields), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in writer.fieldnames})


def load_finder_ledger(path: Path) -> list[dict[str, str]]:
    fields, rows = read_csv(path)
    required = {
        "schema_version",
        "record_id",
        "title",
        "doi",
        "journal",
        "decision",
        "oa_status",
        "pdf_url",
        "fulltext_status",
        "fulltext_path",
    }
    missing = sorted(required - set(fields))
    if missing:
        raise DownloaderError("Finder ledger is missing fields: " + ", ".join(missing))
    record_ids: set[str] = set()
    for index, row in enumerate(rows, start=2):
        if row["schema_version"] != FINDER_SCHEMA_VERSION:
            raise DownloaderError(
                f"unsupported Finder ledger schema at row {index}: "
                f"{row['schema_version'] or 'unversioned'}"
            )
        if not row["record_id"] or not row["title"]:
            raise DownloaderError(f"Finder ledger row {index} requires record_id and title")
        if row["record_id"] in record_ids:
            raise DownloaderError(f"duplicate Finder record_id: {row['record_id']}")
        record_ids.add(row["record_id"])
        canonical_decision(row["decision"])
    return rows


def load_finder_queue(path: Path | None) -> dict[str, dict[str, str]]:
    if path is None or not path.exists():
        return {}
    fields, rows = read_csv(path)
    required = {"record_id", "access_route", "queue_reason", "status"}
    missing = sorted(required - set(fields))
    if missing:
        raise DownloaderError("Finder download queue is missing fields: " + ", ".join(missing))
    return {row["record_id"]: row for row in rows if row["record_id"]}


def safe_filename(record_id: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", record_id).strip("-.")
    if not cleaned or cleaned != record_id or len(cleaned) > 120:
        digest = hashlib.sha256(record_id.encode("utf-8")).hexdigest()[:20]
        cleaned = f"paper-{digest}"
    return cleaned + ".pdf"


def validate_download_url(url: str, *, allow_local: bool = False) -> None:
    try:
        parsed = urllib.parse.urlsplit(url)
        port = parsed.port
    except ValueError as exc:
        raise DownloaderError("full-text URL is malformed") from exc
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise DownloaderError("full-text URL must use HTTP(S)")
    if parsed.username or parsed.password:
        raise DownloaderError("full-text URL must not contain embedded credentials")
    if allow_local:
        return
    hostname = parsed.hostname.casefold()
    if hostname == "localhost" or hostname.endswith(".local"):
        raise DownloaderError("full-text URL must target a public host")
    try:
        addresses = {item[4][0] for item in socket.getaddrinfo(hostname, port or 443)}
    except socket.gaierror as exc:
        raise DownloaderError(f"full-text host cannot be resolved: {hostname}") from exc
    if not addresses:
        raise DownloaderError(f"full-text host cannot be resolved: {hostname}")
    for value in addresses:
        address = ipaddress.ip_address(value)
        if not address.is_global:
            raise DownloaderError("full-text URL must target a public address")


def audit_url(url: str) -> str:
    """Return a non-secret URL suitable for CSV audit artifacts."""

    try:
        parsed = urllib.parse.urlsplit(normalize_space(url))
    except ValueError:
        return ""
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return ""
    if parsed.username or parsed.password:
        return ""
    host = parsed.hostname
    try:
        port = parsed.port
    except ValueError:
        return ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    if port:
        host = f"{host}:{port}"
    return urllib.parse.urlunsplit((parsed.scheme, host, parsed.path, "", ""))


def urllib_get(url: str, headers: Mapping[str, str], max_bytes: int) -> tuple[int, Mapping[str, str], bytes]:
    request = urllib.request.Request(url, headers=dict(headers))
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            data = response.read(max_bytes + 1)
            response_headers = {key.casefold(): value for key, value in response.headers.items()}
            response_headers["x-final-url"] = response.geturl()
            return response.status, response_headers, data
    except urllib.error.HTTPError as exc:
        data = exc.read(min(max_bytes + 1, 1024 * 1024))
        return exc.code, {key.casefold(): value for key, value in exc.headers.items()}, data


def search_blob(data: bytes) -> bytes:
    parts = [data.lower()]
    for stream in STREAM_RE.findall(data):
        try:
            parts.append(zlib.decompress(stream).lower())
        except zlib.error:
            continue
    return b"\n".join(parts)


def identity_status(data: bytes, record: Mapping[str, str]) -> str:
    blob = search_blob(data)
    expected_doi = normalize_doi(record.get("doi", ""))
    found_dois = {normalize_doi(match.decode("latin-1", errors="ignore")) for match in DOI_RE.findall(blob)}
    found_dois.discard("")
    if expected_doi and expected_doi.encode("ascii", errors="ignore") in blob:
        return "verified-doi"
    if expected_doi and found_dois and expected_doi not in found_dois:
        return "conflict-doi"

    title_tokens = [
        token
        for token in re.findall(r"[a-z0-9]+", normalize_space(record.get("title", "")).casefold())
        if len(token) >= 5
    ][:10]
    if title_tokens:
        normalized_blob = re.sub(rb"[^a-z0-9]+", b" ", blob)
        hits = sum(re.search(rb"\b" + re.escape(token.encode()) + rb"\b", normalized_blob) is not None for token in title_tokens)
        required = min(len(title_tokens), max(2, (len(title_tokens) * 3 + 4) // 5))
        if hits >= required:
            return "verified-title"
    return "unclear"


def validate_pdf(data: bytes, record: Mapping[str, str], min_bytes: int, max_bytes: int) -> tuple[str, str]:
    if len(data) > max_bytes:
        raise DownloaderError(f"PDF exceeds size limit ({len(data)} bytes)")
    if len(data) < min_bytes:
        raise DownloaderError(f"PDF is too small ({len(data)} bytes)")
    if not data.startswith(b"%PDF-"):
        raise DownloaderError("response does not have a PDF signature")
    return "valid-pdf", identity_status(data, record)


def access_control_response(status: int, headers: Mapping[str, str], data: bytes) -> bool:
    if status in {401, 403, 407, 429}:
        return True
    content_type = normalize_space(headers.get("content-type", "")).casefold()
    sample = data[:200_000].lower()
    return "html" in content_type and any(marker in sample for marker in HTML_MARKERS)


def copy_pdf(data: bytes, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as handle:
        handle.write(data)
        temp_path = Path(handle.name)
    temp_path.replace(target)


def within_directory(path: Path, directory: Path) -> bool:
    try:
        path.resolve().relative_to(directory.resolve())
        return True
    except ValueError:
        return False


def empty_download_row(record: Mapping[str, str]) -> dict[str, str]:
    return {
        "schema_version": DOWNLOADER_SCHEMA_VERSION,
        "record_id": record["record_id"],
        "title": record["title"],
        "doi": normalize_doi(record.get("doi", "")),
        "journal": record.get("journal", ""),
        "finder_decision": canonical_decision(record["decision"]),
        "oa_status": record.get("oa_status", ""),
        "requested_route": "",
        "source_url": "",
        "acquisition_method": "none",
        "validation_status": "not-checked",
        "identity_status": "not-checked",
        "file_path": "",
        "file_size": "",
        "sha256": "",
        "status": "not-eligible",
        "status_reason": "",
        "attempted_at": "",
    }


def manual_task(record: Mapping[str, str], route: str, url: str, reason: str) -> dict[str, str]:
    task_id = "manual-" + hashlib.sha256(f"{record['record_id']}|{route}".encode()).hexdigest()[:16]
    return {
        "schema_version": DOWNLOADER_SCHEMA_VERSION,
        "task_id": task_id,
        "record_id": record["record_id"],
        "title": record["title"],
        "doi": normalize_doi(record.get("doi", "")),
        "journal": record.get("journal", ""),
        "access_route": route,
        "url": audit_url(url),
        "reason": reason,
        "action": "Use an authorized interactive route if permitted, then import the resulting PDF.",
        "status": "pending",
        "created_at": utc_now(),
    }


def set_pdf_result(
    row: dict[str, str], data: bytes, output_dir: Path, method: str, source_url: str,
    min_bytes: int, max_bytes: int,
) -> str:
    validation, identity = validate_pdf(data, row, min_bytes, max_bytes)
    target = output_dir / "papers" / safe_filename(row["record_id"])
    copy_pdf(data, target)
    row.update(
        requested_route="open-access" if method == "oa-download" else "researcher-supplied",
        source_url=audit_url(source_url),
        acquisition_method=method,
        validation_status=validation,
        identity_status=identity,
        file_path=str(target.relative_to(output_dir)),
        file_size=str(len(data)),
        sha256=hashlib.sha256(data).hexdigest(),
        attempted_at=utc_now(),
    )
    if identity in {"verified-doi", "verified-title"}:
        row.update(status="acquired", status_reason="PDF and paper identity validated")
    elif identity == "conflict-doi":
        row.update(status="needs-human-review", status_reason="PDF contains a different DOI")
    else:
        row.update(status="needs-human-review", status_reason="PDF identity could not be confirmed from DOI or title")
    return identity


def is_open_access(value: str) -> bool:
    return normalize_space(value).casefold().replace("_", "-") in OPEN_ACCESS_STATES


def write_intake(output_dir: Path, ledger: Path, queue: Path | None, row_count: int) -> None:
    text = [
        "# Download intake",
        "",
        f"- Finder ledger: {ledger}",
        f"- Finder queue: {queue if queue and queue.exists() else 'none'}",
        f"- Finder schema: {FINDER_SCHEMA_VERSION}",
        f"- Records: {row_count}",
        f"- Created: {utc_now()}",
        "- Automatic route: declared open-access PDF URLs only",
        "- Interactive routes: manual and auditable",
        "- Credentials and sessions: not stored",
        "",
    ]
    (output_dir / "00-download-intake.md").write_text("\n".join(text), encoding="utf-8")


def status_payload(output_dir: Path, source_ledger: str = "", source_queue: str = "") -> dict[str, object]:
    _, rows = read_csv(output_dir / "01-download-ledger.csv")
    _, tasks = read_csv(output_dir / "02-manual-queue.csv")
    return {
        "schema_version": DOWNLOADER_SCHEMA_VERSION,
        "finder_schema_version": FINDER_SCHEMA_VERSION,
        "source_ledger": source_ledger,
        "source_queue": source_queue,
        "updated_at": utc_now(),
        "record_count": len(rows),
        "status_counts": dict(sorted(Counter(row["status"] for row in rows).items())),
        "identity_counts": dict(sorted(Counter(row["identity_status"] for row in rows).items())),
        "manual_task_counts": dict(sorted(Counter(row["status"] for row in tasks).items())),
    }


def write_status(output_dir: Path, source_ledger: str = "", source_queue: str = "") -> None:
    current = output_dir / "03-download-status.json"
    created_at = utc_now()
    if current.exists():
        prior = json.loads(current.read_text(encoding="utf-8"))
        source_ledger = source_ledger or str(prior.get("source_ledger", ""))
        source_queue = source_queue or str(prior.get("source_queue", ""))
        created_at = str(prior.get("created_at", "")) or created_at
    payload = status_payload(output_dir, source_ledger, source_queue)
    payload["created_at"] = created_at
    current.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def run_workspace(
    ledger_path: Path,
    queue_path: Path | None,
    output_dir: Path,
    *,
    min_bytes: int = 1024,
    max_bytes: int = 100 * 1024 * 1024,
    http_get: HttpGet = urllib_get,
    allow_local_urls: bool = False,
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    if min_bytes < 1 or max_bytes < min_bytes:
        raise DownloaderError("size limits must satisfy 1 <= min-bytes <= max-bytes")
    if (output_dir / "01-download-ledger.csv").exists():
        raise DownloaderError(f"download workspace already exists: {output_dir}")
    records = load_finder_ledger(ledger_path)
    finder_queue = load_finder_queue(queue_path)
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "papers").mkdir(exist_ok=True)
    download_rows: list[dict[str, str]] = []
    tasks: list[dict[str, str]] = []

    for record in records:
        row = empty_download_row(record)
        decision = row["finder_decision"]
        if decision == "exclude":
            row["status_reason"] = "Finder excluded this record"
            download_rows.append(row)
            continue
        if decision != "include":
            reason = "Resolve Finder screening before full-text acquisition"
            row.update(status="manual-required", requested_route="screening-review", status_reason=reason)
            tasks.append(manual_task(record, "screening-review", "", reason))
            download_rows.append(row)
            continue

        existing = normalize_space(record.get("fulltext_path", ""))
        if existing:
            candidate = (ledger_path.parent / existing).resolve()
            if not within_directory(candidate, ledger_path.parent):
                row.update(status="failed", status_reason="Finder full-text path escapes its output directory")
                download_rows.append(row)
                continue
            if candidate.is_file():
                try:
                    identity = set_pdf_result(
                        row, candidate.read_bytes(), output_dir, "finder-existing", "", min_bytes, max_bytes
                    )
                    if identity not in {"verified-doi", "verified-title"}:
                        tasks.append(manual_task(record, "identity-check", "", row["status_reason"]))
                    download_rows.append(row)
                    continue
                except (OSError, DownloaderError) as exc:
                    row.update(status="failed", status_reason=f"Finder full text failed validation: {exc}")

        url = normalize_space(record.get("pdf_url", ""))
        if url and is_open_access(row["oa_status"]):
            row.update(
                requested_route="open-access",
                source_url=audit_url(url),
                acquisition_method="oa-download",
                attempted_at=utc_now(),
            )
            try:
                validate_download_url(url, allow_local=allow_local_urls)
                status, headers, data = http_get(
                    url,
                    {
                        "Accept": "application/pdf",
                        "User-Agent": "lithium-battery-research-downloader/1.0 (lawful OA retrieval)",
                    },
                    max_bytes,
                )
                final_url = normalize_space(headers.get("x-final-url", url))
                validate_download_url(final_url, allow_local=allow_local_urls)
                if access_control_response(status, headers, data):
                    reason = "Access-controlled or anti-automation response requires an authorized interactive check"
                    row.update(status="manual-required", status_reason=reason)
                    tasks.append(manual_task(record, "manual-browser", url, reason))
                elif not 200 <= status < 300:
                    reason = f"OA request returned HTTP {status}"
                    row.update(status="failed", status_reason=reason)
                    tasks.append(manual_task(record, "manual-oa-check", url, reason))
                else:
                    identity = set_pdf_result(row, data, output_dir, "oa-download", url, min_bytes, max_bytes)
                    if identity not in {"verified-doi", "verified-title"}:
                        tasks.append(manual_task(record, "identity-check", url, row["status_reason"]))
            except (OSError, DownloaderError, urllib.error.URLError, TimeoutError) as exc:
                reason = f"OA acquisition failed: {exc}"
                row.update(status="failed", status_reason=reason)
                tasks.append(manual_task(record, "manual-oa-check", url, reason))
            download_rows.append(row)
            continue

        queued = finder_queue.get(record["record_id"], {})
        route = queued.get("access_route", "") or "institution-authorized-or-manual"
        task_url = queued.get("pdf_url", "") or url
        reason = queued.get("queue_reason", "") or "No declared lawful OA PDF URL is available"
        if task_url:
            try:
                validate_download_url(task_url, allow_local=allow_local_urls)
            except DownloaderError:
                task_url = ""
        row.update(
            status="manual-required",
            requested_route=route,
            source_url=audit_url(task_url),
            status_reason=reason,
        )
        tasks.append(manual_task(record, route, task_url, reason))
        download_rows.append(row)

    write_intake(output_dir, ledger_path, queue_path, len(records))
    write_csv(output_dir / "01-download-ledger.csv", DOWNLOAD_FIELDS, download_rows)
    write_csv(output_dir / "02-manual-queue.csv", MANUAL_FIELDS, tasks)
    write_status(output_dir, str(ledger_path), str(queue_path or ""))
    return download_rows, tasks


def load_workspace(output_dir: Path) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    _, rows = read_csv(output_dir / "01-download-ledger.csv")
    _, tasks = read_csv(output_dir / "02-manual-queue.csv")
    return rows, tasks


def select_import_row(
    rows: list[dict[str, str]], data: bytes, record_id: str, doi: str, title: str
) -> dict[str, str]:
    hints = [bool(record_id), bool(doi), bool(title)]
    if sum(hints) > 1:
        raise DownloaderError("use only one mapping hint: --record-id, --doi, or --title")
    if record_id:
        matches = [row for row in rows if row["record_id"] == record_id]
    elif doi:
        normalized = normalize_doi(doi)
        if not normalized:
            raise DownloaderError("--doi is not a valid DOI")
        matches = [row for row in rows if normalize_doi(row["doi"]) == normalized]
    elif title:
        normalized = normalize_title(title)
        matches = [row for row in rows if normalize_title(row["title"]) == normalized]
    else:
        matches = [
            row for row in rows if identity_status(data, row) in {"verified-doi", "verified-title"}
        ]
    if len(matches) != 1:
        raise DownloaderError(f"manual PDF mapping must identify exactly one record; matched {len(matches)}")
    if matches[0]["finder_decision"] != "include":
        raise DownloaderError("manual PDF can only be mapped to a Finder include record")
    return matches[0]


def import_pdf(
    output_dir: Path,
    pdf_path: Path,
    *,
    record_id: str = "",
    doi: str = "",
    title: str = "",
    min_bytes: int = 1024,
    max_bytes: int = 100 * 1024 * 1024,
    replace: bool = False,
) -> dict[str, str]:
    if min_bytes < 1 or max_bytes < min_bytes:
        raise DownloaderError("size limits must satisfy 1 <= min-bytes <= max-bytes")
    if not pdf_path.is_file():
        raise DownloaderError(f"PDF file not found: {pdf_path}")
    data = pdf_path.read_bytes()
    rows, tasks = load_workspace(output_dir)
    row = select_import_row(rows, data, record_id, doi, title)
    target = output_dir / "papers" / safe_filename(row["record_id"])
    if target.exists() and hashlib.sha256(target.read_bytes()).digest() != hashlib.sha256(data).digest() and not replace:
        raise DownloaderError(f"a different file already exists for {row['record_id']}; use --replace to replace it")
    identity = set_pdf_result(row, data, output_dir, "manual-import", "", min_bytes, max_bytes)
    for task in tasks:
        if task["record_id"] == row["record_id"]:
            task["status"] = "imported" if identity in {"verified-doi", "verified-title"} else "needs-human-review"
    write_csv(output_dir / "01-download-ledger.csv", DOWNLOAD_FIELDS, rows)
    write_csv(output_dir / "02-manual-queue.csv", MANUAL_FIELDS, tasks)
    write_status(output_dir)
    return row


def validate_workspace(output_dir: Path) -> list[str]:
    issues: list[str] = []
    for name in REQUIRED_OUTPUTS:
        if not (output_dir / name).exists():
            issues.append(f"missing output: {name}")
    if issues:
        return issues
    download_fields, rows = read_csv(output_dir / "01-download-ledger.csv")
    manual_fields, tasks = read_csv(output_dir / "02-manual-queue.csv")
    if tuple(download_fields) != DOWNLOAD_FIELDS:
        issues.append("download ledger fields do not match the 1.0 contract")
    if tuple(manual_fields) != MANUAL_FIELDS:
        issues.append("manual queue fields do not match the 1.0 contract")
    task_records = {task["record_id"] for task in tasks if task["status"] in {"pending", "needs-human-review"}}
    seen: set[str] = set()
    for index, row in enumerate(rows, start=2):
        prefix = f"download ledger row {index}"
        if row["schema_version"] != DOWNLOADER_SCHEMA_VERSION:
            issues.append(f"{prefix}: unsupported schema_version")
        if not row["record_id"] or row["record_id"] in seen:
            issues.append(f"{prefix}: missing or duplicate record_id")
        seen.add(row["record_id"])
        if row["status"] not in DOWNLOAD_STATUSES:
            issues.append(f"{prefix}: unsupported status {row['status']!r}")
        if row["identity_status"] not in IDENTITY_STATUSES:
            issues.append(f"{prefix}: unsupported identity_status {row['identity_status']!r}")
        if row["source_url"] and audit_url(row["source_url"]) != row["source_url"]:
            issues.append(f"{prefix}: source_url contains credentials or transient URL parameters")
        if row["status"] == "acquired" and row["identity_status"] not in {"verified-doi", "verified-title"}:
            issues.append(f"{prefix}: acquired file lacks verified identity")
        if row["status"] in {"manual-required", "needs-human-review"} and row["record_id"] not in task_records:
            issues.append(f"{prefix}: unresolved record lacks an open manual task")
        if row["file_path"]:
            path = output_dir / row["file_path"]
            if not within_directory(path, output_dir / "papers") or not path.is_file():
                issues.append(f"{prefix}: file_path is missing or outside papers")
                continue
            data = path.read_bytes()
            if not data.startswith(b"%PDF-"):
                issues.append(f"{prefix}: saved file lacks PDF signature")
            if row["file_size"] != str(len(data)):
                issues.append(f"{prefix}: file_size does not match saved file")
            if row["sha256"] != hashlib.sha256(data).hexdigest():
                issues.append(f"{prefix}: sha256 does not match saved file")
    for index, task in enumerate(tasks, start=2):
        if task["schema_version"] != DOWNLOADER_SCHEMA_VERSION:
            issues.append(f"manual queue row {index}: unsupported schema_version")
        if task["status"] not in MANUAL_STATUSES:
            issues.append(f"manual queue row {index}: unsupported status {task['status']!r}")
        if task["url"]:
            try:
                parsed = urllib.parse.urlsplit(task["url"])
                if parsed.username or parsed.password:
                    raise DownloaderError("embedded credentials")
            except ValueError:
                issues.append(f"manual queue row {index}: malformed URL")
    try:
        status = json.loads((output_dir / "03-download-status.json").read_text(encoding="utf-8"))
        expected = status_payload(output_dir, str(status.get("source_ledger", "")), str(status.get("source_queue", "")))
        for key in ("record_count", "status_counts", "identity_counts", "manual_task_counts"):
            if status.get(key) != expected.get(key):
                issues.append(f"download status has stale {key}")
    except (OSError, json.JSONDecodeError) as exc:
        issues.append(f"download status is invalid: {exc}")
    return issues


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    run = subparsers.add_parser("run", help="create a download workspace from Finder schema v2")
    run.add_argument("--finder-dir", type=Path)
    run.add_argument("--ledger", type=Path)
    run.add_argument("--download-queue", type=Path)
    run.add_argument("--output-dir", type=Path, required=True)
    run.add_argument("--min-bytes", type=int, default=1024)
    run.add_argument("--max-bytes", type=int, default=100 * 1024 * 1024)
    run.add_argument("--allow-local-urls", action="store_true", help=argparse.SUPPRESS)

    import_command = subparsers.add_parser("import-pdf", help="import and map a researcher-supplied PDF")
    import_command.add_argument("--output-dir", type=Path, required=True)
    import_command.add_argument("--pdf", type=Path, required=True)
    import_command.add_argument("--record-id", default="")
    import_command.add_argument("--doi", default="")
    import_command.add_argument("--title", default="")
    import_command.add_argument("--min-bytes", type=int, default=1024)
    import_command.add_argument("--max-bytes", type=int, default=100 * 1024 * 1024)
    import_command.add_argument("--replace", action="store_true")

    validate = subparsers.add_parser("validate", help="validate a download workspace")
    validate.add_argument("--output-dir", type=Path, required=True)
    return parser


def resolve_inputs(args: argparse.Namespace) -> tuple[Path, Path | None]:
    if bool(args.finder_dir) == bool(args.ledger):
        raise DownloaderError("provide exactly one of --finder-dir or --ledger")
    if args.finder_dir:
        ledger = args.finder_dir / "02-paper-ledger.csv"
        queue = args.download_queue or args.finder_dir / "03-download-queue.csv"
        return ledger, queue if queue.exists() else None
    return args.ledger, args.download_queue


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            if args.min_bytes < 1 or args.max_bytes < args.min_bytes:
                raise DownloaderError("size limits must satisfy 1 <= min-bytes <= max-bytes")
            ledger, queue = resolve_inputs(args)
            rows, tasks = run_workspace(
                ledger,
                queue,
                args.output_dir,
                min_bytes=args.min_bytes,
                max_bytes=args.max_bytes,
                allow_local_urls=args.allow_local_urls,
            )
            counts = Counter(row["status"] for row in rows)
            print(f"download workspace: {args.output_dir}")
            print(f"records={len(rows)} acquired={counts['acquired']} manual={len(tasks)}")
            return 0
        if args.command == "import-pdf":
            row = import_pdf(
                args.output_dir,
                args.pdf,
                record_id=args.record_id,
                doi=args.doi,
                title=args.title,
                min_bytes=args.min_bytes,
                max_bytes=args.max_bytes,
                replace=args.replace,
            )
            print(f"{row['record_id']}: {row['status']} ({row['identity_status']})")
            return 0
        issues = validate_workspace(args.output_dir)
        if issues:
            for issue in issues:
                print(f"ERROR: {issue}", file=sys.stderr)
            return 1
        print(f"valid downloader workspace: {args.output_dir}")
        return 0
    except DownloaderError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
