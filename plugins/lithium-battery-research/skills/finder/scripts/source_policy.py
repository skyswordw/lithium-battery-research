"""Deterministic Finder source roles and coverage strategies.

The helpers describe discovery, verification, fallback, expansion, and import
roles without performing network requests. Runtime source failures remain the
responsibility of ``source_runtime.py``.
"""

from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence


SHARED_DIR = Path(__file__).resolve().parents[3] / "shared"
DEFAULT_SOURCE_POLICIES = SHARED_DIR / "source-policies.json"
SOURCE_POLICY_VERSION = "1.0"
SOURCE_STRATEGIES = ("quick", "enhanced", "systematic")
SOURCE_ROLES = (
    "discovery",
    "metadata-verification",
    "fallback-discovery",
    "citation-expansion",
    "import",
    "manual-access",
)
LEGACY_ROLE_MAP = {
    "primary": "discovery",
    "verification": "metadata-verification",
    "fallback": "fallback-discovery",
    "import": "import",
    "manual-access": "manual-access",
}
DISCOVERY_CONTRIBUTION_ROLES = frozenset(
    {"discovery", "fallback-discovery", "citation-expansion", "import"}
)
AVAILABILITY_HINTS = ("enabled", "skipped", "not-configured", "not-provided")


class SourcePolicyError(ValueError):
    """Raised when a source strategy or policy document is invalid."""


def _clean_text(value: Any) -> str:
    return " ".join(str(value or "").split())


def load_source_policies(path: str | Path = DEFAULT_SOURCE_POLICIES) -> dict[str, Any]:
    with Path(path).open(encoding="utf-8") as handle:
        document = json.load(handle)
    errors = validate_source_policies(document)
    if errors:
        raise SourcePolicyError("invalid source policy: " + "; ".join(errors))
    return document


def validate_source_policies(document: Any) -> list[str]:
    errors: list[str] = []
    if not isinstance(document, Mapping):
        return ["source policy must be an object"]
    if document.get("schema_version") != SOURCE_POLICY_VERSION:
        errors.append(f"schema_version must be {SOURCE_POLICY_VERSION}")
    strategies = document.get("strategies")
    if not isinstance(strategies, Mapping):
        return errors + ["strategies must be an object"]
    if set(strategies) != set(SOURCE_STRATEGIES):
        errors.append(f"strategies must be exactly {', '.join(SOURCE_STRATEGIES)}")
    for strategy in SOURCE_STRATEGIES:
        policy = strategies.get(strategy)
        if not isinstance(policy, Mapping):
            errors.append(f"strategies.{strategy} must be an object")
            continue
        if not _clean_text(policy.get("coverage_claim")):
            errors.append(f"strategies.{strategy}.coverage_claim is required")
        sources = policy.get("sources")
        if not isinstance(sources, Sequence) or isinstance(sources, (str, bytes)):
            errors.append(f"strategies.{strategy}.sources must be a list")
            continue
        seen: set[tuple[str, str]] = set()
        for index, entry in enumerate(sources):
            path = f"strategies.{strategy}.sources[{index}]"
            if not isinstance(entry, Mapping):
                errors.append(f"{path} must be an object")
                continue
            source = _clean_text(entry.get("source"))
            role = entry.get("role")
            key = (source.casefold(), str(role))
            if not source:
                errors.append(f"{path}.source is required")
            if role not in SOURCE_ROLES:
                errors.append(f"{path}.role must be a Search Protocol 1.2 source role")
            if entry.get("tier") not in {"T1", "T2", "T3", "manual"}:
                errors.append(f"{path}.tier is invalid")
            if key in seen:
                errors.append(f"{path} duplicates source/role {source}/{role}")
            seen.add(key)
            if not isinstance(entry.get("required"), bool):
                errors.append(f"{path}.required must be boolean")
            if entry.get("default_availability") not in AVAILABILITY_HINTS:
                errors.append(f"{path}.default_availability is invalid")
            if entry.get("activation") not in {
                "always", "on-discovery-failure", "when-requested", "when-provided"
            }:
                errors.append(f"{path}.activation is invalid")
            contribution = entry.get("counts_discovery_contribution")
            if not isinstance(contribution, bool):
                errors.append(f"{path}.counts_discovery_contribution must be boolean")
            expected_contribution = role in DISCOVERY_CONTRIBUTION_ROLES
            if isinstance(contribution, bool) and contribution != expected_contribution:
                errors.append(
                    f"{path}.counts_discovery_contribution conflicts with role={role}"
                )
    return errors


def normalize_source_role(value: Any) -> str:
    role = _clean_text(value).casefold()
    role = LEGACY_ROLE_MAP.get(role, role)
    if role not in SOURCE_ROLES:
        raise SourcePolicyError(
            f"source role must be one of {', '.join(SOURCE_ROLES)}; found {value!r}"
        )
    return role


def normalize_source_strategy(value: Any) -> str:
    strategy = _clean_text(value).casefold() or "quick"
    if strategy not in SOURCE_STRATEGIES:
        raise SourcePolicyError(
            f"source strategy must be one of {', '.join(SOURCE_STRATEGIES)}; found {value!r}"
        )
    return strategy


def normalize_source_entries(entries: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Map legacy role values while preserving source order and other fields."""

    normalized: list[dict[str, Any]] = []
    for entry in entries:
        item = dict(entry)
        item["source"] = _clean_text(item.get("source"))
        item["role"] = normalize_source_role(item.get("role"))
        normalized.append(item)
    return normalized


def resolve_source_policy(
    strategy: Any,
    *,
    configured_sources: Iterable[str] | None = None,
    provided_imports: Iterable[str] = (),
    citation_expansion: bool = False,
) -> dict[str, Any]:
    """Resolve one strategy into stable protocol source-role entries.

    ``configured_sources=None`` keeps the bundled public-source defaults.
    Passing an explicit collection marks absent API sources as not configured.
    WoS/Scopus are enabled only when named in ``provided_imports``.
    """

    normalized_strategy = normalize_source_strategy(strategy)
    policy = deepcopy(load_source_policies()["strategies"][normalized_strategy])
    configured = None
    if configured_sources is not None:
        configured = {_clean_text(source).casefold() for source in configured_sources}
    imports = {_clean_text(source).casefold() for source in provided_imports}
    resolved: list[dict[str, Any]] = []
    for raw in policy["sources"]:
        entry = {
            "source": raw["source"],
            "tier": raw["tier"],
            "role": normalize_source_role(raw["role"]),
            "required": bool(raw["required"]),
            "availability_hint": raw["default_availability"],
            "activation": raw["activation"],
            "counts_discovery_contribution": bool(raw["counts_discovery_contribution"]),
        }
        source_key = entry["source"].casefold()
        if entry["role"] == "import":
            entry["availability_hint"] = "enabled" if source_key in imports else "not-provided"
        elif entry["role"] == "citation-expansion":
            entry["availability_hint"] = "enabled" if citation_expansion else "skipped"
        elif entry["role"] == "fallback-discovery":
            entry["availability_hint"] = "skipped"
        elif configured is not None:
            entry["availability_hint"] = "enabled" if source_key in configured else "not-configured"
        resolved.append(entry)
    return {
        "strategy": normalized_strategy,
        "coverage_claim": policy["coverage_claim"],
        "sources": resolved,
    }


def activate_fallback_discovery(
    policy: Mapping[str, Any], *, failed_discovery_sources: Iterable[str]
) -> dict[str, Any]:
    """Activate configured fallback entries after a genuine discovery failure."""

    failed = {_clean_text(source).casefold() for source in failed_discovery_sources}
    result = deepcopy(dict(policy))
    if not failed:
        return result
    for entry in result.get("sources", []):
        if (
            entry.get("role") == "fallback-discovery"
            and entry.get("activation") == "on-discovery-failure"
        ):
            entry["availability_hint"] = "enabled"
    return result


def counts_as_discovery_contribution(entry: Mapping[str, Any]) -> bool:
    """Return true only when an active role may add independently found records."""

    try:
        role = normalize_source_role(entry.get("role"))
    except SourcePolicyError:
        return False
    return (
        role in DISCOVERY_CONTRIBUTION_ROLES
        and bool(entry.get("counts_discovery_contribution", True))
        and entry.get("availability_hint") == "enabled"
    )


def coverage_limitations(policy: Mapping[str, Any]) -> list[dict[str, str]]:
    """Describe missing optional coverage without treating it as zero results."""

    strategy = normalize_source_strategy(policy.get("strategy"))
    limitations: list[dict[str, str]] = []
    for entry in policy.get("sources", []):
        hint = entry.get("availability_hint")
        if hint not in {"not-configured", "not-provided"}:
            continue
        if entry.get("source") in {"WoS", "Scopus"} or (
            strategy in {"enhanced", "systematic"} and entry.get("role") == "discovery"
        ):
            limitations.append(
                {
                    "source": str(entry.get("source", "")),
                    "role": normalize_source_role(entry.get("role")),
                    "availability": str(hint),
                    "reason_code": (
                        "source-import-not-provided"
                        if hint == "not-provided"
                        else "source-not-configured"
                    ),
                }
            )
    limitations.sort(key=lambda item: (item["source"].casefold(), item["role"]))
    return limitations


def completion_ceiling(policy: Mapping[str, Any]) -> str:
    """Return the highest defensible completion label before runtime failures."""

    strategy = normalize_source_strategy(policy.get("strategy"))
    required_missing = any(
        entry.get("required") and entry.get("availability_hint") in {"not-configured", "not-provided"}
        for entry in policy.get("sources", [])
    )
    if required_missing:
        return "incomplete"
    if strategy == "systematic" and any(
        entry.get("source") in {"WoS", "Scopus"}
        and entry.get("availability_hint") != "enabled"
        for entry in policy.get("sources", [])
    ):
        return "complete-with-limitations"
    return "complete"


def user_facing_summary(policy: Mapping[str, Any]) -> dict[str, Any]:
    """Return grouped roles for a researcher-facing protocol draft."""

    enabled_discovery = [
        entry["source"] for entry in policy.get("sources", [])
        if entry.get("role") == "discovery"
        and entry.get("availability_hint", "enabled") == "enabled"
    ]
    verification = [
        entry["source"] for entry in policy.get("sources", [])
        if entry.get("role") == "metadata-verification"
        and entry.get("availability_hint", "enabled") == "enabled"
    ]
    fallback = [
        entry["source"] for entry in policy.get("sources", [])
        if entry.get("role") == "fallback-discovery"
    ]
    not_enabled = sorted({
        entry["source"] for entry in policy.get("sources", [])
        if entry.get("availability_hint") in {"skipped", "not-configured"}
        and entry.get("role") != "fallback-discovery"
    })
    not_provided = sorted({
        entry["source"] for entry in policy.get("sources", [])
        if entry.get("availability_hint") == "not-provided"
    })
    return {
        "discovery": enabled_discovery,
        "metadata_verification": verification,
        "fallback_discovery": fallback,
        "not_enabled": not_enabled,
        "not_provided": not_provided,
        "coverage_claim": policy.get("coverage_claim", ""),
    }
