"""Deterministic Search Protocol 1.0 helpers for Finder.

The language model proposes an intake. This module owns normalization, query
compilation, protocol identity, confirmation, and execution gates so those
contract-sensitive operations do not depend on model memory.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import tempfile
from typing import Any, Iterable, Mapping, Sequence


PROTOCOL_VERSION = "1.0"
PROTOCOL_ID_PREFIX = "sp1-"
PROTOCOL_STATUSES = ("draft", "confirmed")
MODES = ("quick", "systematic", "import")
WORKFLOWS = (
    "quick-search",
    "systematic-search",
    "import-and-screen",
    "recall-and-gap-check",
)
JOURNAL_POOL_MODES = ("strict-and-supplement", "strict-only")
RANKING_MODES = ("relevance", "latest", "citations", "composite", "seed-similarity")
SOURCE_TIERS = ("T1", "T2", "T3", "manual")
SOURCE_ROLES = ("primary", "verification", "fallback", "import", "manual-access")
CONFIRMATION_KINDS = ("implicit-quick", "explicit")

IDENTITY_EXCLUDED_FIELDS = frozenset({"protocol_id", "status", "confirmation"})
SCIENTIFIC_LIST_FIELDS = (
    "battery_chemistries",
    "materials",
    "system_levels",
    "operating_conditions",
    "interventions",
    "outcomes",
    "evidence_types",
    "study_designs",
    "inclusion_criteria",
    "exclusion_criteria",
    "assumptions",
    "unresolved_questions",
)


class ProtocolError(ValueError):
    """Raised when a protocol cannot pass a lifecycle gate."""


@dataclass(frozen=True)
class ProtocolIssue:
    """One stable, machine-readable protocol validation issue."""

    path: str
    code: str
    message: str


def _clean_text(value: Any) -> str:
    return " ".join(str(value or "").split())


def _unique_strings(value: Any) -> list[str]:
    if value is None:
        raw: Iterable[Any] = ()
    elif isinstance(value, str):
        raw = (value,)
    elif isinstance(value, Iterable) and not isinstance(value, Mapping):
        raw = value
    else:
        raw = (value,)
    values: dict[str, str] = {}
    for item in raw:
        text = _clean_text(item)
        if text:
            values.setdefault(text.casefold(), text)
    return [values[key] for key in sorted(values)]


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _normal_doi(value: Any) -> str:
    doi = _clean_text(value).casefold()
    doi = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", doi)
    return doi.rstrip(".,;)")


def _normalize_concept_groups(value: Any) -> dict[str, list[dict[str, Any]]]:
    raw = value if isinstance(value, Mapping) else {}
    normalized: dict[str, list[dict[str, Any]]] = {}
    for group_kind in ("required", "optional", "exclude"):
        groups: list[dict[str, Any]] = []
        entries = raw.get(group_kind, [])
        if isinstance(entries, Mapping):
            entries = [
                {"name": name, "terms": terms}
                for name, terms in entries.items()
            ]
        if not isinstance(entries, Sequence) or isinstance(entries, (str, bytes)):
            entries = []
        for index, entry in enumerate(entries):
            if isinstance(entry, str):
                name = f"{group_kind}-{index + 1}"
                terms = [entry]
            elif isinstance(entry, Mapping):
                name = _clean_text(entry.get("name")) or f"{group_kind}-{index + 1}"
                terms = _unique_strings(entry.get("terms", entry.get("synonyms", [])))
            else:
                continue
            if terms:
                groups.append({"name": name, "terms": terms})
        groups.sort(key=lambda item: (item["name"].casefold(), [term.casefold() for term in item["terms"]]))
        normalized[group_kind] = groups
    return normalized


def _query_term(term: str) -> str:
    return '"' + term.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _query_group(group: Mapping[str, Any]) -> str:
    terms = [_query_term(term) for term in _unique_strings(group.get("terms", []))]
    if not terms:
        return ""
    return terms[0] if len(terms) == 1 else f"({' OR '.join(terms)})"


def compile_queries(concept_groups: Mapping[str, Any]) -> list[str]:
    """Compile concept groups with OR within groups and AND across groups.

    Exclude groups are intentionally omitted: Finder applies them during
    metadata screening so a source's query language cannot change semantics.
    """

    normalized = _normalize_concept_groups(concept_groups)
    required = [clause for group in normalized["required"] if (clause := _query_group(group))]
    optional = [clause for group in normalized["optional"] if (clause := _query_group(group))]
    base = " AND ".join(required)
    queries: list[str] = []
    if base:
        queries.append(base)
        queries.extend(f"{base} AND {clause}" for clause in optional)
    else:
        queries.extend(optional)
    return list(dict.fromkeys(queries))


def _normalize_source_roles(value: Any, mode: str) -> list[dict[str, Any]]:
    entries = value if isinstance(value, Sequence) and not isinstance(value, (str, bytes)) else []
    if not entries and mode == "import":
        entries = [
            {"source": "User import", "tier": "T3", "role": "import", "required": True},
        ]
    elif not entries:
        entries = [
            {"source": "OpenAlex", "tier": "T1", "role": "primary", "required": True},
            {"source": "Crossref", "tier": "T1", "role": "verification", "required": True},
        ]
    roles: list[dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        source = _clean_text(entry.get("source"))
        if not source:
            continue
        roles.append(
            {
                "source": source,
                "tier": _clean_text(entry.get("tier")) or "T1",
                "role": _clean_text(entry.get("role")) or "primary",
                "required": bool(entry.get("required", False)),
            }
        )
    roles.sort(key=lambda item: (item["tier"], item["source"].casefold(), item["role"]))
    return roles


def _normalize_seed_papers(value: Any) -> list[dict[str, str]]:
    entries = value if isinstance(value, Sequence) and not isinstance(value, (str, bytes)) else []
    seeds: dict[str, dict[str, str]] = {}
    for entry in entries:
        if isinstance(entry, str):
            entry = {"doi": entry}
        if not isinstance(entry, Mapping):
            continue
        seed = {
            "doi": _normal_doi(entry.get("doi")),
            "title": _clean_text(entry.get("title")),
            "first_author": _clean_text(entry.get("first_author")),
            "year": _clean_text(entry.get("year")),
        }
        if not seed["doi"] and not seed["title"]:
            continue
        key = seed["doi"] or f"{seed['title'].casefold()}|{seed['first_author'].casefold()}"
        seeds.setdefault(key, seed)
    return [seeds[key] for key in sorted(seeds)]


def _normalize_input_files(value: Any, base_dir: Path | None) -> tuple[list[dict[str, Any]], list[str]]:
    entries = value if isinstance(value, Sequence) and not isinstance(value, (str, bytes)) else []
    files: list[dict[str, Any]] = []
    missing: list[str] = []
    for entry in entries:
        supplied = entry if isinstance(entry, Mapping) else {"path": entry}
        display_path = _clean_text(supplied.get("path"))
        if not display_path:
            continue
        filesystem_path = Path(display_path).expanduser()
        if not filesystem_path.is_absolute() and base_dir is not None:
            filesystem_path = base_dir / filesystem_path
        filesystem_path = filesystem_path.resolve(strict=False)
        digest = _clean_text(supplied.get("sha256"))
        size = supplied.get("size_bytes")
        if filesystem_path.is_file():
            digest = _sha256_file(filesystem_path)
            size = filesystem_path.stat().st_size
        elif not digest:
            missing.append(f"Input file is unavailable and has no supplied hash: {display_path}")
        record = {"path": str(filesystem_path), "sha256": digest, "size_bytes": int(size or 0)}
        files.append(record)
    files.sort(key=lambda item: item["path"].casefold())
    return files, missing


def resolve_input_files(
    protocol: Mapping[str, Any], *, verify: bool = True
) -> tuple[Path, ...]:
    """Return canonical protocol input paths and optionally verify identity.

    Search Protocol 1.0 persists canonical absolute local paths. This helper is
    the only execution boundary Finder needs: it is independent of the current
    working directory and output directory and detects a file changed after
    protocol confirmation.
    """

    files = protocol.get("input_files")
    if not isinstance(files, list):
        raise ProtocolError("input_files must be an array")
    resolved: list[Path] = []
    for index, item in enumerate(files):
        if not isinstance(item, Mapping):
            raise ProtocolError(f"input_files[{index}] must be an object")
        raw_path = _clean_text(item.get("path"))
        path = Path(raw_path).expanduser()
        if not raw_path or not path.is_absolute():
            raise ProtocolError(f"input_files[{index}].path must be an absolute path")
        path = path.resolve(strict=False)
        if verify:
            if not path.is_file():
                raise ProtocolError(f"input file is unavailable: {path}")
            expected_size = item.get("size_bytes")
            if not isinstance(expected_size, int) or isinstance(expected_size, bool):
                raise ProtocolError(f"input_files[{index}].size_bytes must be an integer")
            if path.stat().st_size != expected_size:
                raise ProtocolError(f"input file size changed after planning: {path}")
            expected_hash = _clean_text(item.get("sha256"))
            if not re.fullmatch(r"[0-9a-f]{64}", expected_hash):
                raise ProtocolError(f"input_files[{index}].sha256 must be a lowercase SHA-256 digest")
            if _sha256_file(path) != expected_hash:
                raise ProtocolError(f"input file content changed after planning: {path}")
        resolved.append(path)
    return tuple(resolved)


def _normalize_policy_versions(intake: Mapping[str, Any], base_dir: Path | None) -> dict[str, str]:
    policies = intake.get("policy_versions", {})
    normalized = {
        _clean_text(key): _clean_text(value)
        for key, value in policies.items()
        if _clean_text(key) and _clean_text(value)
    } if isinstance(policies, Mapping) else {}
    for field, key in (
        ("journal_profile", "journal_pool_sha256"),
        ("warning_profile", "warning_profile_sha256"),
        ("warning_policy", "warning_policy_sha256"),
    ):
        raw_path = _clean_text(intake.get(field))
        if not raw_path:
            continue
        path = Path(raw_path).expanduser()
        if not path.is_absolute() and base_dir is not None:
            path = base_dir / path
        if path.is_file():
            normalized[key] = _sha256_file(path)
    return {key: normalized[key] for key in sorted(normalized)}


def _normalize_year_range(value: Any) -> dict[str, int | None]:
    value = value if isinstance(value, Mapping) else {}
    result: dict[str, int | None] = {"from": None, "to": None}
    for key in result:
        raw = value.get(key)
        if raw not in (None, ""):
            try:
                result[key] = int(raw)
            except (TypeError, ValueError):
                result[key] = None
    return result


def _normalize_pagination(value: Any, mode: str) -> dict[str, int]:
    value = value if isinstance(value, Mapping) else {}
    defaults = {"limit": 50, "per_page": 50, "max_pages": 1}
    if mode == "systematic":
        defaults = {"limit": 500, "per_page": 100, "max_pages": 5}
    result: dict[str, int] = {}
    for key, default in defaults.items():
        try:
            result[key] = int(value.get(key, default))
        except (TypeError, ValueError):
            result[key] = default
    return result


def _normalize_stopping(value: Any, mode: str) -> dict[str, Any]:
    value = value if isinstance(value, Mapping) else {}
    rule = _clean_text(value.get("rule")) or (
        "configured-pages-and-seed-accounting" if mode == "systematic" else "configured-limit"
    )
    try:
        max_stagnant_rounds = int(value.get("max_stagnant_rounds", 2))
    except (TypeError, ValueError):
        max_stagnant_rounds = 2
    return {"rule": rule, "max_stagnant_rounds": max_stagnant_rounds}


def substantive_protocol(protocol: Mapping[str, Any]) -> dict[str, Any]:
    """Return the exact payload covered by protocol identity and confirmation."""

    return {
        key: deepcopy(value)
        for key, value in protocol.items()
        if key not in IDENTITY_EXCLUDED_FIELDS
    }


def canonical_protocol_hash(protocol: Mapping[str, Any]) -> str:
    """Return the full SHA-256 hash of the substantive protocol payload."""

    return _sha256_bytes(_canonical_json(substantive_protocol(protocol)).encode("utf-8"))


def protocol_id_for(protocol: Mapping[str, Any]) -> str:
    return PROTOCOL_ID_PREFIX + canonical_protocol_hash(protocol)[:20]


def normalize_intake(
    intake: Mapping[str, Any],
    *,
    base_dir: str | Path | None = None,
    implicit_quick_confirmation: bool = True,
) -> dict[str, Any]:
    """Normalize an LLM/user intake into Search Protocol 1.0.

    Caller-supplied compiled queries, identity, status, and confirmation are
    ignored. This prevents unvalidated model output from becoming executable.
    """

    if not isinstance(intake, Mapping):
        raise ProtocolError("intake must be a JSON object")
    base = Path(base_dir) if base_dir is not None else None
    mode = _clean_text(intake.get("mode")) or "quick"
    workflow = _clean_text(intake.get("workflow")) or {
        "quick": "quick-search",
        "systematic": "systematic-search",
        "import": "import-and-screen",
    }.get(mode, "quick-search")
    question = _clean_text(intake.get("research_question", intake.get("question")))
    concept_groups = _normalize_concept_groups(intake.get("concept_groups", {}))
    if not concept_groups["required"] and question and mode == "quick":
        concept_groups["required"] = [{"name": "research-question", "terms": [question]}]

    input_files, missing_files = _normalize_input_files(
        intake.get("input_files", intake.get("inputs", [])), base
    )
    unresolved = _unique_strings(intake.get("unresolved_questions", []))
    unresolved.extend(item for item in missing_files if item not in unresolved)
    if not question:
        unresolved.append("Research question is missing.")
    if not concept_groups["required"] and not concept_groups["optional"]:
        unresolved.append("At least one searchable concept group is missing.")

    protocol: dict[str, Any] = {
        "protocol_version": PROTOCOL_VERSION,
        "protocol_id": "",
        "status": "draft",
        "mode": mode,
        "workflow": workflow,
        "research_question": question,
        "battery_chemistries": _unique_strings(intake.get("battery_chemistries", [])),
        "materials": _unique_strings(intake.get("materials", [])),
        "system_levels": _unique_strings(intake.get("system_levels", [])),
        "operating_conditions": _unique_strings(intake.get("operating_conditions", [])),
        "interventions": _unique_strings(intake.get("interventions", [])),
        "outcomes": _unique_strings(intake.get("outcomes", [])),
        "evidence_types": _unique_strings(intake.get("evidence_types", [])),
        "study_designs": _unique_strings(intake.get("study_designs", [])),
        "inclusion_criteria": _unique_strings(intake.get("inclusion_criteria", [])),
        "exclusion_criteria": _unique_strings(intake.get("exclusion_criteria", [])),
        "year_range": _normalize_year_range(intake.get("year_range", {})),
        "journal_pool_mode": _clean_text(intake.get("journal_pool_mode")) or "strict-and-supplement",
        "concept_groups": concept_groups,
        "compiled_queries": compile_queries(concept_groups),
        "source_roles": _normalize_source_roles(intake.get("source_roles", []), mode),
        "seed_papers": _normalize_seed_papers(intake.get("seed_papers", [])),
        "ranking": _clean_text(intake.get("ranking")) or "composite",
        "pagination": _normalize_pagination(intake.get("pagination", {}), mode),
        "stopping": _normalize_stopping(intake.get("stopping", {}), mode),
        "input_files": input_files,
        "policy_versions": _normalize_policy_versions(intake, base),
        "assumptions": _unique_strings(intake.get("assumptions", [])),
        "unresolved_questions": _unique_strings(unresolved),
        "confirmation": None,
    }
    protocol["protocol_id"] = protocol_id_for(protocol)
    issues = validate_protocol(protocol)
    if issues:
        raise ProtocolError(_format_issues(issues))
    if mode == "quick" and implicit_quick_confirmation:
        return confirm_protocol(protocol, kind="implicit-quick")
    return protocol


def validate_protocol(
    protocol: Mapping[str, Any], *, require_runnable: bool = False
) -> tuple[ProtocolIssue, ...]:
    """Validate Search Protocol 1.0 without external dependencies."""

    issues: list[ProtocolIssue] = []
    if not isinstance(protocol, Mapping):
        return (ProtocolIssue("$", "invalid-type", "protocol must be a JSON object"),)

    def enum(path: str, allowed: Sequence[str]) -> None:
        if protocol.get(path) not in allowed:
            issues.append(ProtocolIssue(path, "invalid-enum", f"{path} must be one of: {', '.join(allowed)}"))

    if protocol.get("protocol_version") != PROTOCOL_VERSION:
        issues.append(ProtocolIssue("protocol_version", "unsupported-version", f"protocol_version must be {PROTOCOL_VERSION}"))
    enum("status", PROTOCOL_STATUSES)
    enum("mode", MODES)
    enum("workflow", WORKFLOWS)
    enum("journal_pool_mode", JOURNAL_POOL_MODES)
    enum("ranking", RANKING_MODES)

    for field in ("research_question", "protocol_id"):
        if not isinstance(protocol.get(field), str):
            issues.append(ProtocolIssue(field, "invalid-type", f"{field} must be a string"))
    for field in SCIENTIFIC_LIST_FIELDS:
        if not isinstance(protocol.get(field), list) or not all(isinstance(item, str) for item in protocol.get(field, [])):
            issues.append(ProtocolIssue(field, "invalid-type", f"{field} must be an array of strings"))

    year_range = protocol.get("year_range")
    if not isinstance(year_range, Mapping):
        issues.append(ProtocolIssue("year_range", "invalid-type", "year_range must be an object"))
    else:
        for key in ("from", "to"):
            year = year_range.get(key)
            if year is not None and (not isinstance(year, int) or isinstance(year, bool) or not 1900 <= year <= 2100):
                issues.append(ProtocolIssue(f"year_range.{key}", "invalid-year", "year must be null or an integer from 1900 to 2100"))
        if isinstance(year_range.get("from"), int) and isinstance(year_range.get("to"), int) and year_range["from"] > year_range["to"]:
            issues.append(ProtocolIssue("year_range", "invalid-range", "year_range.from must not exceed year_range.to"))

    concepts = protocol.get("concept_groups")
    if not isinstance(concepts, Mapping):
        issues.append(ProtocolIssue("concept_groups", "invalid-type", "concept_groups must be an object"))
    else:
        for kind in ("required", "optional", "exclude"):
            groups = concepts.get(kind)
            if not isinstance(groups, list):
                issues.append(ProtocolIssue(f"concept_groups.{kind}", "invalid-type", f"concept_groups.{kind} must be an array"))
                continue
            for index, group in enumerate(groups):
                path = f"concept_groups.{kind}[{index}]"
                if not isinstance(group, Mapping) or not _clean_text(group.get("name")):
                    issues.append(ProtocolIssue(path, "invalid-group", "concept group requires a name"))
                elif not isinstance(group.get("terms"), list) or not group["terms"] or not all(isinstance(term, str) and _clean_text(term) for term in group["terms"]):
                    issues.append(ProtocolIssue(path + ".terms", "invalid-terms", "concept group requires non-empty string terms"))

    compiled = protocol.get("compiled_queries")
    if not isinstance(compiled, list) or not all(isinstance(query, str) and query for query in compiled):
        issues.append(ProtocolIssue("compiled_queries", "invalid-type", "compiled_queries must be an array of non-empty strings"))
    elif protocol.get("mode") != "import" and not compiled:
        issues.append(ProtocolIssue("compiled_queries", "required-value", "search protocols require at least one compiled query"))
    elif isinstance(concepts, Mapping) and compiled != compile_queries(concepts):
        issues.append(ProtocolIssue("compiled_queries", "query-mismatch", "compiled_queries do not match concept_groups"))

    roles = protocol.get("source_roles")
    if not isinstance(roles, list) or not roles:
        issues.append(ProtocolIssue("source_roles", "required-value", "source_roles must contain at least one source"))
    else:
        for index, role in enumerate(roles):
            path = f"source_roles[{index}]"
            if not isinstance(role, Mapping):
                issues.append(ProtocolIssue(path, "invalid-type", "source role must be an object"))
                continue
            if role.get("tier") not in SOURCE_TIERS:
                issues.append(ProtocolIssue(path + ".tier", "invalid-enum", "invalid source tier"))
            if role.get("role") not in SOURCE_ROLES:
                issues.append(ProtocolIssue(path + ".role", "invalid-enum", "invalid source role"))
            if not _clean_text(role.get("source")):
                issues.append(ProtocolIssue(path + ".source", "required-value", "source is required"))
            if not isinstance(role.get("required"), bool):
                issues.append(ProtocolIssue(path + ".required", "invalid-type", "required must be boolean"))

    pagination = protocol.get("pagination")
    if not isinstance(pagination, Mapping):
        issues.append(ProtocolIssue("pagination", "invalid-type", "pagination must be an object"))
    else:
        for key in ("limit", "per_page", "max_pages"):
            value = pagination.get(key)
            if not isinstance(value, int) or isinstance(value, bool) or value < 1:
                issues.append(ProtocolIssue(f"pagination.{key}", "invalid-count", f"pagination.{key} must be a positive integer"))

    for field in ("seed_papers", "input_files"):
        if not isinstance(protocol.get(field), list):
            issues.append(ProtocolIssue(field, "invalid-type", f"{field} must be an array"))
    input_files = protocol.get("input_files")
    if isinstance(input_files, list):
        for index, item in enumerate(input_files):
            path = f"input_files[{index}]"
            if not isinstance(item, Mapping):
                issues.append(ProtocolIssue(path, "invalid-type", "input file must be an object"))
                continue
            raw_path = _clean_text(item.get("path"))
            if not raw_path or not Path(raw_path).is_absolute():
                issues.append(ProtocolIssue(path + ".path", "not-absolute", "input file path must be absolute"))
            digest = _clean_text(item.get("sha256"))
            if digest and not re.fullmatch(r"[0-9a-f]{64}", digest):
                issues.append(ProtocolIssue(path + ".sha256", "invalid-hash", "sha256 must be empty or a lowercase SHA-256 digest"))
            size = item.get("size_bytes")
            if not isinstance(size, int) or isinstance(size, bool) or size < 0:
                issues.append(ProtocolIssue(path + ".size_bytes", "invalid-size", "size_bytes must be a non-negative integer"))
    if not isinstance(protocol.get("policy_versions"), Mapping):
        issues.append(ProtocolIssue("policy_versions", "invalid-type", "policy_versions must be an object"))
    if not isinstance(protocol.get("stopping"), Mapping):
        issues.append(ProtocolIssue("stopping", "invalid-type", "stopping must be an object"))

    expected_id = protocol_id_for(protocol)
    if protocol.get("protocol_id") != expected_id:
        issues.append(ProtocolIssue("protocol_id", "identity-mismatch", f"protocol_id must be {expected_id}"))

    confirmation = protocol.get("confirmation")
    if confirmation is not None:
        if not isinstance(confirmation, Mapping):
            issues.append(ProtocolIssue("confirmation", "invalid-type", "confirmation must be null or an object"))
        else:
            if confirmation.get("kind") not in CONFIRMATION_KINDS:
                issues.append(ProtocolIssue("confirmation.kind", "invalid-enum", "invalid confirmation kind"))
            if confirmation.get("protocol_hash") != canonical_protocol_hash(protocol):
                issues.append(ProtocolIssue("confirmation.protocol_hash", "confirmation-mismatch", "confirmation hash does not match the current protocol"))

    if require_runnable:
        if protocol.get("status") != "confirmed":
            issues.append(ProtocolIssue("status", "not-confirmed", "protocol is not confirmed"))
        if not isinstance(confirmation, Mapping):
            issues.append(ProtocolIssue("confirmation", "missing-confirmation", "confirmed protocol requires a confirmation record"))
        if protocol.get("mode") == "systematic":
            if protocol.get("unresolved_questions"):
                issues.append(ProtocolIssue("unresolved_questions", "unresolved-boundary", "systematic protocol has unresolved questions"))
            if isinstance(confirmation, Mapping) and confirmation.get("kind") != "explicit":
                issues.append(ProtocolIssue("confirmation.kind", "explicit-required", "systematic protocol requires explicit confirmation"))
    return tuple(issues)


def _format_issues(issues: Iterable[ProtocolIssue]) -> str:
    return "; ".join(f"{issue.path}: {issue.message}" for issue in issues)


def confirm_protocol(protocol: Mapping[str, Any], *, kind: str = "explicit") -> dict[str, Any]:
    """Return a confirmed copy tied to the current canonical protocol hash."""

    if kind not in CONFIRMATION_KINDS:
        raise ProtocolError(f"confirmation kind must be one of: {', '.join(CONFIRMATION_KINDS)}")
    issues = validate_protocol(protocol)
    if issues:
        raise ProtocolError(_format_issues(issues))
    if protocol.get("mode") == "systematic":
        if kind != "explicit":
            raise ProtocolError("systematic protocol requires explicit confirmation")
        if protocol.get("unresolved_questions"):
            raise ProtocolError("systematic protocol cannot be confirmed while unresolved questions remain")
    confirmed = deepcopy(dict(protocol))
    confirmed["status"] = "confirmed"
    confirmed["confirmation"] = {
        "kind": kind,
        "protocol_hash": canonical_protocol_hash(confirmed),
    }
    issues = validate_protocol(confirmed, require_runnable=True)
    if issues:
        raise ProtocolError(_format_issues(issues))
    return confirmed


def assert_runnable(protocol: Mapping[str, Any]) -> None:
    """Raise ProtocolError unless identity and confirmation gates are current."""

    issues = validate_protocol(protocol, require_runnable=True)
    if issues:
        raise ProtocolError(_format_issues(issues))


def load_protocol(path: str | Path, *, require_runnable: bool = False) -> dict[str, Any]:
    """Load and validate a Search Protocol JSON document."""

    with Path(path).open(encoding="utf-8") as handle:
        protocol = json.load(handle)
    issues = validate_protocol(protocol, require_runnable=require_runnable)
    if issues:
        raise ProtocolError(_format_issues(issues))
    return protocol


def save_protocol(path: str | Path, protocol: Mapping[str, Any], *, require_runnable: bool = False) -> Path:
    """Validate and atomically write a Search Protocol JSON document."""

    issues = validate_protocol(protocol, require_runnable=require_runnable)
    if issues:
        raise ProtocolError(_format_issues(issues))
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(protocol, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=destination.parent, prefix=destination.name + ".", delete=False
    ) as handle:
        handle.write(content)
        temporary = Path(handle.name)
    temporary.replace(destination)
    return destination


__all__ = [
    "CONFIRMATION_KINDS",
    "JOURNAL_POOL_MODES",
    "MODES",
    "PROTOCOL_VERSION",
    "ProtocolError",
    "ProtocolIssue",
    "WORKFLOWS",
    "assert_runnable",
    "canonical_protocol_hash",
    "compile_queries",
    "confirm_protocol",
    "load_protocol",
    "normalize_intake",
    "protocol_id_for",
    "resolve_input_files",
    "save_protocol",
    "substantive_protocol",
    "validate_protocol",
]
