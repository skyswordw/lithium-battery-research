"""Local-only validation for user-supplied access URLs."""

from __future__ import annotations

from urllib.parse import urlparse, urlunparse


def normalize_https_url(value: str) -> str:
    parsed = urlparse((value or "").strip())
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise ValueError("URL must use https and include a hostname")
    if parsed.username or parsed.password:
        raise ValueError("URL must not contain embedded credentials")
    if parsed.fragment:
        parsed = parsed._replace(fragment="")
    return urlunparse(parsed)


def validate_https_url(value: str, label: str = "URL") -> tuple[bool, str]:
    try:
        normalize_https_url(value)
    except ValueError as exc:
        return False, f"{label}: {exc}"
    return True, f"{label} is syntactically valid"
