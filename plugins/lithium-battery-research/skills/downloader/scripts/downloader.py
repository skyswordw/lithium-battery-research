#!/usr/bin/env python3
"""Acquire and validate lawful full-text PDFs from Finder schema v2 outputs."""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import html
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
from html.parser import HTMLParser
from pathlib import Path
from typing import Callable, Iterable, Mapping


PLUGIN_ROOT = Path(__file__).resolve().parents[3]
if str(PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(PLUGIN_ROOT))
from shared.workflow_consent import ConsentError, validate_consent  # noqa: E402


FINDER_SCHEMA_VERSION = "2.0"
DOWNLOADER_SCHEMA_VERSION = "1.1"
LEGACY_DOWNLOADER_SCHEMA_VERSION = "1.0"
DOWNLOAD_FIELDS = (
    "schema_version",
    "record_id",
    "title",
    "doi",
    "journal",
    "finder_decision",
    "oa_status",
    "access_status",
    "http_status",
    "content_type",
    "reason_code",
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
LEGACY_DOWNLOAD_FIELDS = tuple(
    field for field in DOWNLOAD_FIELDS
    if field not in {"access_status", "http_status", "content_type", "reason_code"}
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
ACCESS_MODES = {"oa-only", "institution-network-direct"}
ACCESS_STATUSES = {
    "open-access",
    "institution-network-direct",
    "interactive-login-required",
    "access-challenge",
    "not-entitled-or-unknown",
    "failed",
    "not-attempted",
}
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
LOGIN_MARKERS = (b"sign in", b"log in", b"login", b"institutional access", b"shibboleth")
CHALLENGE_MARKERS = (
    b"captcha",
    b"access denied",
    b"enable javascript",
    b"verify you are human",
    b"unusual traffic",
    b"robot check",
    b"cloudflare",
    b"challenge-platform",
)
SENSITIVE_QUERY_KEYS = {
    "access_token",
    "api_key",
    "apikey",
    "auth",
    "authorization",
    "credential",
    "code",
    "id_token",
    "jwt",
    "key",
    "password",
    "samlresponse",
    "session",
    "sessionid",
    "signature",
    "sig",
    "state",
    "ticket",
    "token",
}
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


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def canonical_sha256(value: Mapping[str, object]) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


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
    for key, _ in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True):
        normalized_key = key.casefold()
        if (
            normalized_key in SENSITIVE_QUERY_KEYS
            or normalized_key.startswith("x-amz-")
            or "token" in normalized_key
            or "credential" in normalized_key
            or "signature" in normalized_key
        ):
            raise DownloaderError("full-text URL must not contain credentials or authentication parameters")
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


class SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Reject credential-bearing or non-public redirect targets before following them."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        if _ieee_url(req.full_url) is not None and not ieee_redirect_is_bound(req.full_url, newurl):
            raise DownloaderError("IEEE redirect changed the trusted host or article number")
        validate_download_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def urllib_get(url: str, headers: Mapping[str, str], max_bytes: int) -> tuple[int, Mapping[str, str], bytes]:
    validate_download_url(url)
    request = urllib.request.Request(url, headers=dict(headers))
    # Ignore ambient proxy settings so a task cannot inherit proxy credentials
    # or silently use a different access boundary than the confirmed network.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), SafeRedirectHandler())
    try:
        with opener.open(request, timeout=30) as response:
            data = response.read(max_bytes + 1)
            response_headers = {key.casefold(): value for key, value in response.headers.items()}
            response_headers["x-final-url"] = response.geturl()
            return response.status, response_headers, data
    except urllib.error.HTTPError as exc:
        data = exc.read(min(max_bytes + 1, 1024 * 1024))
        response_headers = {key.casefold(): value for key, value in exc.headers.items()}
        response_headers["x-final-url"] = exc.geturl()
        return exc.code, response_headers, data


def search_blob(data: bytes, *, stream_limit: int | None = None) -> bytes:
    parts = [data.lower()]
    streams = STREAM_RE.findall(data)
    if stream_limit is not None:
        streams = streams[:stream_limit]
    for stream in streams:
        try:
            parts.append(zlib.decompress(stream).lower())
        except zlib.error:
            continue
    return b"\n".join(parts)


def title_matches(blob: bytes, record: Mapping[str, str]) -> bool:
    title_tokens = [
        token
        for token in re.findall(r"[a-z0-9]+", normalize_space(record.get("title", "")).casefold())
        if len(token) >= 5
    ][:10]
    if not title_tokens:
        return False
    normalized_blob = re.sub(rb"[^a-z0-9]+", b" ", blob)
    hits = sum(
        re.search(rb"\b" + re.escape(token.encode()) + rb"\b", normalized_blob) is not None
        for token in title_tokens
    )
    required = min(len(title_tokens), max(2, (len(title_tokens) * 3 + 4) // 5))
    return hits >= required


def identity_status(data: bytes, record: Mapping[str, str]) -> str:
    blob = search_blob(data)
    front_blob = search_blob(data[:750_000], stream_limit=8)
    expected_doi = normalize_doi(record.get("doi", ""))
    found_dois = {normalize_doi(match.decode("latin-1", errors="ignore")) for match in DOI_RE.findall(blob)}
    found_dois.discard("")
    front_dois = {
        normalize_doi(match.decode("latin-1", errors="ignore"))
        for match in DOI_RE.findall(front_blob)
    }
    front_dois.discard("")
    title_verified = title_matches(front_blob, record)
    other_dois = found_dois - ({expected_doi} if expected_doi else set())
    if expected_doi and expected_doi in front_dois:
        if not other_dois or title_verified:
            return "verified-doi"
        return "conflict-doi"
    if expected_doi and found_dois and expected_doi not in found_dois:
        return "conflict-doi"
    if expected_doi and expected_doi in found_dois and other_dois and not title_verified:
        return "conflict-doi"
    if title_verified:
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


def normalized_content_type(headers: Mapping[str, str]) -> str:
    return normalize_space(headers.get("content-type", "")).split(";", 1)[0].casefold()


def classify_response(
    status: int, headers: Mapping[str, str], data: bytes
) -> tuple[str, str]:
    """Classify a terminal HTTP response without inferring subscription status."""

    content_type = normalized_content_type(headers)
    sample = data[:200_000].lower()
    if status in {202, 403, 407, 429} or any(marker in sample for marker in CHALLENGE_MARKERS):
        return "access-challenge", "access-challenge"
    if status == 401 or ("html" in content_type and any(marker in sample for marker in LOGIN_MARKERS)):
        return "interactive-login-required", "interactive-login-required"
    if status >= 500:
        return "failed", "publisher-server-error"
    if status in {404, 410}:
        return "not-entitled-or-unknown", "resource-not-found-or-unknown"
    if not 200 <= status < 300:
        return "failed", "http-request-failed"
    if content_type == "application/pdf" and data.startswith(b"%PDF-"):
        return "not-attempted", "pdf-candidate"
    if data.startswith(b"%PDF-") and content_type != "application/pdf":
        return "failed", "invalid-pdf-content-type"
    if "html" in content_type or data.lstrip().startswith((b"<!doctype html", b"<html")):
        return "not-entitled-or-unknown", "non-pdf-response"
    if content_type == "application/pdf" or data.startswith(b"%PDF-"):
        return "failed", "invalid-pdf-response"
    return "not-entitled-or-unknown", "non-pdf-response"


def discover_pdf_urls(page_url: str, data: bytes) -> list[str]:
    """Extract standard, public PDF links from publisher metadata or markup."""

    text = html.unescape(data[:4_000_000].decode("utf-8", errors="ignore"))
    text = text.replace(r"\/", "/")
    patterns = (
        r"<meta[^>]+(?:name|property)=[\"']citation_pdf_url[\"'][^>]+content=[\"']([^\"']+)",
        r"<meta[^>]+content=[\"']([^\"']+)[\"'][^>]+(?:name|property)=[\"']citation_pdf_url[\"']",
        r"(?:href|src)=[\"']([^\"']+(?:\.pdf(?:\?[^\"']*)?|/pdf(?:\?[^\"']*)?))[\"']",
        r"[\"'](https?://[^\"']+(?:\.pdf(?:\?[^\"']*)?|/pdf(?:\?[^\"']*)?))[\"']",
    )
    candidates: list[str] = []
    for pattern in patterns:
        for match in re.findall(pattern, text, flags=re.I):
            url = urllib.parse.urljoin(page_url, match.strip())
            if url not in candidates:
                candidates.append(url)
    return candidates


IEEE_HOST = "ieeexplore.ieee.org"
IEEE_CONTAINER_PATH = "/stamp/stamp.jsp"
IEEE_PDF_PATH = "/stampPDF/getPDF.jsp"


def _ieee_url(url: str) -> urllib.parse.SplitResult | None:
    try:
        parsed = urllib.parse.urlsplit(url)
        port = parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme.casefold() != "https"
        or (parsed.hostname or "").casefold() != IEEE_HOST
        or port not in {None, 443}
        or parsed.username is not None
        or parsed.password is not None
        or parsed.fragment
    ):
        return None
    return parsed


def _single_ieee_arnumber(parsed: urllib.parse.SplitResult) -> str:
    pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    if any(key.casefold() not in {"arnumber", "tp"} for key, _ in pairs):
        return ""
    article_numbers = [value for key, value in pairs if key.casefold() == "arnumber"]
    tp_values = [value for key, value in pairs if key.casefold() == "tp"]
    if len(article_numbers) != 1 or len(tp_values) > 1 or any(tp_values):
        return ""
    return article_numbers[0] if re.fullmatch(r"\d{5,12}", article_numbers[0]) else ""


def ieee_article_number(url: str) -> str:
    parsed = _ieee_url(url)
    if parsed is None:
        return ""
    article_match = re.fullmatch(r"/document/(\d{5,12})/?", parsed.path, re.I)
    if article_match:
        return article_match.group(1) if not parsed.query else ""
    if parsed.path in {IEEE_CONTAINER_PATH, IEEE_PDF_PATH}:
        return _single_ieee_arnumber(parsed)
    return ""


def ieee_container_article_number(url: str) -> str:
    parsed = _ieee_url(url)
    if parsed is None or parsed.path != IEEE_CONTAINER_PATH:
        return ""
    return _single_ieee_arnumber(parsed)


def ieee_redirect_is_bound(request_url: str, final_url: str) -> bool:
    """Require an IEEE redirect to retain the trusted host and article number."""

    if _ieee_url(request_url) is None:
        return True
    requested_article_number = ieee_article_number(request_url)
    return bool(
        requested_article_number
        and ieee_article_number(final_url) == requested_article_number
    )


def ieee_pdf_url(url: str, _data: bytes = b"") -> str:
    """Return IEEE's public PDF container endpoint for an article record."""

    article_number = ieee_article_number(url)
    if not article_number:
        return ""
    return f"https://{IEEE_HOST}{IEEE_CONTAINER_PATH}?tp=&arnumber={article_number}"


class _IeeeStampParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[str] = []

    def handle_starttag(self, _tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for name, value in attrs:
            if name.casefold() in {"href", "src"} and value:
                self.links.append(value)


def ieee_embedded_pdf_urls(page_url: str, data: bytes) -> list[str]:
    """Extract same-article IEEE PDF URLs from a standard stamp container."""

    expected_article_number = ieee_container_article_number(page_url)
    if not expected_article_number:
        return []

    parser = _IeeeStampParser()
    parser.feed(data[:2_000_000].decode("utf-8", errors="ignore").replace(r"\/", "/"))
    candidates: list[str] = []
    for link in parser.links:
        candidate = urllib.parse.urljoin(page_url, link.strip())
        parsed = _ieee_url(candidate)
        if parsed is None or parsed.path != IEEE_PDF_PATH:
            continue
        if _single_ieee_arnumber(parsed) != expected_article_number:
            continue
        canonical = f"https://{IEEE_HOST}{IEEE_PDF_PATH}?tp=&arnumber={expected_article_number}"
        if canonical not in candidates:
            candidates.append(canonical)
    return candidates


def public_headers(accept: str) -> dict[str, str]:
    return {
        "Accept": accept,
        "User-Agent": "lithium-battery-research-downloader/1.1 (lawful no-credential retrieval)",
    }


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
        "access_status": "not-attempted",
        "http_status": "",
        "content_type": "",
        "reason_code": "not-attempted",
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
    min_bytes: int, max_bytes: int, *, http_status: int | str = "",
    content_type: str = "application/pdf",
) -> str:
    validation, identity = validate_pdf(data, row, min_bytes, max_bytes)
    target = output_dir / "papers" / safe_filename(row["record_id"])
    row.update(
        requested_route=(
            "open-access" if method == "oa-download" else
            "institution-network-direct" if method == "institution-network-direct" else
            "researcher-supplied"
        ),
        access_status=(
            "open-access" if method == "oa-download" else
            "institution-network-direct" if method == "institution-network-direct" else
            row.get("access_status", "not-attempted")
        ),
        http_status=str(http_status),
        content_type=content_type,
        reason_code=(
            "acquired-open-access" if method == "oa-download" else
            "acquired-institution-network-direct" if method == "institution-network-direct" else
            "researcher-supplied-pdf"
        ),
        source_url=audit_url(source_url),
        acquisition_method=method,
        validation_status=validation,
        identity_status=identity,
        file_size=str(len(data)),
        sha256=hashlib.sha256(data).hexdigest(),
        attempted_at=utc_now(),
    )
    if identity in {"verified-doi", "verified-title"}:
        copy_pdf(data, target)
        row.update(
            file_path=str(target.relative_to(output_dir)),
            status="acquired",
            status_reason="PDF and paper identity validated",
        )
    elif identity == "conflict-doi":
        row.update(
            file_path="", status="needs-human-review", reason_code="identity-conflict",
            status_reason="PDF contains a different DOI",
        )
    else:
        row.update(
            file_path="", status="needs-human-review", reason_code="identity-unclear",
            status_reason="PDF identity could not be confirmed from DOI or title",
        )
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
        "- Automatic routes: declared OA PDFs after authorization; optional no-credential institution-network probe",
        "- Institution-network probes: require one task-local authorization",
        "- Interactive login and access challenges: manual and auditable",
        "- Credentials and sessions: not stored",
        "",
    ]
    (output_dir / "00-download-intake.md").write_text("\n".join(text), encoding="utf-8")


def status_payload(output_dir: Path, source_ledger: str = "", source_queue: str = "") -> dict[str, object]:
    _, rows = read_csv(output_dir / "01-download-ledger.csv")
    _, tasks = read_csv(output_dir / "02-manual-queue.csv")
    payload: dict[str, object] = {}
    current = output_dir / "03-download-status.json"
    if current.is_file():
        try:
            payload = json.loads(current.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            payload = {}
    payload.update({
        "schema_version": DOWNLOADER_SCHEMA_VERSION,
        "finder_schema_version": FINDER_SCHEMA_VERSION,
        "source_ledger": source_ledger,
        "source_queue": source_queue,
        "updated_at": utc_now(),
        "record_count": len(rows),
        "status_counts": dict(sorted(Counter(row["status"] for row in rows).items())),
        "identity_counts": dict(sorted(Counter(row["identity_status"] for row in rows).items())),
        "access_counts": dict(sorted(Counter(row.get("access_status", "not-attempted") for row in rows).items())),
        "manual_task_counts": dict(sorted(Counter(row["status"] for row in tasks).items())),
    })
    return payload


def write_status(
    output_dir: Path, source_ledger: str = "", source_queue: str = "",
    updates: Mapping[str, object] | None = None,
) -> None:
    current = output_dir / "03-download-status.json"
    created_at = utc_now()
    if current.exists():
        prior = json.loads(current.read_text(encoding="utf-8"))
        source_ledger = source_ledger or str(prior.get("source_ledger", ""))
        source_queue = source_queue or str(prior.get("source_queue", ""))
        created_at = str(prior.get("created_at", "")) or created_at
    payload = status_payload(output_dir, source_ledger, source_queue)
    payload["created_at"] = created_at
    if updates:
        payload.update(updates)
    current.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def validate_workflow_consent(path: Path, ledger_path: Path) -> dict[str, object]:
    try:
        consent = validate_consent(ledger_path.parent, "downloader", path)
    except ConsentError as exc:
        raise DownloaderError(f"Finder workflow consent is invalid: {exc}") from exc
    return consent


def workspace_basis(output_dir: Path, status: Mapping[str, object]) -> str:
    source_ledger = Path(str(status.get("source_ledger", "")))
    source_queue_text = str(status.get("source_queue", ""))
    consent_path = Path(str(status.get("workflow_consent", "")))
    if not source_ledger.is_file() or file_sha256(source_ledger) != status.get("source_ledger_sha256"):
        raise DownloaderError("Finder ledger changed after Downloader planning")
    if source_queue_text:
        source_queue = Path(source_queue_text)
        if not source_queue.is_file() or file_sha256(source_queue) != status.get("source_queue_sha256"):
            raise DownloaderError("Finder download queue changed after Downloader planning")
    if str(consent_path) and str(consent_path) != ".":
        if not consent_path.is_file() or file_sha256(consent_path) != status.get("workflow_consent_sha256"):
            raise DownloaderError("Finder workflow consent changed after Downloader planning")
        validate_workflow_consent(consent_path, source_ledger)
    components = {
        "source_ledger_sha256": status.get("source_ledger_sha256", ""),
        "source_queue_sha256": status.get("source_queue_sha256", ""),
        "workflow_consent_sha256": status.get("workflow_consent_sha256", ""),
        "download_ledger_sha256": file_sha256(output_dir / "01-download-ledger.csv"),
        "manual_queue_sha256": file_sha256(output_dir / "02-manual-queue.csv"),
    }
    return canonical_sha256(components)


def plan_workspace(
    ledger_path: Path,
    queue_path: Path | None,
    output_dir: Path,
    *,
    workflow_consent_path: Path | None = None,
    require_consent: bool = True,
    allow_local_urls: bool = False,
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    if (output_dir / "01-download-ledger.csv").exists():
        raise DownloaderError(f"download workspace already exists: {output_dir}")
    records = load_finder_ledger(ledger_path)
    finder_queue = load_finder_queue(queue_path)
    consent: dict[str, object] = {}
    if require_consent:
        if workflow_consent_path is None:
            raise DownloaderError("Finder workflow consent is required before planning Downloader")
        consent = validate_workflow_consent(workflow_consent_path, ledger_path)
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "papers").mkdir(exist_ok=True)
    download_rows: list[dict[str, str]] = []
    tasks: list[dict[str, str]] = []

    for record in records:
        row = empty_download_row(record)
        decision = row["finder_decision"]
        if decision == "exclude":
            row.update(reason_code="finder-excluded", status_reason="Finder excluded this record")
            download_rows.append(row)
            continue
        if decision != "include":
            reason = "Resolve Finder screening before full-text acquisition"
            row.update(
                status="manual-required", requested_route="screening-review",
                reason_code="finder-review-required", status_reason=reason,
            )
            tasks.append(manual_task(record, "screening-review", "", reason))
            download_rows.append(row)
            continue

        url = normalize_space(record.get("pdf_url", ""))
        if url and is_open_access(row["oa_status"]):
            row.update(
                requested_route="open-access",
                source_url=audit_url(url),
                reason_code="planned-open-access",
                status="not-eligible",
                status_reason="OA retrieval is planned and requires task authorization",
            )
            download_rows.append(row)
            continue

        queued = finder_queue.get(record["record_id"], {})
        route = "institution-network-direct"
        task_url = queued.get("pdf_url", "") or url
        if not task_url and normalize_doi(record.get("doi", "")):
            task_url = "https://doi.org/" + normalize_doi(record["doi"])
        if task_url:
            try:
                validate_download_url(task_url, allow_local=allow_local_urls)
            except DownloaderError:
                task_url = ""
        row.update(
            status="not-eligible",
            requested_route=route,
            source_url=audit_url(task_url),
            reason_code="planned-institution-network",
            status_reason="Institution-network direct retrieval is available after task authorization",
        )
        download_rows.append(row)

    write_intake(output_dir, ledger_path, queue_path, len(records))
    write_csv(output_dir / "01-download-ledger.csv", DOWNLOAD_FIELDS, download_rows)
    write_csv(output_dir / "02-manual-queue.csv", MANUAL_FIELDS, tasks)
    updates: dict[str, object] = {
        "lifecycle_state": "planned",
        "completion_state": "incomplete",
        "source_ledger_sha256": file_sha256(ledger_path),
        "source_queue_sha256": file_sha256(queue_path) if queue_path and queue_path.is_file() else "",
        "workflow_consent": str(workflow_consent_path or ""),
        "workflow_consent_sha256": file_sha256(workflow_consent_path) if workflow_consent_path else "",
        "protocol_id": consent.get("protocol_id", ""),
        "protocol_sha256": consent.get("protocol_sha256", ""),
        "authorization": None,
    }
    write_status(output_dir, str(ledger_path), str(queue_path or ""), updates)
    return download_rows, tasks


def authorize_workspace(output_dir: Path, access_mode: str) -> dict[str, object]:
    if access_mode not in ACCESS_MODES:
        raise DownloaderError(f"unsupported access mode: {access_mode}")
    status_path = output_dir / "03-download-status.json"
    if not status_path.is_file():
        raise DownloaderError("download workspace must be planned before authorization")
    status = json.loads(status_path.read_text(encoding="utf-8"))
    if status.get("schema_version") != DOWNLOADER_SCHEMA_VERSION:
        raise DownloaderError("only Downloader 1.1 workspaces support task authorization")
    basis = workspace_basis(output_dir, status)
    authorization = {
        "access_mode": access_mode,
        "authorized_at": utc_now(),
        "basis_sha256": basis,
    }
    authorization["authorization_sha256"] = canonical_sha256(authorization)
    write_status(
        output_dir,
        updates={"authorization": authorization, "lifecycle_state": "authorized"},
    )
    return authorization


def append_manual_task(
    tasks: list[dict[str, str]], record: Mapping[str, str], route: str, url: str, reason: str
) -> None:
    candidate = manual_task(record, route, url, reason)
    if not any(task["task_id"] == candidate["task_id"] and task["status"] == "pending" for task in tasks):
        tasks.append(candidate)


def apply_terminal_failure(
    row: dict[str, str], tasks: list[dict[str, str]], record: Mapping[str, str],
    access_status: str, reason_code: str, source_url: str,
) -> None:
    messages = {
        "interactive-login-required": "An authorized interactive login is required",
        "access-challenge": "Publisher access challenge requires manual review; no bypass was attempted",
        "not-entitled-or-unknown": "No no-credential PDF was obtained; institutional entitlement remains unknown",
        "failed": "The no-credential retrieval attempt failed",
    }
    reason = messages[access_status]
    row.update(
        access_status=access_status,
        reason_code=reason_code,
        status="manual-required" if access_status != "failed" else "failed",
        status_reason=reason,
        source_url=audit_url(source_url),
    )
    append_manual_task(tasks, record, access_status, source_url, reason)


def acquire_from_urls(
    row: dict[str, str], record: Mapping[str, str], initial_urls: Iterable[str],
    output_dir: Path, method: str, tasks: list[dict[str, str]], *,
    min_bytes: int, max_bytes: int, http_get: HttpGet, allow_local_urls: bool,
) -> None:
    pending: list[str] = []
    for initial_url in initial_urls:
        url = normalize_space(initial_url)
        if not url:
            continue
        standard_ieee_url = ieee_pdf_url(url)
        if standard_ieee_url and standard_ieee_url not in pending:
            pending.append(standard_ieee_url)
        if url not in pending:
            pending.append(url)
    seen: set[str] = set()
    failures: list[tuple[int, str, str, str]] = []
    priority = {
        "not-entitled-or-unknown": 1,
        "failed": 2,
        "interactive-login-required": 3,
        "access-challenge": 4,
    }

    while pending and len(seen) < 8:
        url = pending.pop(0)
        if url in seen:
            continue
        seen.add(url)
        row.update(source_url=audit_url(url), acquisition_method=method, attempted_at=utc_now())
        try:
            validate_download_url(url, allow_local=allow_local_urls)
            status, headers, data = http_get(
                url,
                public_headers("application/pdf,text/html;q=0.9"),
                max_bytes,
            )
            final_url = normalize_space(headers.get("x-final-url", url)) or url
            validate_download_url(final_url, allow_local=allow_local_urls)
            content_type = normalized_content_type(headers)
            row.update(http_status=str(status), content_type=content_type, source_url=audit_url(final_url))
        except (OSError, DownloaderError, urllib.error.URLError, TimeoutError):
            failures.append((priority["failed"], "failed", "network-or-url-safety-failure", url))
            continue

        requested_is_ieee = _ieee_url(url) is not None
        final_is_ieee = _ieee_url(final_url) is not None
        if requested_is_ieee and not ieee_redirect_is_bound(url, final_url):
            failures.append((priority["failed"], "failed", "publisher-route-mismatch", url))
            break

        classification, reason_code = classify_response(status, headers, data)
        if 200 <= status < 300 and content_type == "application/pdf" and data.startswith(b"%PDF-"):
            try:
                identity = set_pdf_result(
                    row, data, output_dir, method, final_url, min_bytes, max_bytes,
                    http_status=status, content_type=content_type or "application/pdf",
                )
                if identity not in {"verified-doi", "verified-title"}:
                    append_manual_task(tasks, record, "identity-check", final_url, row["status_reason"])
                return
            except DownloaderError:
                failures.append((priority["failed"], "failed", "invalid-pdf-response", final_url))
                continue

        discovered: list[str] = []
        if 200 <= status < 300 and ("html" in content_type or data.lstrip().startswith(b"<")):
            if requested_is_ieee or final_is_ieee:
                discovered.extend(ieee_embedded_pdf_urls(final_url, data))
            else:
                discovered.extend(discover_pdf_urls(final_url, data))
        ieee_url = ieee_pdf_url(final_url, data)
        if ieee_url and ieee_url not in seen:
            discovered.append(ieee_url)
        for candidate in reversed(discovered):
            if candidate not in seen and candidate not in pending:
                pending.insert(0, candidate)

        safe_failure_url = url if classification in {
            "access-challenge", "interactive-login-required"
        } else final_url
        failures.append((priority[classification], classification, reason_code, safe_failure_url))
        # A standard publisher route may be queued before a request, but once a
        # response is an access gate no further candidate is explored.
        if classification in {"access-challenge", "interactive-login-required"}:
            break

    if failures:
        _, access_status, reason_code, url = max(failures, key=lambda item: item[0])
    else:
        access_status, reason_code, url = "not-entitled-or-unknown", "no-public-pdf-candidate", ""
    apply_terminal_failure(row, tasks, record, access_status, reason_code, url)


def execute_workspace(
    output_dir: Path,
    *,
    min_bytes: int = 1024,
    max_bytes: int = 100 * 1024 * 1024,
    http_get: HttpGet = urllib_get,
    allow_local_urls: bool = False,
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    if min_bytes < 1 or max_bytes < min_bytes:
        raise DownloaderError("size limits must satisfy 1 <= min-bytes <= max-bytes")
    status_path = output_dir / "03-download-status.json"
    if not status_path.is_file():
        raise DownloaderError("download workspace must be planned and authorized before run")
    status = json.loads(status_path.read_text(encoding="utf-8"))
    authorization = status.get("authorization")
    if not isinstance(authorization, dict) or authorization.get("access_mode") not in ACCESS_MODES:
        raise DownloaderError("download workspace requires task authorization before run")
    signed_authorization = dict(authorization)
    supplied_authorization_hash = signed_authorization.pop("authorization_sha256", "")
    if supplied_authorization_hash != canonical_sha256(signed_authorization):
        raise DownloaderError("download task authorization is invalid")
    basis = workspace_basis(output_dir, status)
    if authorization.get("basis_sha256") != basis:
        raise DownloaderError("download authorization is stale because workspace inputs changed")
    access_mode = str(authorization["access_mode"])

    ledger_path = Path(str(status["source_ledger"]))
    queue_text = str(status.get("source_queue", ""))
    queue_path = Path(queue_text) if queue_text else None
    records = load_finder_ledger(ledger_path)
    record_map = {record["record_id"]: record for record in records}
    finder_queue = load_finder_queue(queue_path)
    rows, tasks = load_workspace(output_dir)

    for row in rows:
        record = record_map.get(row["record_id"])
        if record is None:
            raise DownloaderError(f"planned record is absent from Finder ledger: {row['record_id']}")
        if row["finder_decision"] != "include":
            continue

        existing = normalize_space(record.get("fulltext_path", ""))
        if existing:
            candidate = (ledger_path.parent / existing).resolve()
            if not within_directory(candidate, ledger_path.parent):
                apply_terminal_failure(row, tasks, record, "failed", "unsafe-finder-fulltext-path", "")
                continue
            if candidate.is_file():
                try:
                    identity = set_pdf_result(
                        row, candidate.read_bytes(), output_dir, "finder-existing", "", min_bytes, max_bytes
                    )
                    if identity not in {"verified-doi", "verified-title"}:
                        append_manual_task(tasks, record, "identity-check", "", row["status_reason"])
                    continue
                except (OSError, DownloaderError):
                    apply_terminal_failure(row, tasks, record, "failed", "invalid-finder-fulltext", "")
                    continue

        pdf_url = normalize_space(record.get("pdf_url", ""))
        if pdf_url and is_open_access(row["oa_status"]):
            acquire_from_urls(
                row, record, [pdf_url], output_dir, "oa-download", tasks,
                min_bytes=min_bytes, max_bytes=max_bytes, http_get=http_get,
                allow_local_urls=allow_local_urls,
            )
            continue

        queued = finder_queue.get(row["record_id"], {})
        article_url = normalize_space(queued.get("pdf_url", "")) or pdf_url
        doi_url = "https://doi.org/" + row["doi"] if row["doi"] else ""
        if access_mode == "institution-network-direct":
            acquire_from_urls(
                row, record, [article_url, doi_url], output_dir, "institution-network-direct", tasks,
                min_bytes=min_bytes, max_bytes=max_bytes, http_get=http_get,
                allow_local_urls=allow_local_urls,
            )
        else:
            reason = "Institution-network direct retrieval was not authorized for this task"
            row.update(
                status="manual-required", access_status="not-attempted",
                reason_code="institution-network-not-authorized", status_reason=reason,
            )
            append_manual_task(tasks, record, "institution-network-direct", article_url or doi_url, reason)

    write_csv(output_dir / "01-download-ledger.csv", DOWNLOAD_FIELDS, rows)
    write_csv(output_dir / "02-manual-queue.csv", MANUAL_FIELDS, tasks)
    limitations = any(task["status"] in {"pending", "needs-human-review"} for task in tasks)
    write_status(
        output_dir,
        updates={
            "lifecycle_state": "complete",
            "completion_state": "complete-with-limitations" if limitations else "complete",
            "completed_at": utc_now(),
        },
    )
    return rows, tasks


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
    """Deprecated v0.2 convenience path: plan, authorize OA-only, and run."""

    plan_workspace(
        ledger_path, queue_path, output_dir, require_consent=False,
        allow_local_urls=allow_local_urls,
    )
    authorize_workspace(output_dir, "oa-only")
    return execute_workspace(
        output_dir, min_bytes=min_bytes, max_bytes=max_bytes,
        http_get=http_get, allow_local_urls=allow_local_urls,
    )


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
    download_fields, rows = read_csv(output_dir / "01-download-ledger.csv")
    manual_fields, tasks = read_csv(output_dir / "02-manual-queue.csv")
    row = select_import_row(rows, data, record_id, doi, title)
    target = output_dir / "papers" / safe_filename(row["record_id"])
    if target.exists() and hashlib.sha256(target.read_bytes()).digest() != hashlib.sha256(data).digest() and not replace:
        raise DownloaderError(f"a different file already exists for {row['record_id']}; use --replace to replace it")
    identity = set_pdf_result(row, data, output_dir, "manual-import", "", min_bytes, max_bytes)
    for task in tasks:
        if task["record_id"] == row["record_id"]:
            task["status"] = "imported" if identity in {"verified-doi", "verified-title"} else "needs-human-review"
    write_csv(output_dir / "01-download-ledger.csv", download_fields, rows)
    write_csv(output_dir / "02-manual-queue.csv", manual_fields, tasks)
    status_path = output_dir / "03-download-status.json"
    status = json.loads(status_path.read_text(encoding="utf-8"))
    if status.get("schema_version") == LEGACY_DOWNLOADER_SCHEMA_VERSION:
        status.update(
            updated_at=utc_now(),
            status_counts=dict(sorted(Counter(item["status"] for item in rows).items())),
            identity_counts=dict(sorted(Counter(item["identity_status"] for item in rows).items())),
            manual_task_counts=dict(sorted(Counter(item["status"] for item in tasks).items())),
        )
        status_path.write_text(json.dumps(status, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    else:
        write_status(output_dir)
    return row


def validate_workspace(output_dir: Path, *, completion: bool = False) -> list[str]:
    issues: list[str] = []
    for name in REQUIRED_OUTPUTS:
        if not (output_dir / name).exists():
            issues.append(f"missing output: {name}")
    if issues:
        return issues
    download_fields, rows = read_csv(output_dir / "01-download-ledger.csv")
    manual_fields, tasks = read_csv(output_dir / "02-manual-queue.csv")
    contract_version = (
        DOWNLOADER_SCHEMA_VERSION if tuple(download_fields) == DOWNLOAD_FIELDS else
        LEGACY_DOWNLOADER_SCHEMA_VERSION if tuple(download_fields) == LEGACY_DOWNLOAD_FIELDS else
        ""
    )
    if not contract_version:
        issues.append("download ledger fields do not match the 1.0 or 1.1 contract")
    if tuple(manual_fields) != MANUAL_FIELDS:
        issues.append("manual queue fields do not match the supported contract")
    task_records = {task["record_id"] for task in tasks if task["status"] in {"pending", "needs-human-review"}}
    seen: set[str] = set()
    for index, row in enumerate(rows, start=2):
        prefix = f"download ledger row {index}"
        if row["schema_version"] != contract_version:
            issues.append(f"{prefix}: unsupported schema_version")
        if not row["record_id"] or row["record_id"] in seen:
            issues.append(f"{prefix}: missing or duplicate record_id")
        seen.add(row["record_id"])
        if row["status"] not in DOWNLOAD_STATUSES:
            issues.append(f"{prefix}: unsupported status {row['status']!r}")
        if row["identity_status"] not in IDENTITY_STATUSES:
            issues.append(f"{prefix}: unsupported identity_status {row['identity_status']!r}")
        if contract_version == DOWNLOADER_SCHEMA_VERSION and row["access_status"] not in ACCESS_STATUSES:
            issues.append(f"{prefix}: unsupported access_status {row['access_status']!r}")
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
        if task["schema_version"] != contract_version:
            issues.append(f"manual queue row {index}: unsupported schema_version")
        if task["status"] not in MANUAL_STATUSES:
            issues.append(f"manual queue row {index}: unsupported status {task['status']!r}")
        if task["url"]:
            try:
                parsed = urllib.parse.urlsplit(task["url"])
                if parsed.username or parsed.password:
                    raise DownloaderError("embedded credentials")
                if audit_url(task["url"]) != task["url"]:
                    raise DownloaderError("transient or authentication URL parameters")
            except DownloaderError as exc:
                issues.append(f"manual queue row {index}: unsafe URL ({exc})")
            except ValueError:
                issues.append(f"manual queue row {index}: malformed URL")
    try:
        status = json.loads((output_dir / "03-download-status.json").read_text(encoding="utf-8"))
        expected_counts = {
            "record_count": len(rows),
            "status_counts": dict(sorted(Counter(row["status"] for row in rows).items())),
            "identity_counts": dict(sorted(Counter(row["identity_status"] for row in rows).items())),
            "manual_task_counts": dict(sorted(Counter(task["status"] for task in tasks).items())),
        }
        for key, expected in expected_counts.items():
            if status.get(key) != expected:
                issues.append(f"download status has stale {key}")
        if status.get("schema_version") != contract_version:
            issues.append("download status schema does not match ledger schema")
        if completion and contract_version == DOWNLOADER_SCHEMA_VERSION:
            if status.get("completion_state") not in {"complete", "complete-with-limitations"}:
                issues.append("download workspace has not completed its authorized run")
    except (OSError, json.JSONDecodeError) as exc:
        issues.append(f"download status is invalid: {exc}")
    return issues


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    plan = subparsers.add_parser("plan", help="create an offline download plan from an approved Finder handoff")
    plan.add_argument("--finder-dir", type=Path)
    plan.add_argument("--ledger", type=Path)
    plan.add_argument("--download-queue", type=Path)
    plan.add_argument("--workflow-consent", type=Path)
    plan.add_argument("--output-dir", type=Path, required=True)

    authorize = subparsers.add_parser("authorize", help="authorize one task-local retrieval mode")
    authorize.add_argument("--output-dir", type=Path, required=True)
    authorize.add_argument("--access-mode", choices=sorted(ACCESS_MODES), required=True)

    run = subparsers.add_parser("run", help="execute an authorized download plan")
    run.add_argument("--finder-dir", type=Path, help=argparse.SUPPRESS)
    run.add_argument("--ledger", type=Path, help=argparse.SUPPRESS)
    run.add_argument("--download-queue", type=Path, help=argparse.SUPPRESS)
    run.add_argument("--output-dir", type=Path, required=True)
    run.add_argument("--min-bytes", type=int, default=1024)
    run.add_argument("--max-bytes", type=int, default=100 * 1024 * 1024)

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
    validate.add_argument("--completion", action="store_true")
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
        if args.command == "plan":
            ledger, queue = resolve_inputs(args)
            consent = args.workflow_consent
            if consent is None and args.finder_dir:
                consent = args.finder_dir / "workflow-consent.json"
            rows, tasks = plan_workspace(
                ledger, queue, args.output_dir,
                workflow_consent_path=consent,
            )
            print(f"download plan: {args.output_dir}")
            print(f"records={len(rows)} initial_manual={len(tasks)}")
            return 0
        if args.command == "authorize":
            authorization = authorize_workspace(args.output_dir, args.access_mode)
            print(f"authorized access mode: {authorization['access_mode']}")
            return 0
        if args.command == "run":
            if args.min_bytes < 1 or args.max_bytes < args.min_bytes:
                raise DownloaderError("size limits must satisfy 1 <= min-bytes <= max-bytes")
            if args.finder_dir or args.ledger:
                raise DownloaderError("run no longer accepts Finder inputs; use plan, authorize, then run")
            else:
                rows, tasks = execute_workspace(
                    args.output_dir,
                    min_bytes=args.min_bytes, max_bytes=args.max_bytes,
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
        issues = validate_workspace(args.output_dir, completion=args.completion)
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
