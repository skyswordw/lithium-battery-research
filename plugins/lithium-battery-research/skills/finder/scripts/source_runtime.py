#!/usr/bin/env python3
"""Resilient public-source runtime primitives for Finder.

The module is standard-library only. Network behavior is injectable so callers can
test retries, source degradation, and resume behavior without making live requests.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import email.utils
import hashlib
import json
import os
import re
import socket
import tempfile
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, MutableSet, Sequence


HttpResponse = tuple[int, Mapping[str, str], bytes]
Transport = Callable[[str, Mapping[str, str], float], HttpResponse]
PageFetcher = Callable[[int], Any]

POLITE_API_HOSTS = frozenset({"api.openalex.org", "api.crossref.org"})
SOURCE_TIERS: dict[str, tuple[str, ...]] = {
    "T1": ("OpenAlex", "Crossref"),
    "T2": ("Semantic Scholar", "publisher metadata"),
    "T3": ("WoS import", "Scopus import"),
}
SOURCE_STATUSES = (
    "success",
    "zero-results",
    "partial",
    "failed",
    "skipped",
    "not-configured",
)


class HttpRequestError(RuntimeError):
    """A public HTTP request failed after its bounded retry policy."""

    def __init__(
        self,
        message: str,
        *,
        url: str,
        attempts: int,
        status: int | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.url = url
        self.attempts = attempts
        self.status = status
        self.retryable = retryable


class CheckpointError(RuntimeError):
    """A checkpoint is corrupt or does not match the requested query/page."""


@dataclasses.dataclass(frozen=True)
class RetryPolicy:
    """Finite retry limits for public metadata APIs."""

    max_attempts: int = 3
    base_delay: float = 0.5
    max_delay: float = 10.0
    timeout: float = 30.0

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        if self.base_delay < 0 or self.max_delay < 0:
            raise ValueError("retry delays must be non-negative")
        if self.timeout <= 0:
            raise ValueError("timeout must be positive")


def _header_value(headers: Mapping[str, str], name: str) -> str:
    wanted = name.casefold()
    return next((str(value) for key, value in headers.items() if key.casefold() == wanted), "")


def _normalise_mailto(mailto: str | None) -> str:
    value = str(mailto or "").strip()
    if value.lower().startswith("mailto:"):
        value = value[7:].strip()
    if not value:
        return ""
    if any(character.isspace() or ord(character) < 32 for character in value) or "@" not in value:
        raise ValueError("mailto must be a plain contact email address")
    return value


def add_polite_mailto(url: str, mailto: str | None) -> str:
    """Add a polite-pool contact only to known public scholarly API hosts."""

    contact = _normalise_mailto(mailto)
    if not contact:
        return url
    parsed = urllib.parse.urlsplit(url)
    if (parsed.hostname or "").casefold() not in POLITE_API_HOSTS:
        return url
    query = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    if not any(key.casefold() == "mailto" for key, _ in query):
        query.append(("mailto", contact))
    return urllib.parse.urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path, urllib.parse.urlencode(query), parsed.fragment)
    )


def parse_retry_after(value: str | None, now: dt.datetime | None = None) -> float | None:
    """Parse Retry-After seconds or an HTTP date into a non-negative delay."""

    text = str(value or "").strip()
    if not text:
        return None
    try:
        return max(0.0, float(text))
    except ValueError:
        pass
    try:
        target = email.utils.parsedate_to_datetime(text)
    except (TypeError, ValueError, OverflowError):
        return None
    if target.tzinfo is None:
        target = target.replace(tzinfo=dt.timezone.utc)
    current = now or dt.datetime.now(dt.timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=dt.timezone.utc)
    return max(0.0, (target - current).total_seconds())


def urllib_transport(url: str, headers: Mapping[str, str], timeout: float) -> HttpResponse:
    """Perform one HTTP request and return HTTP errors as ordinary responses."""

    request = urllib.request.Request(url, headers=dict(headers))
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, dict(response.headers.items()), response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, dict(exc.headers.items()) if exc.headers else {}, exc.read()


def _is_timeout(error: BaseException) -> bool:
    if isinstance(error, (TimeoutError, socket.timeout)):
        return True
    return isinstance(error, urllib.error.URLError) and isinstance(
        getattr(error, "reason", None), (TimeoutError, socket.timeout)
    )


class RetryingHttp:
    """HTTP GET callable compatible with Finder's existing ``http_get`` hook."""

    def __init__(
        self,
        *,
        transport: Transport = urllib_transport,
        policy: RetryPolicy | None = None,
        mailto: str | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.transport = transport
        self.policy = policy or RetryPolicy()
        self.mailto = _normalise_mailto(mailto)
        self.sleep = sleep

    def _delay(self, attempt: int, headers: Mapping[str, str] | None = None) -> float:
        retry_after = parse_retry_after(_header_value(headers or {}, "Retry-After"))
        if retry_after is not None:
            return min(retry_after, self.policy.max_delay)
        exponential = self.policy.base_delay * (2 ** max(0, attempt - 1))
        return min(exponential, self.policy.max_delay)

    def get(self, url: str, headers: Mapping[str, str] | None = None) -> HttpResponse:
        request_url = add_polite_mailto(url, self.mailto)
        request_headers = dict(headers or {})
        agent = "lithium-battery-research-finder/0.3"
        if self.mailto and (urllib.parse.urlsplit(request_url).hostname or "").casefold() in POLITE_API_HOSTS:
            agent += f" (mailto:{self.mailto})"
        request_headers.setdefault("User-Agent", agent)

        for attempt in range(1, self.policy.max_attempts + 1):
            try:
                status, response_headers, payload = self.transport(
                    request_url, request_headers, self.policy.timeout
                )
            except Exception as exc:
                retryable = _is_timeout(exc)
                if retryable and attempt < self.policy.max_attempts:
                    self.sleep(self._delay(attempt))
                    continue
                raise HttpRequestError(
                    f"request failed after {attempt} attempt(s): {type(exc).__name__}",
                    url=request_url,
                    attempts=attempt,
                    retryable=retryable,
                ) from exc

            if 200 <= status < 300:
                return status, response_headers, payload
            retryable = status == 429 or 500 <= status <= 599
            if retryable and attempt < self.policy.max_attempts:
                self.sleep(self._delay(attempt, response_headers))
                continue
            raise HttpRequestError(
                f"HTTP {status} after {attempt} attempt(s)",
                url=request_url,
                attempts=attempt,
                status=status,
                retryable=retryable,
            )

        raise AssertionError("bounded retry loop ended unexpectedly")


@dataclasses.dataclass
class SourceStatus:
    source: str
    tier: str
    status: str = "not-configured"
    availability: str = "not-checked"
    hits: int = 0
    unique_additions: int = 0
    failures: list[str] = dataclasses.field(default_factory=list)
    errors: list[dict[str, Any]] = dataclasses.field(default_factory=list)
    fallback_used: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "tier": self.tier,
            "status": self.status,
            "availability": self.availability,
            "hits": self.hits,
            "unique_additions": self.unique_additions,
            "failures": list(self.failures),
            "errors": [dict(error) for error in self.errors],
            "fallback_used": self.fallback_used,
        }


def structured_source_error(
    failure: str | BaseException | Mapping[str, Any],
    *,
    code: str = "",
    stage: str = "",
    page: int | None = None,
    retryable: bool | None = None,
    attempts: int | None = None,
    http_status: int | None = None,
) -> dict[str, Any]:
    """Return a stable, JSON-safe source error without discarding legacy messages."""

    if isinstance(failure, Mapping):
        message = str(failure.get("message") or failure.get("error") or "unknown failure").strip()
        error_type = str(failure.get("type") or "SourceError").strip()
        code = str(failure.get("code") or code).strip()
        stage = str(failure.get("stage") or stage).strip()
        page = failure.get("page", page)
        retryable = failure.get("retryable", retryable)
        attempts = failure.get("attempts", attempts)
        http_status = failure.get("http_status", http_status)
    else:
        message = str(failure).strip() or "unknown failure"
        error_type = type(failure).__name__ if isinstance(failure, BaseException) else "SourceError"
        if isinstance(failure, HttpRequestError):
            retryable = failure.retryable if retryable is None else retryable
            attempts = failure.attempts if attempts is None else attempts
            http_status = failure.status if http_status is None else http_status
            if not code:
                code = f"http-{failure.status}" if failure.status is not None else "request-failed"

    if not code:
        code = "source-failed"
    return {
        "code": code,
        "type": error_type or "SourceError",
        "message": message,
        "retryable": retryable if isinstance(retryable, bool) else None,
        "attempts": attempts if isinstance(attempts, int) and attempts >= 0 else None,
        "http_status": http_status if isinstance(http_status, int) else None,
        "stage": stage,
        "page": page if isinstance(page, int) and page >= 1 else None,
    }


class SourceRunReport:
    """Collect uniform T1/T2/T3 source availability and contribution records."""

    def __init__(self, include_defaults: bool = True) -> None:
        self._statuses: dict[str, SourceStatus] = {}
        if include_defaults:
            for tier, sources in SOURCE_TIERS.items():
                for source in sources:
                    self.ensure(source, tier)

    def ensure(self, source: str, tier: str) -> SourceStatus:
        if tier not in SOURCE_TIERS:
            raise ValueError(f"unknown source tier: {tier}")
        if source in self._statuses and self._statuses[source].tier != tier:
            raise ValueError(f"source {source!r} already belongs to {self._statuses[source].tier}")
        return self._statuses.setdefault(source, SourceStatus(source=source, tier=tier))

    def record_success(
        self,
        source: str,
        tier: str,
        *,
        hits: int,
        unique_additions: int,
        fallback_used: bool = False,
    ) -> SourceStatus:
        if hits < 0 or unique_additions < 0 or unique_additions > hits:
            raise ValueError("source counts must satisfy 0 <= unique_additions <= hits")
        status = self.ensure(source, tier)
        status.availability = "partial" if status.failures else "available"
        status.status = "partial" if status.failures else "success" if hits else "zero-results"
        status.hits = hits
        status.unique_additions = unique_additions
        status.fallback_used = status.fallback_used or fallback_used
        return status

    def record_failure(
        self,
        source: str,
        tier: str,
        failure: str | BaseException | Mapping[str, Any],
        *,
        hits: int = 0,
        unique_additions: int = 0,
        fallback_used: bool = False,
        code: str = "",
        stage: str = "",
        page: int | None = None,
        retryable: bool | None = None,
        attempts: int | None = None,
        http_status: int | None = None,
    ) -> SourceStatus:
        if hits < 0 or unique_additions < 0 or unique_additions > hits:
            raise ValueError("source counts must satisfy 0 <= unique_additions <= hits")
        status = self.ensure(source, tier)
        status.hits = max(status.hits, hits)
        status.unique_additions = max(status.unique_additions, unique_additions)
        status.availability = "partial" if status.hits else "unavailable"
        status.status = "partial" if status.hits else "failed"
        error = structured_source_error(
            failure,
            code=code,
            stage=stage,
            page=page,
            retryable=retryable,
            attempts=attempts,
            http_status=http_status,
        )
        message = error["message"]
        if message not in status.failures:
            status.failures.append(message)
        if error not in status.errors:
            status.errors.append(error)
        status.fallback_used = status.fallback_used or fallback_used
        return status

    def record_skipped(self, source: str, tier: str, reason: str = "") -> SourceStatus:
        status = self.ensure(source, tier)
        status.status = "skipped"
        status.availability = "not-checked"
        status.hits = 0
        status.unique_additions = 0
        status.errors = []
        status.fallback_used = False
        status.failures = []
        if reason:
            status.failures = [str(reason).strip()]
        return status

    def record_not_configured(self, source: str, tier: str) -> SourceStatus:
        status = self.ensure(source, tier)
        status.status = "not-configured"
        status.availability = "not-checked"
        status.hits = 0
        status.unique_additions = 0
        status.failures = []
        status.errors = []
        status.fallback_used = False
        return status

    def records(self) -> list[dict[str, Any]]:
        tier_order = {tier: index for index, tier in enumerate(SOURCE_TIERS)}
        source_order = {
            (tier, source): index
            for tier, sources in SOURCE_TIERS.items()
            for index, source in enumerate(sources)
        }
        statuses = sorted(
            self._statuses.values(),
            key=lambda item: (
                tier_order[item.tier],
                source_order.get((item.tier, item.source), len(SOURCE_TIERS[item.tier])),
                item.source.casefold(),
            ),
        )
        return [status.as_dict() for status in statuses]


def _canonical_parameters(parameters: Mapping[str, Any] | None) -> dict[str, Any]:
    canonical = json.loads(json.dumps(dict(parameters or {}), sort_keys=True, ensure_ascii=False))
    if not isinstance(canonical, dict):
        raise ValueError("query parameters must encode to a JSON object")
    return canonical


def _normalise_query(query: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", str(query)).split())


def query_id(query: str, parameters: Mapping[str, Any] | None = None) -> str:
    canonical = {
        "query": _normalise_query(query),
        "parameters": _canonical_parameters(parameters),
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:20]


def _path_token(value: Any, prefix: str) -> str:
    text = str(value)
    slug = re.sub(r"[^a-z0-9]+", "-", text.casefold()).strip("-")[:32] or prefix
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]
    return f"{slug}-{digest}"


class CheckpointStore:
    """Store one atomically replaced JSON checkpoint for each query/source/page."""

    schema_version = "1"

    def __init__(self, root: Path | str, protocol_id: str | None = None) -> None:
        self.root = Path(root)
        value = unicodedata.normalize("NFKC", str(protocol_id or "")).strip()
        if value and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", value):
            raise ValueError("protocol_id must be a path-safe identifier")
        self.protocol_id = value or None

    @property
    def namespace_root(self) -> Path:
        if self.protocol_id is None:
            return self.root
        return self.root / f"protocol-{self.protocol_id}"

    def page_path(
        self,
        query: str,
        source: str,
        page: int,
        parameters: Mapping[str, Any] | None = None,
    ) -> Path:
        run_id = query_id(query, parameters)
        return self.namespace_root / run_id / _path_token(source, "source") / f"page-{page:06d}.json"

    def save_completed(
        self,
        *,
        query: str,
        source: str,
        tier: str,
        page: int,
        payload: Any,
        parameters: Mapping[str, Any] | None = None,
    ) -> Path:
        if page < 1:
            raise ValueError("page must be at least 1")
        if tier not in SOURCE_TIERS:
            raise ValueError(f"unknown source tier: {tier}")
        canonical_parameters = _canonical_parameters(parameters)
        document = {
            "schema_version": self.schema_version,
            "query_id": query_id(query, canonical_parameters),
            "query": _normalise_query(query),
            "parameters": canonical_parameters,
            "source": source,
            "tier": tier,
            "page": page,
            "status": "completed",
            "payload": payload,
        }
        if self.protocol_id is not None:
            document["protocol_id"] = self.protocol_id
        path = self.page_path(query, source, page, canonical_parameters)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=path.parent, prefix=".checkpoint-", delete=False
            ) as handle:
                temporary = Path(handle.name)
                json.dump(document, handle, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        finally:
            if temporary is not None and temporary.exists():
                temporary.unlink()
        return path

    def load_completed(
        self,
        *,
        query: str,
        source: str,
        tier: str,
        page: int,
        parameters: Mapping[str, Any] | None = None,
    ) -> Any | None:
        path = self.page_path(query, source, page, parameters)
        if not path.exists():
            return None
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CheckpointError(f"cannot read checkpoint {path.name}: {type(exc).__name__}") from exc
        expected = {
            "schema_version": self.schema_version,
            "query_id": query_id(query, parameters),
            "query": _normalise_query(query),
            "parameters": _canonical_parameters(parameters),
            "source": source,
            "tier": tier,
            "page": page,
            "status": "completed",
        }
        if self.protocol_id is not None:
            expected["protocol_id"] = self.protocol_id
        mismatched = [key for key, value in expected.items() if document.get(key) != value]
        if mismatched or "payload" not in document:
            fields = ", ".join(mismatched or ["payload"])
            raise CheckpointError(f"checkpoint does not match requested page: {fields}")
        return document["payload"]

    def is_completed(
        self,
        *,
        query: str,
        source: str,
        tier: str,
        page: int,
        parameters: Mapping[str, Any] | None = None,
    ) -> bool:
        return self.load_completed(
            query=query, source=source, tier=tier, page=page, parameters=parameters
        ) is not None


@dataclasses.dataclass
class PageRunResult:
    page_payloads: dict[int, Any] = dataclasses.field(default_factory=dict)
    completed_pages: list[int] = dataclasses.field(default_factory=list)
    resumed_pages: list[int] = dataclasses.field(default_factory=list)
    failed_page: int | None = None
    failure: str = ""
    error: dict[str, Any] | None = None

    @property
    def complete(self) -> bool:
        return self.failed_page is None


def _default_items(payload: Any) -> Sequence[Any]:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, Mapping):
        for key in ("results", "records", "items"):
            value = payload.get(key)
            if isinstance(value, list):
                return value
        message = payload.get("message")
        if isinstance(message, Mapping) and isinstance(message.get("items"), list):
            return message["items"]
    return []


def _default_identity(item: Any) -> str:
    try:
        encoded = json.dumps(item, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    except TypeError:
        encoded = repr(item)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def run_paginated(
    *,
    query: str,
    source: str,
    tier: str,
    pages: Iterable[int],
    fetch_page: PageFetcher,
    checkpoint_store: CheckpointStore,
    parameters: Mapping[str, Any] | None = None,
    report: SourceRunReport | None = None,
    extract_items: Callable[[Any], Sequence[Any]] = _default_items,
    item_identity: Callable[[Any], str] = _default_identity,
    known_identities: MutableSet[str] | None = None,
    fallback_used: bool = False,
) -> PageRunResult:
    """Fetch deterministic pages, resuming completed pages and preserving partial work."""

    ordered_pages = sorted(set(pages))
    if any(page < 1 for page in ordered_pages):
        raise ValueError("pages must contain positive integers")
    status_report = report or SourceRunReport()
    identities = known_identities if known_identities is not None else set()
    result = PageRunResult()
    hits = 0
    unique_additions = 0

    for page in ordered_pages:
        payload = checkpoint_store.load_completed(
            query=query, source=source, tier=tier, page=page, parameters=parameters
        )
        if payload is None:
            try:
                payload = fetch_page(page)
                checkpoint_store.save_completed(
                    query=query,
                    source=source,
                    tier=tier,
                    page=page,
                    payload=payload,
                    parameters=parameters,
                )
            except Exception as exc:
                result.failed_page = page
                result.failure = f"{type(exc).__name__}: {exc}"
                result.error = structured_source_error(exc, stage="pagination", page=page)
                status_report.record_failure(
                    source,
                    tier,
                    result.error,
                    hits=hits,
                    unique_additions=unique_additions,
                    fallback_used=fallback_used,
                )
                return result
        else:
            result.resumed_pages.append(page)

        result.page_payloads[page] = payload
        result.completed_pages.append(page)
        items = list(extract_items(payload))
        hits += len(items)
        for item in items:
            identity = item_identity(item)
            if identity and identity not in identities:
                identities.add(identity)
                unique_additions += 1

    status_report.record_success(
        source,
        tier,
        hits=hits,
        unique_additions=unique_additions,
        fallback_used=fallback_used,
    )
    return result
