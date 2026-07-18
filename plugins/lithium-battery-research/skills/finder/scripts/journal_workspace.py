#!/usr/bin/env python3
"""Deterministic project-local journal profile workspace primitives.

The module performs no network requests. Callers may inject a resolver that
maps incomplete journal identity input to a deterministic journal/ISSN pair.
"""

from __future__ import annotations

import csv
from datetime import date, timedelta
import hashlib
import io
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Any, Callable, Mapping, Sequence

import journal_profile


WORKSPACE_RELATIVE = Path(".lithium-battery-research") / "journals"
STATE_FILENAME = "workspace.json"
ACTIVE_PROFILE_FILENAME = "active-profile.json"
WORKSPACE_SCHEMA_VERSION = "1.0"
DECISIONS = ("keep", "prefer", "remove", "pending")
PRIORITIES = ("default", "preferred")
REVIEW_SOURCE_FIELDS = (
    "journal", "issn", "priority", "active", "topic_tags", "origin", "decision"
)
DECISION_IMPORT_FIELDS = ("journal", "issn", "decision", "priority", "reason")
PROFILE_FIELDS = ("journal", "issn", "priority", "active", "topic_tags", "origin")
MAX_CSV_BYTES = 1024 * 1024
MAX_CSV_ROWS = 1000
MAX_CELL_LENGTH = 4096

IdentityResolver = Callable[[str, str], Mapping[str, Any] | None]


class JournalWorkspaceError(ValueError):
    """Raised when workspace state or a requested transition is invalid."""


def _clean(value: Any) -> str:
    return " ".join(str(value or "").split())


def _safe_user_text(value: Any, *, field: str) -> str:
    text = _clean(value)
    if len(text) > MAX_CELL_LENGTH:
        raise JournalWorkspaceError(f"{field} is too long")
    if text.startswith(("=", "+", "-", "@")):
        raise JournalWorkspaceError(f"{field} contains unsafe spreadsheet text")
    return text


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _hash(value: Any) -> str:
    digest = hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()
    return journal_profile.PROFILE_HASH_PREFIX + digest


def workspace_dir(project_root: str | Path) -> Path:
    return Path(project_root).expanduser().resolve() / WORKSPACE_RELATIVE


def _state_path(project_root: str | Path) -> Path:
    return workspace_dir(project_root) / STATE_FILENAME


def _write_json_atomic(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete=False
    ) as handle:
        temporary = Path(handle.name)
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def _write_csv_atomic(path: Path, fields: Sequence[str], rows: Sequence[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", newline="", dir=path.parent,
        prefix=f".{path.name}.", delete=False,
    ) as handle:
        temporary = Path(handle.name)
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def _v1_1_row(row: Mapping[str, Any]) -> dict[str, str]:
    if "priority" in row:
        priority = _clean(row.get("priority"))
        origin = _clean(row.get("origin")) or "profile"
    else:
        priority = "preferred" if row.get("journal_tier") == "strict" else "default"
        origin = "legacy-profile"
    return {
        "journal": _clean(row.get("journal")),
        "issn": journal_profile.normalize_issn(row.get("issn")),
        "priority": priority,
        "active": _clean(row.get("active")) or "true",
        "topic_tags": _clean(row.get("topic_tags")),
        "origin": origin,
    }


def _entry_from_row(row: Mapping[str, Any], *, decision: str = "pending") -> dict[str, str]:
    entry = _v1_1_row(row)
    entry.update({"decision": decision, "reason": "", "identity_status": "resolved"})
    return entry


def _validate_entry(entry: Mapping[str, Any], number: int) -> list[str]:
    errors: list[str] = []
    required = set(PROFILE_FIELDS) | {"decision", "reason", "identity_status"}
    if set(entry) != required:
        return [f"entry {number}: fields do not match the workspace contract"]
    decision = entry.get("decision")
    if decision not in DECISIONS:
        errors.append(f"entry {number}: invalid decision")
    if entry.get("priority") not in PRIORITIES:
        errors.append(f"entry {number}: invalid priority")
    if entry.get("active") not in {"true", "false"}:
        errors.append(f"entry {number}: active must be true or false")
    if entry.get("identity_status") not in {"resolved", "pending"}:
        errors.append(f"entry {number}: invalid identity status")
    if entry.get("identity_status") == "resolved":
        if not journal_profile.normalize_title(entry.get("journal")):
            errors.append(f"entry {number}: journal is required")
        if not journal_profile.is_valid_issn(entry.get("issn")):
            errors.append(f"entry {number}: valid ISSN is required")
    return errors


def _validate_state(state: Mapping[str, Any]) -> None:
    if set(state) != {"schema_version", "base", "entries"}:
        raise JournalWorkspaceError("workspace state has unexpected fields")
    if state.get("schema_version") != WORKSPACE_SCHEMA_VERSION:
        raise JournalWorkspaceError("unsupported workspace schema version")
    base = state.get("base")
    if not isinstance(base, Mapping) or set(base) != {
        "profile_id", "profile_version", "profile_hash", "as_of", "review_due"
    }:
        raise JournalWorkspaceError("workspace base identity is invalid")
    entries = state.get("entries")
    if not isinstance(entries, list) or len(entries) > MAX_CSV_ROWS:
        raise JournalWorkspaceError("workspace entries are invalid or exceed the limit")
    errors: list[str] = []
    titles: dict[str, int] = {}
    issns: dict[str, int] = {}
    for number, entry in enumerate(entries, start=1):
        if not isinstance(entry, Mapping):
            errors.append(f"entry {number}: must be an object")
            continue
        errors.extend(_validate_entry(entry, number))
        if entry.get("identity_status") != "resolved":
            continue
        title = journal_profile.normalize_title(entry.get("journal"))
        issn = journal_profile.normalize_issn(entry.get("issn"))
        if title in titles:
            errors.append(f"entry {number}: duplicate journal title")
        if issn in issns:
            errors.append(f"entry {number}: duplicate ISSN")
        titles[title] = number
        issns[issn] = number
    if errors:
        raise JournalWorkspaceError("; ".join(errors))


def _load_state(project_root: str | Path) -> dict[str, Any]:
    path = _state_path(project_root)
    if not path.is_file():
        raise JournalWorkspaceError("journal workspace is not initialized")
    if path.stat().st_size > MAX_CSV_BYTES * 2:
        raise JournalWorkspaceError("journal workspace state exceeds the size limit")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise JournalWorkspaceError("journal workspace state is unreadable") from exc
    if not isinstance(value, dict):
        raise JournalWorkspaceError("journal workspace state must be an object")
    _validate_state(value)
    return value


def _save_state(project_root: str | Path, state: Mapping[str, Any]) -> None:
    _validate_state(state)
    _write_json_atomic(_state_path(project_root), state)


def init_workspace(
    project_root: str | Path,
    *,
    base_profile: str | Path = journal_profile.DEFAULT_PROFILE,
) -> dict[str, Any]:
    """Initialize a project workspace from an immutable profile snapshot."""

    path = _state_path(project_root)
    if path.exists():
        raise JournalWorkspaceError("journal workspace is already initialized")
    snapshot = journal_profile.load_snapshot(base_profile)
    errors = journal_profile.validate_snapshot(snapshot)
    if errors:
        raise JournalWorkspaceError("base journal profile is invalid: " + "; ".join(errors))
    state = {
        "schema_version": WORKSPACE_SCHEMA_VERSION,
        "base": {
            "profile_id": snapshot.metadata["profile_id"],
            "profile_version": snapshot.metadata["profile_version"],
            "profile_hash": snapshot.computed_hash,
            "as_of": snapshot.metadata["as_of"],
            "review_due": snapshot.metadata["review_due"],
        },
        "entries": [_entry_from_row(row) for row in snapshot.rows],
    }
    _save_state(project_root, state)
    return workspace_status(project_root)


def workspace_status(
    project_root: str | Path, *, include_provenance: bool = False
) -> dict[str, Any]:
    """Return neutral workspace status; hashes and paths are opt-in."""

    if not _state_path(project_root).is_file():
        return {"initialized": False}
    state = _load_state(project_root)
    decisions = {decision: 0 for decision in DECISIONS}
    unresolved = 0
    for entry in state["entries"]:
        decisions[entry["decision"]] += 1
        unresolved += entry["identity_status"] != "resolved"
    pending = decisions["pending"]
    complete = pending == 0 and unresolved == 0
    changed = any(
        entry["decision"] != "pending" or entry.get("origin") in {"project", "import"}
        for entry in state["entries"]
    )
    review_status = "reviewed" if complete else ("partial" if changed else "unreviewed")
    result: dict[str, Any] = {
        "initialized": True,
        "journal_count": len(state["entries"]),
        "decision_counts": decisions,
        "unresolved_count": unresolved,
        "review_status": review_status,
        "hard_mode_available": complete,
    }
    if include_provenance:
        result["base"] = dict(state["base"])
        result["workspace"] = str(workspace_dir(project_root))
    return result


def _find_entry(
    entries: Sequence[Mapping[str, Any]], *, journal: Any = "", issn: Any = ""
) -> int | None:
    title_key = journal_profile.normalize_title(journal)
    issn_key = journal_profile.normalize_issn(issn)
    title_matches = [
        index for index, entry in enumerate(entries)
        if title_key and journal_profile.normalize_title(entry.get("journal")) == title_key
    ]
    issn_matches = [
        index for index, entry in enumerate(entries)
        if issn_key and journal_profile.normalize_issn(entry.get("issn")) == issn_key
    ]
    if title_key and issn_key:
        exact = sorted(set(title_matches) & set(issn_matches))
        if len(exact) == 1:
            return exact[0]
    if title_matches and issn_matches and title_matches[0] != issn_matches[0]:
        raise JournalWorkspaceError("journal title and ISSN refer to different entries")
    matches = title_matches or issn_matches
    if len(matches) > 1:
        raise JournalWorkspaceError("journal identity is ambiguous")
    return matches[0] if matches else None


def _resolve_identity(
    journal: Any,
    issn: Any,
    *,
    resolver: IdentityResolver | None,
) -> tuple[str, str, str]:
    title = _clean(journal)
    normalized_issn = journal_profile.normalize_issn(issn)
    if title and journal_profile.is_valid_issn(normalized_issn):
        return title, normalized_issn, "resolved"
    resolved = resolver(title, normalized_issn) if resolver is not None else None
    if isinstance(resolved, Mapping):
        title = _clean(resolved.get("journal"))
        normalized_issn = journal_profile.normalize_issn(resolved.get("issn"))
        if title and journal_profile.is_valid_issn(normalized_issn):
            return title, normalized_issn, "resolved"
    return title, normalized_issn, "pending"


def _resolve_with_injected_resolver(
    journal: Any, issn: Any, resolver: IdentityResolver | None
) -> tuple[str, str, str]:
    title = _clean(journal)
    normalized_issn = journal_profile.normalize_issn(issn)
    resolved = resolver(title, normalized_issn) if resolver is not None else None
    if isinstance(resolved, Mapping):
        title = _clean(resolved.get("journal"))
        normalized_issn = journal_profile.normalize_issn(resolved.get("issn"))
        if title and journal_profile.is_valid_issn(normalized_issn):
            return title, normalized_issn, "resolved"
    return title, normalized_issn, "pending"


def add_journal(
    project_root: str | Path,
    *,
    journal: Any = "",
    issn: Any = "",
    priority: str = "default",
    topic_tags: Any = "unclassified",
    resolver: IdentityResolver | None = None,
) -> dict[str, Any]:
    """Add one journal; incomplete or conflicting identity remains pending."""

    journal = _safe_user_text(journal, field="journal")
    issn = _safe_user_text(issn, field="ISSN")
    topic_tags = _safe_user_text(topic_tags, field="topic tags")
    if not journal and not issn:
        raise JournalWorkspaceError("journal or ISSN is required")
    if priority not in PRIORITIES:
        raise JournalWorkspaceError("priority must be default or preferred")
    state = _load_state(project_root)
    title, normalized_issn, identity_status = _resolve_identity(
        journal, issn, resolver=resolver
    )
    try:
        existing = _find_entry(state["entries"], journal=title, issn=normalized_issn)
    except JournalWorkspaceError:
        title, normalized_issn, identity_status = _resolve_with_injected_resolver(
            title, normalized_issn, resolver
        )
        try:
            existing = _find_entry(
                state["entries"], journal=title, issn=normalized_issn
            )
        except JournalWorkspaceError:
            identity_status = "pending"
            existing = None
    if existing is not None:
        raise JournalWorkspaceError("journal already exists in the workspace")
    entry = {
        "journal": title,
        "issn": normalized_issn,
        "priority": priority,
        "active": "true",
        "topic_tags": topic_tags or "unclassified",
        "origin": "project",
        "decision": "pending",
        "reason": "",
        "identity_status": identity_status,
    }
    state["entries"].append(entry)
    _save_state(project_root, state)
    return {"journal": title, "issn": normalized_issn, "decision": "pending", "identity_status": identity_status}


def set_decision(
    project_root: str | Path,
    *,
    decision: str,
    journal: Any = "",
    issn: Any = "",
    priority: str | None = None,
    reason: Any = "",
) -> dict[str, Any]:
    """Set one explicit review decision without completing other rows."""

    if decision not in DECISIONS:
        raise JournalWorkspaceError(f"decision must be one of {', '.join(DECISIONS)}")
    if priority is not None and priority not in PRIORITIES:
        raise JournalWorkspaceError("priority must be default or preferred")
    if decision == "pending" and priority is not None:
        raise JournalWorkspaceError("pending preserves prior priority")
    if decision == "prefer" and priority not in {None, "preferred"}:
        raise JournalWorkspaceError("prefer requires preferred priority")
    reason = _safe_user_text(reason, field="reason")
    state = _load_state(project_root)
    index = _find_entry(state["entries"], journal=journal, issn=issn)
    if index is None:
        raise JournalWorkspaceError("journal is not present in the workspace")
    entry = state["entries"][index]
    if entry["identity_status"] != "resolved" and decision != "pending":
        raise JournalWorkspaceError("unresolved journal identity must remain pending")
    entry["decision"] = decision
    entry["reason"] = reason
    if decision == "prefer":
        entry["priority"] = "preferred"
        entry["active"] = "true"
    elif decision == "remove":
        entry["active"] = "false"
    elif decision == "keep":
        if priority is not None:
            entry["priority"] = priority
        entry["active"] = "true"
    _save_state(project_root, state)
    return {
        "journal": entry["journal"],
        "issn": entry["issn"],
        "decision": entry["decision"],
        "priority": entry["priority"],
        "active": entry["active"],
    }


def _safe_import_rows(path: str | Path) -> list[dict[str, str]]:
    source = Path(path).expanduser().resolve()
    if not source.is_file():
        raise JournalWorkspaceError("decision import file does not exist")
    size = source.stat().st_size
    if size > MAX_CSV_BYTES:
        raise JournalWorkspaceError("decision import exceeds the size limit")
    try:
        text = source.read_text(encoding="utf-8-sig")
        reader = csv.DictReader(io.StringIO(text), strict=True)
        if tuple(reader.fieldnames or ()) != DECISION_IMPORT_FIELDS:
            raise JournalWorkspaceError(
                "decision import columns must be journal, issn, decision, priority, reason"
            )
        rows: list[dict[str, str]] = []
        for number, raw in enumerate(reader, start=2):
            if len(rows) >= MAX_CSV_ROWS:
                raise JournalWorkspaceError("decision import exceeds the row limit")
            if None in raw:
                raise JournalWorkspaceError(
                    f"decision import row {number} has surplus columns"
                )
            row = {field: _clean(raw.get(field)) for field in DECISION_IMPORT_FIELDS}
            for field, value in row.items():
                if len(value) > MAX_CELL_LENGTH:
                    raise JournalWorkspaceError(f"decision import row {number} field is too long")
                if value.startswith(("=", "+", "-", "@")):
                    raise JournalWorkspaceError(f"decision import row {number} contains unsafe text")
            rows.append(row)
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        raise JournalWorkspaceError("decision import is not valid bounded UTF-8 CSV") from exc
    return rows


def import_decisions(
    project_root: str | Path,
    source: str | Path,
    *,
    resolver: IdentityResolver | None = None,
) -> dict[str, Any]:
    """Import bounded review decisions, leaving unresolved identity pending."""

    state = _load_state(project_root)
    imported = 0
    pending = 0
    seen: set[int] = set()
    for row in _safe_import_rows(source):
        decision = row["decision"].casefold()
        priority = row["priority"].casefold() or None
        if decision not in DECISIONS:
            raise JournalWorkspaceError("decision import contains an invalid decision")
        if priority is not None and priority not in PRIORITIES:
            raise JournalWorkspaceError("decision import contains an invalid priority")
        try:
            index = _find_entry(state["entries"], journal=row["journal"], issn=row["issn"])
        except JournalWorkspaceError:
            index = None
        if index is None:
            title, normalized_issn, identity_status = _resolve_identity(
                row["journal"], row["issn"], resolver=resolver
            )
            try:
                index = _find_entry(state["entries"], journal=title, issn=normalized_issn)
            except JournalWorkspaceError:
                index = None
                identity_status = "pending"
            if index is None:
                state["entries"].append({
                    "journal": title,
                    "issn": normalized_issn,
                    "priority": priority or "default",
                    "active": "true",
                    "topic_tags": "unclassified",
                    "origin": "import",
                    "decision": "pending",
                    "reason": row["reason"],
                    "identity_status": identity_status,
                })
                index = len(state["entries"]) - 1
        if index in seen:
            raise JournalWorkspaceError("decision import contains duplicate journal identity")
        seen.add(index)
        entry = state["entries"][index]
        if entry["identity_status"] != "resolved" and resolver is not None:
            title, normalized_issn, identity_status = _resolve_with_injected_resolver(
                row["journal"], row["issn"], resolver
            )
            others = state["entries"][:index] + state["entries"][index + 1:]
            try:
                owner = _find_entry(others, journal=title, issn=normalized_issn)
            except JournalWorkspaceError:
                owner = 0
            if identity_status == "resolved" and owner is None:
                entry["journal"] = title
                entry["issn"] = normalized_issn
                entry["identity_status"] = "resolved"
        if entry["identity_status"] != "resolved":
            entry["decision"] = "pending"
            entry["reason"] = row["reason"]
            pending += 1
            continue
        if decision == "pending":
            if priority is not None:
                raise JournalWorkspaceError("pending import decisions cannot change priority")
        elif decision == "prefer":
            if priority not in {None, "preferred"}:
                raise JournalWorkspaceError("prefer import decisions require preferred priority")
            entry["priority"] = "preferred"
            entry["active"] = "true"
        elif decision == "remove":
            entry["active"] = "false"
        else:
            if priority is not None:
                entry["priority"] = priority
            entry["active"] = "true"
        entry["decision"] = decision
        entry["reason"] = row["reason"]
        imported += 1
        pending += decision == "pending"
    _save_state(project_root, state)
    return {"imported_count": imported, "pending_count": pending}


def review_rows(project_root: str | Path) -> tuple[dict[str, str], ...]:
    state = _load_state(project_root)
    return tuple(
        {field: _clean(entry.get(field)) for field in REVIEW_SOURCE_FIELDS}
        for entry in state["entries"]
    )


def export_review(
    project_root: str | Path, destination: str | Path | None = None
) -> dict[str, Any]:
    """Export the stable non-UI review source/session CSV contract."""

    target = (
        Path(destination).expanduser().resolve()
        if destination is not None
        else workspace_dir(project_root) / "review-session.csv"
    )
    rows = review_rows(project_root)
    _write_csv_atomic(target, REVIEW_SOURCE_FIELDS, rows)
    return {"row_count": len(rows), "review_status": workspace_status(project_root)["review_status"]}


def _materialized(state: Mapping[str, Any]) -> tuple[list[dict[str, str]], int]:
    rows: list[dict[str, str]] = []
    unresolved = 0
    for entry in state["entries"]:
        if entry["identity_status"] != "resolved":
            unresolved += 1
            continue
        row = {field: _clean(entry.get(field)) for field in PROFILE_FIELDS}
        rows.append(row)
    rows.sort(
        key=lambda row: (
            journal_profile.normalize_issn(row["issn"]),
            journal_profile.normalize_title(row["journal"]),
        )
    )
    return rows, unresolved


def preview_profile(
    project_root: str | Path, *, filter_mode: str = "ranking-only"
) -> dict[str, Any]:
    """Preview the deterministic result without writing a profile version."""

    if filter_mode not in journal_profile.FILTER_MODES:
        raise JournalWorkspaceError("filter_mode must be hard or ranking-only")
    state = _load_state(project_root)
    status = workspace_status(project_root)
    if filter_mode == "hard" and not status["hard_mode_available"]:
        raise JournalWorkspaceError("hard mode requires a complete reviewed workspace")
    rows, unresolved = _materialized(state)
    counts = {priority: 0 for priority in PRIORITIES}
    active_total = 0
    for row in rows:
        if row["active"] == "true":
            counts[row["priority"]] += 1
            active_total += 1
    return {
        "rows": tuple(rows),
        "journal_count": len(rows),
        "unresolved_count": unresolved,
        "pending_count": status["decision_counts"]["pending"],
        "review_status": status["review_status"],
        "filter_mode": filter_mode,
        "expected_counts": {**counts, "active_total": active_total},
    }


def apply_profile(
    project_root: str | Path,
    *,
    profile_id: str,
    profile_version: str,
    filter_mode: str = "ranking-only",
    as_of: str | None = None,
    review_due: str | None = None,
) -> dict[str, Any]:
    """Write one immutable project profile version and bound provenance."""

    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", profile_id):
        raise JournalWorkspaceError("profile_id must use lowercase kebab-case")
    if not re.fullmatch(r"[0-9]{4}\.[0-9]+", profile_version):
        raise JournalWorkspaceError("profile_version must use YYYY.N format")
    preview = preview_profile(project_root, filter_mode=filter_mode)
    state = _load_state(project_root)
    target = workspace_dir(project_root) / "profiles" / profile_id / profile_version
    if target.exists():
        raise JournalWorkspaceError("project profile version already exists and is immutable")
    try:
        as_of_date = date.fromisoformat(as_of or state["base"]["as_of"])
        if review_due:
            review_due_date = date.fromisoformat(review_due)
        elif as_of:
            review_due_date = as_of_date + timedelta(days=365)
        else:
            review_due_date = date.fromisoformat(state["base"]["review_due"])
    except ValueError as exc:
        raise JournalWorkspaceError("as_of and review_due must be ISO dates") from exc
    if review_due_date <= as_of_date:
        raise JournalWorkspaceError("review_due must be later than as_of")
    rows = list(preview["rows"])
    decisions_payload = [
        {
            "journal": entry["journal"],
            "issn": entry["issn"],
            "decision": entry["decision"],
            "priority": entry["priority"],
            "reason": entry["reason"],
            "identity_status": entry["identity_status"],
        }
        for entry in state["entries"]
    ]
    decisions_payload.sort(
        key=lambda item: (
            journal_profile.normalize_issn(item["issn"]),
            journal_profile.normalize_title(item["journal"]),
            _canonical_json(item),
        )
    )
    metadata: dict[str, Any] = {
        "schema_version": "1.1",
        "profile_id": profile_id,
        "profile_version": profile_version,
        "as_of": as_of_date.isoformat(),
        "review_due": review_due_date.isoformat(),
        "supersedes": state["base"]["profile_id"],
        "journal_pool_file": "journal-pool.csv",
        "candidate_label": "项目自定义期刊范围",
        "filter_mode": filter_mode,
        "review_status": preview["review_status"],
        "pending_count": preview["pending_count"],
        "expected_counts": preview["expected_counts"],
        "provenance": {
            "kind": "project-review",
            "base_profile_hash": state["base"]["profile_hash"],
            "decisions_hash": _hash(decisions_payload),
            "result_hash": journal_profile.compute_rows_hash(rows),
        },
        "profile_hash": "",
    }
    metadata["profile_hash"] = journal_profile.compute_profile_hash(metadata, rows)
    target.mkdir(parents=True, exist_ok=False)
    try:
        _write_csv_atomic(target / "journal-pool.csv", PROFILE_FIELDS, rows)
        _write_json_atomic(target / "journal-profile.json", metadata)
    except Exception:
        for child in target.iterdir():
            child.unlink()
        target.rmdir()
        raise
    snapshot = journal_profile.load_snapshot(target / "journal-profile.json")
    errors = journal_profile.validate_snapshot(snapshot)
    if errors:
        for child in target.iterdir():
            child.unlink()
        target.rmdir()
        raise JournalWorkspaceError("generated project profile is invalid: " + "; ".join(errors))
    try:
        _write_json_atomic(
            workspace_dir(project_root) / ACTIVE_PROFILE_FILENAME,
            {
                "schema_version": "1.0",
                "profile_id": profile_id,
                "profile_version": profile_version,
                "profile_hash": snapshot.computed_hash,
            },
        )
    except OSError:
        for child in target.iterdir():
            child.unlink()
        target.rmdir()
        raise
    return {
        "profile_id": profile_id,
        "profile_version": profile_version,
        "review_status": preview["review_status"],
        "filter_mode": filter_mode,
        "journal_count": len(rows),
    }


def latest_profile_descriptor(project_root: str | Path) -> Path | None:
    """Return the latest valid immutable project profile, if one was applied."""

    profiles_root = workspace_dir(project_root) / "profiles"
    active_path = workspace_dir(project_root) / ACTIVE_PROFILE_FILENAME
    if active_path.is_file():
        try:
            active = json.loads(active_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise JournalWorkspaceError("active project journal profile is unreadable") from exc
        required = {"schema_version", "profile_id", "profile_version", "profile_hash"}
        if not isinstance(active, Mapping) or set(active) != required or active.get("schema_version") != "1.0":
            raise JournalWorkspaceError("active project journal profile pointer is invalid")
        descriptor = (
            profiles_root
            / str(active["profile_id"])
            / str(active["profile_version"])
            / "journal-profile.json"
        )
        try:
            snapshot = journal_profile.load_snapshot(descriptor)
        except (OSError, journal_profile.JournalProfileError) as exc:
            raise JournalWorkspaceError("active project journal profile is unavailable") from exc
        if (
            journal_profile.validate_snapshot(snapshot)
            or snapshot.computed_hash != active["profile_hash"]
            or snapshot.metadata.get("profile_id") != active["profile_id"]
            or snapshot.metadata.get("profile_version") != active["profile_version"]
        ):
            raise JournalWorkspaceError("active project journal profile identity is invalid")
        return descriptor
    if not profiles_root.is_dir():
        return None
    candidates: list[tuple[tuple[int, int], str, Path]] = []
    for descriptor in profiles_root.glob("*/*/journal-profile.json"):
        try:
            snapshot = journal_profile.load_snapshot(descriptor)
            if journal_profile.validate_snapshot(snapshot):
                continue
            year, revision = str(snapshot.metadata["profile_version"]).split(".", 1)
            candidates.append(
                ((int(year), int(revision)), str(snapshot.metadata["profile_id"]), descriptor)
            )
        except (JournalWorkspaceError, journal_profile.JournalProfileError, KeyError, ValueError):
            continue
    if not candidates:
        return None
    return max(candidates, key=lambda item: (item[0], item[1]))[2]


# Concise aliases for integrations that model the workspace as primitives.
status = workspace_status
add = add_journal
init = init_workspace
import_csv = import_decisions
preview = preview_profile
apply = apply_profile
export = export_review
