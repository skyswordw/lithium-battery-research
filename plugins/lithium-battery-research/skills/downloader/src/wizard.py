"""Minimal runtime wizard for a user-supplied authorized resource entry."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

from config import save_config
from validators import normalize_https_url, validate_https_url


def infer_access_from_url(value: str) -> dict[str, Any]:
    normalized = normalize_https_url(value)
    parsed = urlparse(normalized)
    return {
        "entry_type": "user_supplied_resource",
        "entry_host": parsed.hostname or "",
        "resource_entry": normalized,
        "network_requests": 0,
    }


class Wizard:
    def __init__(self) -> None:
        self.data: dict[str, Any] = {}

    def start(self) -> str:
        return (
            "Paste the HTTPS resource or database entry URL you are authorized to use. "
            "The URL is stored only in your local access.json; do not paste credentials, "
            "session URLs, tokens, or cookies."
        )

    def handle_step1(self, value: str) -> dict[str, Any]:
        ok, message = validate_https_url(value, "resource entry URL")
        if not ok:
            return {"next": "retry", "prompt": message}
        inferred = infer_access_from_url(value)
        self.data = inferred
        return {
            "next": "confirm",
            "prompt": f"Use this user-supplied resource entry? {inferred['resource_entry']} [1=yes, 2=no]",
            "data": inferred,
        }

    def handle_step7(self, choice: str) -> dict[str, Any]:
        if choice.strip().lower() not in {"1", "yes", "y"}:
            return {"next": "retry", "prompt": self.start()}
        if not self.data.get("resource_entry"):
            return {"next": "retry", "prompt": self.start()}
        config = {
            "version": 1,
            "access": {"resource_entry_url": self.data["resource_entry"]},
            "discovery": {},
            "notes": "",
        }
        path = save_config(config)
        return {"next": "done", "data": {"path": str(path), **self.data}}

    def configure_from_url(self, value: str) -> dict[str, Any]:
        result = self.handle_step1(value)
        if result.get("next") != "confirm":
            raise ValueError(result.get("prompt", "invalid resource entry URL"))
        return self.handle_step7("1")["data"]
