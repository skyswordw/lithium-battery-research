"""Anonymous, hash-bound consent for Finder downstream workflows."""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from pathlib import Path
import tempfile
from typing import Any, Iterable, Mapping


SCHEMA_VERSION = "1.0"
CONSENT_FILENAME = "workflow-consent.json"
ALLOWED_STAGES = frozenset({"reader", "citation", "downloader"})
ALLOWED_COMPLETION = frozenset({"complete", "complete-with-limitations", "review-required"})


class ConsentError(ValueError):
    """Raised when downstream consent is absent, stale, or insufficient."""


def _canonical_json(value: Mapping[str, Any]) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _consent_sha256(document: Mapping[str, Any]) -> str:
    payload = {key: value for key, value in document.items() if key != "consent_sha256"}
    return hashlib.sha256(_canonical_json(payload)).hexdigest()


def _protocol_identity(protocol: Mapping[str, Any]) -> tuple[str, str]:
    payload = {
        key: deepcopy(value)
        for key, value in protocol.items()
        if key not in {"protocol_id", "status", "confirmation"}
    }
    if isinstance(payload.get("scope_review"), dict):
        payload["scope_review"].pop("state", None)
    if isinstance(payload.get("execution_plan"), dict):
        payload["execution_plan"].pop("authorized_stages", None)
    digest = hashlib.sha256(_canonical_json(payload)).hexdigest()
    return "sp1-" + digest[:20], digest


def _read_object(path: Path, label: str) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConsentError(f"cannot read {label}: {exc}") from exc
    if not isinstance(value, dict):
        raise ConsentError(f"{label} must contain one JSON object")
    return value


def _finder_state(finder_dir: Path) -> tuple[Path, Path, str, str]:
    protocol_path = finder_dir / "search-protocol.json"
    ledger_path = finder_dir / "02-paper-ledger.csv"
    state_path = finder_dir / "run-state.json"
    for path in (protocol_path, ledger_path, state_path):
        if not path.is_file():
            raise ConsentError(f"Finder output is missing {path.name}")
    protocol = _read_object(protocol_path, "Search Protocol")
    state = _read_object(state_path, "Finder run state")
    protocol_id = str(protocol.get("protocol_id") or "")
    if protocol.get("status") != "confirmed" or not protocol_id:
        raise ConsentError("Finder protocol must be confirmed before downstream handoff")
    expected_id, expected_hash = _protocol_identity(protocol)
    confirmation = protocol.get("confirmation")
    if protocol_id != expected_id or not isinstance(confirmation, Mapping):
        raise ConsentError("Finder protocol identity or confirmation is invalid")
    if confirmation.get("protocol_hash") != expected_hash:
        raise ConsentError("Finder protocol confirmation is stale")
    if protocol.get("protocol_version") in {"1.1", "1.2"}:
        choice = confirmation.get("choice")
        expected_scope = "defaults-accepted" if choice == "defaults" else "resolved"
        if choice not in {"defaults", "resolved"} or protocol.get("scope_review", {}).get("state") != expected_scope:
            raise ConsentError("Finder scope confirmation is invalid")
        if protocol.get("execution_plan", {}).get("authorized_stages") != ["finder"]:
            raise ConsentError("Finder execution was not authorized")
    if state.get("protocol_id") != protocol_id:
        raise ConsentError("Finder run state does not match the active protocol")
    completion = str(state.get("state") or "")
    return protocol_path, ledger_path, protocol_id, completion


def write_consent(
    finder_dir: Path, stages: Iterable[str], allow_incomplete: bool = False
) -> Path:
    """Write anonymous consent bound to the current protocol and paper ledger."""

    root = Path(finder_dir).resolve()
    approved = sorted({str(stage).strip().casefold() for stage in stages if str(stage).strip()})
    invalid = [stage for stage in approved if stage not in ALLOWED_STAGES]
    if not approved or invalid:
        detail = ", ".join(invalid) if invalid else "no stage supplied"
        raise ConsentError(f"invalid downstream stage selection: {detail}")
    protocol_path, ledger_path, protocol_id, completion = _finder_state(root)
    if completion not in ALLOWED_COMPLETION and not (allow_incomplete and completion == "incomplete"):
        raise ConsentError(
            f"Finder completion state {completion!r} is not eligible for handoff"
        )
    document: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "approved_stages": approved,
        "ledger_sha256": _file_sha256(ledger_path),
        "protocol_id": protocol_id,
        "protocol_sha256": _file_sha256(protocol_path),
        "completion_state": completion,
        "allow_incomplete": bool(allow_incomplete),
        "consent_sha256": "",
    }
    document["consent_sha256"] = _consent_sha256(document)
    destination = root / CONSENT_FILENAME
    content = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=root, prefix=destination.name + ".", delete=False
    ) as handle:
        handle.write(content)
        temporary = Path(handle.name)
    temporary.replace(destination)
    return destination


def validate_consent(
    finder_dir: Path, stage: str, consent_path: Path | None = None
) -> dict[str, Any]:
    """Validate one downstream stage against current Finder artifacts."""

    root = Path(finder_dir).resolve()
    requested = str(stage).strip().casefold()
    if requested not in ALLOWED_STAGES:
        raise ConsentError(f"unknown downstream stage: {requested or '<empty>'}")
    path = Path(consent_path).resolve() if consent_path is not None else root / CONSENT_FILENAME
    document = _read_object(path, "workflow consent")
    required = {
        "schema_version", "approved_stages", "ledger_sha256", "protocol_id",
        "protocol_sha256", "completion_state", "allow_incomplete", "consent_sha256",
    }
    if set(document) != required:
        raise ConsentError("workflow consent has an unexpected field set")
    if document["schema_version"] != SCHEMA_VERSION:
        raise ConsentError("unsupported workflow consent schema version")
    if document["consent_sha256"] != _consent_sha256(document):
        raise ConsentError("workflow consent self-hash does not match")
    stages = document.get("approved_stages")
    if not isinstance(stages, list) or requested not in stages:
        raise ConsentError(f"workflow consent does not approve {requested}")
    if any(value not in ALLOWED_STAGES for value in stages):
        raise ConsentError("workflow consent contains an invalid approved stage")
    protocol_path, ledger_path, protocol_id, completion = _finder_state(root)
    checks = {
        "protocol_id": protocol_id,
        "protocol_sha256": _file_sha256(protocol_path),
        "ledger_sha256": _file_sha256(ledger_path),
        "completion_state": completion,
    }
    for key, expected in checks.items():
        if document.get(key) != expected:
            raise ConsentError(f"workflow consent is stale: {key} changed")
    if completion not in ALLOWED_COMPLETION and not (
        document.get("allow_incomplete") is True and completion == "incomplete"
    ):
        raise ConsentError("Finder completion state is not eligible for downstream use")
    return dict(document)


__all__ = [
    "ALLOWED_STAGES",
    "CONSENT_FILENAME",
    "ConsentError",
    "validate_consent",
    "write_consent",
]
