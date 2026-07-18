#!/usr/bin/env python3
"""Deterministic Finder run-state transitions and completion assessment."""

from __future__ import annotations

import copy
import dataclasses
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence


RUN_STATE_SCHEMA_VERSION = "1.0"
RUN_STATE_FILENAME = "run-state.json"
RUN_STATES = (
    "draft",
    "confirmed",
    "running",
    "paused",
    "review-required",
    "complete",
    "complete-with-limitations",
    "incomplete",
    "failed",
)
SOURCE_STATUSES = (
    "success",
    "zero-results",
    "partial",
    "failed",
    "skipped",
    "not-configured",
)
ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"confirmed", "failed"}),
    "confirmed": frozenset({"running", "failed"}),
    "running": frozenset({
        "paused",
        "review-required",
        "complete",
        "complete-with-limitations",
        "incomplete",
        "failed",
    }),
    "paused": frozenset({"running", "incomplete", "failed"}),
    "review-required": frozenset({
        "running", "complete", "complete-with-limitations", "incomplete", "failed"
    }),
    "incomplete": frozenset({"running", "review-required", "failed"}),
    "complete": frozenset(),
    "complete-with-limitations": frozenset(),
    "failed": frozenset({"running"}),
}


class RunStateError(ValueError):
    """A run-state document or transition violates the deterministic contract."""


@dataclasses.dataclass(frozen=True)
class CompletionAssessment:
    state: str
    limitations: tuple[str, ...] = ()
    review_reasons: tuple[str, ...] = ()
    errors: tuple[dict[str, Any], ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "limitations": list(self.limitations),
            "review_reasons": list(self.review_reasons),
            "errors": [dict(error) for error in self.errors],
        }


def _canonical_json_value(value: Any) -> Any:
    try:
        return json.loads(json.dumps(value, ensure_ascii=False, sort_keys=True))
    except (TypeError, ValueError) as exc:
        raise RunStateError("run-state values must be JSON serializable") from exc


def _protocol_id(value: Any) -> str:
    protocol_id = str(value or "").strip()
    if not re.fullmatch(r"(?:sp1-[a-f0-9]{20}|legacy-[a-f0-9]{16,64})", protocol_id):
        raise RunStateError("protocol_id must use sp1-<20 hex> or legacy-<hash>")
    return protocol_id


def create_run_state(
    protocol_id: str,
    protocol_hash: str = "",
    *,
    initial_state: str = "draft",
) -> dict[str, Any]:
    """Create the first deterministic state document for one protocol identity."""

    if initial_state not in {"draft", "confirmed"}:
        raise RunStateError("initial_state must be draft or confirmed")
    document = {
        "schema_version": RUN_STATE_SCHEMA_VERSION,
        "protocol_id": _protocol_id(protocol_id),
        "protocol_hash": str(protocol_hash or "").strip(),
        "state": initial_state,
        "limitations": [],
        "review_reasons": [],
        "errors": [],
        "history": [
            {
                "sequence": 0,
                "from": None,
                "to": initial_state,
                "reason": "created",
                "details": {},
            }
        ],
    }
    assert_valid_run_state(document)
    return document


def validate_run_state(
    state: Mapping[str, Any],
    *,
    expected_protocol_id: str | None = None,
    expected_protocol_hash: str | None = None,
) -> dict[str, Any]:
    """Return validation issues without mutating or accepting stale protocol state."""

    issues: list[str] = []
    if state.get("schema_version") != RUN_STATE_SCHEMA_VERSION:
        issues.append("unsupported schema_version")
    try:
        protocol_id = _protocol_id(state.get("protocol_id"))
    except RunStateError as exc:
        protocol_id = ""
        issues.append(str(exc))
    if expected_protocol_id is not None and protocol_id != expected_protocol_id:
        issues.append("protocol_id does not match the active protocol")
    protocol_hash = state.get("protocol_hash")
    if not isinstance(protocol_hash, str):
        issues.append("protocol_hash must be a string")
    if expected_protocol_hash is not None and protocol_hash != expected_protocol_hash:
        issues.append("protocol_hash does not match the active protocol")

    current = state.get("state")
    if current not in RUN_STATES:
        issues.append("invalid state")
    for field in ("limitations", "review_reasons", "errors", "history"):
        if not isinstance(state.get(field), list):
            issues.append(f"{field} must be a list")

    history = state.get("history") if isinstance(state.get("history"), list) else []
    previous: str | None = None
    for index, event in enumerate(history):
        if not isinstance(event, Mapping):
            issues.append(f"history[{index}] must be an object")
            continue
        if event.get("sequence") != index:
            issues.append(f"history[{index}] sequence is not contiguous")
        if event.get("from") != previous:
            issues.append(f"history[{index}] from does not match prior state")
        target = event.get("to")
        if target not in RUN_STATES:
            issues.append(f"history[{index}] has invalid target state")
        elif previous is not None and target != previous and target not in ALLOWED_TRANSITIONS[previous]:
            issues.append(f"history[{index}] contains invalid transition {previous} -> {target}")
        if not isinstance(event.get("reason"), str) or not isinstance(event.get("details"), Mapping):
            issues.append(f"history[{index}] reason/details are invalid")
        previous = target if target in RUN_STATES else previous
    if not history:
        issues.append("history must contain the creation event")
    elif history[0].get("to") not in {"draft", "confirmed"} or history[0].get("reason") != "created":
        issues.append("history must begin with a draft or confirmed creation event")
    elif previous != current:
        issues.append("history terminal state does not match state")

    for index, error in enumerate(state.get("errors") or []):
        if not isinstance(error, Mapping) or not isinstance(error.get("message"), str):
            issues.append(f"errors[{index}] must contain a string message")
    return {"valid": not issues, "issues": issues}


def assert_valid_run_state(
    state: Mapping[str, Any],
    *,
    expected_protocol_id: str | None = None,
    expected_protocol_hash: str | None = None,
) -> None:
    report = validate_run_state(
        state,
        expected_protocol_id=expected_protocol_id,
        expected_protocol_hash=expected_protocol_hash,
    )
    if not report["valid"]:
        raise RunStateError("; ".join(report["issues"]))


def transition_run_state(
    state: Mapping[str, Any],
    to_state: str,
    *,
    reason: str = "",
    details: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Return a new state after one allowed transition; same-state calls are idempotent."""

    assert_valid_run_state(state)
    current = str(state["state"])
    if to_state not in RUN_STATES:
        raise RunStateError(f"unknown target state: {to_state}")
    if to_state == current:
        return copy.deepcopy(dict(state))
    if to_state not in ALLOWED_TRANSITIONS[current]:
        raise RunStateError(f"invalid run-state transition: {current} -> {to_state}")

    document = copy.deepcopy(dict(state))
    document["state"] = to_state
    document["history"].append(
        {
            "sequence": len(document["history"]),
            "from": current,
            "to": to_state,
            "reason": str(reason or "").strip(),
            "details": _canonical_json_value(dict(details or {})),
        }
    )
    assert_valid_run_state(document)
    return document


def with_run_findings(
    state: Mapping[str, Any],
    *,
    limitations: Iterable[str] = (),
    review_reasons: Iterable[str] = (),
    errors: Iterable[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Attach canonical findings without adding non-deterministic transition history."""

    assert_valid_run_state(state)
    document = copy.deepcopy(dict(state))
    document["limitations"] = sorted({str(value).strip() for value in limitations if str(value).strip()})
    document["review_reasons"] = sorted(
        {str(value).strip() for value in review_reasons if str(value).strip()}
    )
    document["errors"] = sorted(
        (_canonical_json_value(dict(error)) for error in errors),
        key=lambda item: json.dumps(item, ensure_ascii=False, sort_keys=True),
    )
    assert_valid_run_state(document)
    return document


def _source_status(entry: Mapping[str, Any]) -> str:
    status = str(entry.get("status") or "").strip()
    if status in SOURCE_STATUSES:
        return status
    if status:
        raise RunStateError(f"unknown source status: {status}")
    availability = str(entry.get("availability") or "").strip()
    if availability == "available":
        try:
            hits = int(entry.get("hits") or 0)
        except (TypeError, ValueError):
            hits = 0
        return "success" if hits else "zero-results"
    if availability == "partial":
        return "partial"
    if availability == "unavailable":
        return "failed"
    return "not-configured"


def _completion_error(value: str | Mapping[str, Any]) -> dict[str, Any]:
    if isinstance(value, Mapping):
        error = dict(value)
        error["message"] = str(error.get("message") or error.get("error") or "completion error")
        return _canonical_json_value(error)
    return {"code": "completion-failed", "type": "CompletionError", "message": str(value)}


def assess_completion(
    mode: str,
    source_statuses: Sequence[Mapping[str, Any]],
    *,
    record_count: int = 0,
    missing_seeds: Iterable[str] = (),
    unresolved_reviews: int = 0,
    critical_errors: Iterable[str | Mapping[str, Any]] = (),
) -> CompletionAssessment:
    """Classify completion using explicit sources, recall gaps, and review gates."""

    mode = str(mode).strip().lower()
    if mode not in {"quick", "systematic"}:
        raise RunStateError("mode must be quick or systematic")
    if record_count < 0 or unresolved_reviews < 0:
        raise RunStateError("record_count and unresolved_reviews must be non-negative")

    errors = tuple(_completion_error(error) for error in critical_errors)
    if errors:
        return CompletionAssessment("failed", errors=errors)

    active: list[tuple[Mapping[str, Any], str]] = []
    required_failures: list[str] = []
    limitations: list[str] = []
    for entry in source_statuses:
        status = _source_status(entry)
        source = str(entry.get("source") or "unknown source").strip()
        required = bool(entry.get("required", mode == "systematic" and status not in {"skipped", "not-configured"}))
        if status in {"skipped", "not-configured"}:
            if required:
                limitation = f"{source}: {status}"
                limitations.append(limitation)
                required_failures.append(limitation)
            elif mode == "systematic" and entry.get("role") == "import":
                limitations.append(f"{source}: not provided for systematic coverage")
            continue
        active.append((entry, status))
        if status in {"partial", "failed"}:
            limitations.append(f"{source}: {status}")
            if required:
                required_failures.append(f"{source}: {status}")

    usable = [status for _, status in active if status in {"success", "zero-results", "partial"}]
    if not active:
        return CompletionAssessment(
            "incomplete",
            limitations=tuple(sorted(set(limitations or ["no acquisition source was run"]))),
        )
    if not usable and record_count == 0:
        source_errors = tuple(
            {
                "code": "source-failed",
                "type": "SourceError",
                "message": f"{entry.get('source', 'unknown source')}: {status}",
            }
            for entry, status in active
        )
        return CompletionAssessment("failed", limitations=tuple(sorted(limitations)), errors=source_errors)
    if mode == "systematic" and required_failures:
        return CompletionAssessment("incomplete", limitations=tuple(sorted(set(required_failures))))

    normalized_seeds = [str(seed).strip() for seed in missing_seeds if str(seed).strip()]
    review_reasons = [f"seed not recalled: {seed}" for seed in normalized_seeds]
    if unresolved_reviews:
        review_reasons.append(f"{unresolved_reviews} unresolved human-review record(s)")
    if review_reasons:
        return CompletionAssessment(
            "review-required",
            limitations=tuple(sorted(set(limitations))),
            review_reasons=tuple(sorted(set(review_reasons))),
        )
    if limitations:
        return CompletionAssessment("complete-with-limitations", limitations=tuple(sorted(set(limitations))))
    return CompletionAssessment("complete")


def load_run_state(path: Path | str) -> dict[str, Any]:
    state = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(state, dict):
        raise RunStateError("run-state root must be an object")
    assert_valid_run_state(state)
    return state


def save_run_state(path: Path | str, state: Mapping[str, Any]) -> Path:
    """Atomically persist canonical JSON after validating the complete state history."""

    assert_valid_run_state(state)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=target.parent, prefix=".run-state-", delete=False
        ) as handle:
            temporary = Path(handle.name)
            json.dump(state, handle, ensure_ascii=False, sort_keys=True, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
    return target
