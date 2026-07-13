#!/usr/bin/env python3
"""Lightweight availability checks for Finder's public T1 metadata sources."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Callable, Iterable, Mapping

try:
    from .source_runtime import RetryingHttp, SourceRunReport
except ImportError:  # Direct script-directory imports used by Finder and its tests.
    from source_runtime import RetryingHttp, SourceRunReport


@dataclass(frozen=True)
class Endpoint:
    source: str
    tier: str
    url: str


PUBLIC_PREFLIGHT_ENDPOINTS = (
    Endpoint("OpenAlex", "T1", "https://api.openalex.org/works?per-page=1&select=id"),
    Endpoint("Crossref", "T1", "https://api.crossref.org/works?rows=0"),
)


def validate_known_payload(endpoint: Endpoint, payload: Mapping[str, object]) -> None:
    """Reject structurally invalid success responses from known T1 endpoints."""

    if endpoint.source == "OpenAlex" and not isinstance(payload.get("results"), list):
        raise ValueError("OpenAlex response is missing results")
    if endpoint.source == "Crossref" and not isinstance(payload.get("message"), Mapping):
        raise ValueError("Crossref response is missing message")


def preflight_sources(
    *,
    http: RetryingHttp | None = None,
    mailto: str | None = None,
    endpoints: Iterable[Endpoint] = PUBLIC_PREFLIGHT_ENDPOINTS,
    validate_payload: Callable[[Endpoint, Mapping[str, object]], None] | None = None,
) -> SourceRunReport:
    """Probe public JSON endpoints and return source statuses without discarding failures."""

    transport = http or RetryingHttp(mailto=mailto)
    report = SourceRunReport()
    for endpoint in endpoints:
        try:
            _, _, body = transport.get(endpoint.url, {"Accept": "application/json"})
            payload = json.loads(body.decode("utf-8"))
            if not isinstance(payload, Mapping):
                raise ValueError("response root is not a JSON object")
            (validate_payload or validate_known_payload)(endpoint, payload)
            report.record_success(endpoint.source, endpoint.tier, hits=0, unique_additions=0)
        except Exception as exc:
            report.record_failure(
                endpoint.source,
                endpoint.tier,
                f"preflight {type(exc).__name__}: {exc}",
            )
    return report
