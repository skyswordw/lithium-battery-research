"""Validate local access configuration without contacting its endpoint."""

from __future__ import annotations

from typing import Any

from config import CONFIG_FILE, load_config, validate


def health_check(force: bool = False) -> dict[str, Any]:
    del force  # Retained for CLI compatibility; validation is always local and fresh.
    config = load_config()
    if config is None:
        return {
            "ok": False,
            "path": str(CONFIG_FILE),
            "errors": ["access entry is not configured"],
            "network_requests": 0,
        }
    errors = validate(config)
    return {
        "ok": not errors,
        "path": str(CONFIG_FILE),
        "errors": errors,
        "network_requests": 0,
    }
