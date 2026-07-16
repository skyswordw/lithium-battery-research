"""Deterministic Search Protocol 1.2 helpers for Finder.

The language model proposes an intake. This module owns normalization, query
compilation, protocol identity, confirmation, and execution gates so those
contract-sensitive operations do not depend on model memory.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from datetime import date
import hashlib
import json
from pathlib import Path
import re
import sys
import tempfile
from typing import Any, Iterable, Mapping, Sequence


SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import journal_profile
import research_brief
import source_policy


PROTOCOL_VERSION = "1.2"
LEGACY_PROTOCOL_VERSION = "1.0"
LEGACY_PROTOCOL_VERSIONS = ("1.0", "1.1")
PROTOCOL_ID_PREFIX = "sp1-"
PROTOCOL_STATUSES = ("draft", "confirmed")
MODES = ("quick", "systematic", "import")
WORKFLOWS = (
    "quick-search",
    "systematic-search",
    "import-and-screen",
    "recall-and-gap-check",
)
JOURNAL_POOL_MODES = ("strict-and-supplement", "strict-only", "broad-ranked", "custom")
RESEARCH_PURPOSES = ("orientation", "core-evidence", "engineering-review", "institution-policy")
RANKING_MODES = ("relevance", "latest", "citations", "composite", "seed-similarity")
SOURCE_TIERS = ("T1", "T2", "T3", "manual")
SOURCE_ROLES = source_policy.SOURCE_ROLES
LEGACY_SOURCE_ROLES = tuple(source_policy.LEGACY_ROLE_MAP)
SOURCE_STRATEGIES = source_policy.SOURCE_STRATEGIES
CONFIRMATION_KINDS = ("explicit",)
CONFIRMATION_CHOICES = ("defaults", "resolved")
SCOPE_STATES = ("needs-review", "ready", "defaults-accepted", "resolved")
DOWNSTREAM_STAGES = ("reader", "citation", "downloader")
AUTO_SCOPE_GROUP_NAMES = frozenset(
    {
        "battery-system",
        "temperature-condition",
        "heating-scope",
        "battery-chemistry",
        "scope-priorities",
    }
)
BRIEF_SCOPE_GROUP_NAMES = frozenset(
    {
        "object-system",
        "chemistry-material",
        "operating-condition",
        "intervention-mechanism",
        "scope-priorities",
        "exclusions",
    }
)
RESEARCH_BRIEF_POLICY_KEY = "finder.research_brief.1.0"
TERMINOLOGY_VERSION_PREFIX = "finder.terminology.version."
TERMINOLOGY_HASH_PREFIX = "finder.terminology.sha256."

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

LOW_TEMPERATURE_MARKERS = (
    "low temperature", "low-temperature", "cold", "subzero", "sub-zero", "低温",
)
HEATING_MARKERS = ("heating", "preheating", "heat", "加热", "预热")
FIVE_YEAR_MARKERS = ("近五年", "最近五年", "过去五年", "last five years", "past five years")

LEGACY_SCOPE_QUESTION_DEFINITIONS: tuple[dict[str, Any], ...] = (
    {
        "id": "system-level",
        "field": "system_levels",
        "prompt": "Which physical levels should the search cover?",
        "selection_mode": "multiple",
        "options": [
            {"value": "cell", "label": "Cell"},
            {"value": "module", "label": "Module"},
            {"value": "pack", "label": "Battery pack"},
        ],
        "default": ["cell", "module", "pack"],
        "risk_code": "system-boundary-noise",
        "risk": "A broad level boundary improves recall but may mix laboratory cell and pack-level evidence.",
    },
    {
        "id": "heating-route",
        "field": "interventions",
        "prompt": "Which heating routes should be included?",
        "selection_mode": "multiple",
        "options": [
            {"value": "internal-heating", "label": "Internal heating"},
            {"value": "external-heating", "label": "External heating"},
            {"value": "hybrid-heating", "label": "Hybrid heating"},
        ],
        "default": ["internal-heating", "external-heating", "hybrid-heating"],
        "risk_code": "route-boundary-noise",
        "risk": "Keeping every heating route increases coverage and the number of adjacent technologies to screen.",
    },
    {
        "id": "exclude-adjacent",
        "field": "exclusion_criteria",
        "prompt": "Which adjacent low-temperature strategies should be excluded?",
        "selection_mode": "multiple",
        "options": [
            {"value": "material-modification", "label": "Material modification only"},
            {"value": "insulation-only", "label": "Insulation or heat retention only"},
            {"value": "charging-only", "label": "Low-temperature charging strategy only"},
        ],
        "default": ["material-modification", "insulation-only", "charging-only"],
        "risk_code": "adjacent-strategy-noise",
        "risk": "Unresolved adjacent strategies can add papers that do not evaluate active battery heating.",
    },
    {
        "id": "priority-outcomes",
        "field": "outcomes",
        "prompt": "Which outcomes should be prioritized?",
        "selection_mode": "multiple",
        "options": [
            {"value": "heating-rate", "label": "Heating rate"},
            {"value": "energy-consumption", "label": "Energy consumption"},
            {"value": "temperature-uniformity", "label": "Temperature uniformity"},
            {"value": "safety", "label": "Safety"},
            {"value": "lithium-plating", "label": "Lithium plating"},
            {"value": "lifetime", "label": "Lifetime"},
        ],
        "default": [
            "heating-rate", "energy-consumption", "temperature-uniformity",
            "safety", "lithium-plating", "lifetime",
        ],
        "risk_code": "outcome-priority-noise",
        "risk": "A broad outcome set may retain studies that answer different engineering objectives.",
    },
    {
        "id": "experimental-evidence",
        "field": "evidence_types",
        "prompt": "How should experimental validation affect inclusion?",
        "selection_mode": "single",
        "options": [
            {"value": "experimental-required", "label": "Require experimental validation"},
            {"value": "experimental-preferred", "label": "Keep models but prioritize experiments"},
            {"value": "model-and-experiment", "label": "Treat modeling and experiments equally"},
        ],
        "default": ["experimental-preferred"],
        "risk_code": "evidence-mix",
        "risk": "Allowing modeling studies improves technical coverage but does not guarantee experimental validation.",
    },
    {
        "id": "battery-chemistry",
        "field": "battery_chemistries",
        "prompt": "Which battery chemistries should define the research scope?",
        "selection_mode": "multiple",
        "options": [
            {"value": "lithium-ion-general", "label": "Lithium-ion, chemistry not restricted"},
            {"value": "lfp", "label": "Lithium iron phosphate (LFP)"},
            {"value": "nickel-rich", "label": "Nickel-rich layered oxides"},
            {"value": "solid-state", "label": "Solid-state lithium batteries"},
        ],
        "default": ["lithium-ion-general"],
        "risk_code": "chemistry-boundary-open",
        "risk": "Leaving chemistry broad improves orientation but may combine studies with different operating constraints.",
    },
    {
        "id": "research-route",
        "field": "interventions",
        "prompt": "Which lithium-battery research routes should be explored first?",
        "selection_mode": "multiple",
        "options": [
            {"value": "materials", "label": "Materials and interfaces"},
            {"value": "thermal-management", "label": "Thermal management"},
            {"value": "bms", "label": "Battery management and estimation"},
            {"value": "safety", "label": "Safety and failure"},
            {"value": "aging", "label": "Aging and lifetime"},
        ],
        "default": ["materials", "thermal-management", "bms", "safety", "aging"],
        "risk_code": "research-route-broad",
        "risk": "A broad route map is suitable for orientation but creates substantial screening noise.",
    },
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


def _source_tier(source: str, role: str) -> str:
    source_key = source.casefold()
    if role == "manual-access":
        return "manual"
    if role == "import" or source_key in {"wos", "scopus", "user import", "file import"}:
        return "T3"
    if source_key in {"semantic scholar", "publisher metadata"}:
        return "T2"
    return "T1"


def _normalize_source_roles(
    value: Any,
    mode: str,
    *,
    resolved_policy: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    entries = list(value) if isinstance(value, Sequence) and not isinstance(value, (str, bytes)) else []
    if not entries and mode == "import":
        entries = [
            {
                "source": "User import",
                "tier": "T3",
                "role": "import",
                "required": True,
                "availability_hint": "enabled",
                "activation": "when-provided",
                "counts_discovery_contribution": True,
            },
        ]
    elif not entries and resolved_policy:
        entries = list(resolved_policy.get("sources", []))
    elif entries and resolved_policy and mode != "import":
        represented: set[tuple[str, str]] = set()
        for entry in entries:
            if not isinstance(entry, Mapping):
                continue
            try:
                role = source_policy.normalize_source_role(entry.get("role") or "discovery")
            except source_policy.SourcePolicyError:
                continue
            represented.add((_clean_text(entry.get("source")).casefold(), role))
        entries.extend(
            entry
            for entry in resolved_policy.get("sources", [])
            if (
                _clean_text(entry.get("source")).casefold(),
                source_policy.normalize_source_role(entry.get("role")),
            ) not in represented
        )
    roles: list[dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        source = _clean_text(entry.get("source"))
        if not source:
            continue
        try:
            role = source_policy.normalize_source_role(entry.get("role") or "discovery")
        except source_policy.SourcePolicyError as exc:
            raise ProtocolError(str(exc)) from exc
        normalized = {
            "source": source,
            "tier": _clean_text(entry.get("tier")) or _source_tier(source, role),
            "role": role,
            "required": bool(entry.get("required", False)),
        }
        for field in ("availability_hint", "activation", "counts_discovery_contribution"):
            if field in entry:
                normalized[field] = entry[field]
        roles.append(normalized)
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

    Search Protocol persists canonical absolute local paths. This helper is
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
    defaults = {"limit": 100, "per_page": 100, "max_pages": 1}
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


def _research_purpose(intake: Mapping[str, Any], question: str, mode: str) -> str:
    explicit = _clean_text(intake.get("research_purpose")).casefold()
    if explicit:
        if explicit not in RESEARCH_PURPOSES:
            raise ProtocolError(
                "research_purpose must be one of: " + ", ".join(RESEARCH_PURPOSES)
            )
        return explicit
    text = question.casefold()
    if _clean_text(intake.get("journal_pool_mode")).casefold() == "custom" or any(
        marker in text for marker in ("institution policy", "机构期刊", "单位期刊", "自定义期刊")
    ):
        return "institution-policy"
    if any(marker in text for marker in ("engineering review", "工程综述", "车辆工程", "热管理综述")):
        return "engineering-review"
    if mode == "systematic" or any(
        marker in text for marker in ("core evidence", "核心证据", "核心 top", "top journals")
    ):
        return "core-evidence"
    return "orientation"


def _default_journal_preset(purpose: str) -> str:
    if purpose not in RESEARCH_PURPOSES:
        raise ProtocolError("unknown research purpose")
    return "broad-ranked"


def _journal_scope(
    intake: Mapping[str, Any], purpose: str, base_dir: Path | None
) -> dict[str, Any]:
    supplied = intake.get("journal_scope")
    supplied = supplied if isinstance(supplied, Mapping) else {}
    legacy_mode = _clean_text(intake.get("journal_pool_mode")).casefold()
    preset = _clean_text(supplied.get("preset") or intake.get("journal_scope_preset"))
    preset = preset or legacy_mode or _default_journal_preset(purpose)
    custom_path = _clean_text(
        supplied.get("custom_profile_path") or intake.get("custom_journal_profile")
    )
    if custom_path:
        path = Path(custom_path).expanduser()
        if not path.is_absolute() and base_dir is not None:
            path = base_dir / path
        custom_path = str(path.resolve(strict=False))
    filter_mode = _clean_text(supplied.get("filter_mode") or intake.get("journal_filter_mode")) or None
    try:
        return journal_profile.resolve_journal_scope(
            preset,
            custom_profile_path=custom_path or None,
            filter_mode=filter_mode,
        )
    except journal_profile.JournalProfileError as exc:
        raise ProtocolError(str(exc)) from exc


def _journal_pool_mode_for_scope(scope: Mapping[str, Any]) -> str:
    return {
        "core-top": "strict-only",
        "core-engineering": "strict-and-supplement",
        "broad-ranked": "broad-ranked",
        "custom": "custom",
    }[str(scope["preset"])]


def _source_strategy(intake: Mapping[str, Any], mode: str, purpose: str) -> str:
    explicit = _clean_text(intake.get("source_strategy"))
    if explicit:
        try:
            return source_policy.normalize_source_strategy(explicit)
        except source_policy.SourcePolicyError as exc:
            raise ProtocolError(str(exc)) from exc
    if mode == "systematic":
        return "systematic"
    if purpose in {"core-evidence", "engineering-review"}:
        return "enhanced"
    return "quick"


def _assert_mode_source_strategy(mode: str, strategy: str) -> None:
    if mode == "quick" and strategy == "systematic":
        raise ProtocolError("quick mode cannot use the systematic source strategy")
    if mode == "systematic" and strategy != "systematic":
        raise ProtocolError("systematic mode requires the systematic source strategy")


def _provided_import_sources(input_files: Sequence[Mapping[str, Any]]) -> list[str]:
    provided = []
    for item in input_files:
        name = Path(_clean_text(item.get("path"))).name.casefold()
        if "wos" in name or "web-of-science" in name:
            provided.append("WoS")
        if "scopus" in name:
            provided.append("Scopus")
    return sorted(set(provided))


def _is_low_temperature_heating(question: str) -> bool:
    text = question.casefold()
    return any(marker in text for marker in LOW_TEMPERATURE_MARKERS) and any(
        marker in text for marker in HEATING_MARKERS
    )


def _question_defaults(question_id: str) -> list[str]:
    definition = next(item for item in LEGACY_SCOPE_QUESTION_DEFINITIONS if item["id"] == question_id)
    return list(definition["default"])


def _values_for_question(question_id: str, values: Sequence[str]) -> dict[str, list[str]]:
    value_set = set(values)
    if question_id == "system-level":
        return {"system_levels": list(values)}
    if question_id == "heating-route":
        labels = {
            "internal-heating": "internal heating",
            "external-heating": "external heating",
            "hybrid-heating": "hybrid heating",
        }
        return {"interventions": [labels[value] for value in values]}
    if question_id == "exclude-adjacent":
        labels = {
            "material-modification": "material modification without active heating",
            "insulation-only": "insulation or heat retention without active heating",
            "charging-only": "low-temperature charging strategy without active heating",
        }
        return {"exclusion_criteria": [labels[value] for value in values]}
    if question_id == "priority-outcomes":
        labels = {
            "heating-rate": "heating rate",
            "energy-consumption": "energy consumption",
            "temperature-uniformity": "temperature uniformity",
            "safety": "safety",
            "lithium-plating": "lithium plating",
            "lifetime": "lifetime",
        }
        return {"outcomes": [labels[value] for value in values]}
    if question_id == "experimental-evidence":
        if "experimental-required" in value_set:
            return {
                "evidence_types": ["experimental validation"],
                "study_designs": ["experimental research"],
            }
        if "experimental-preferred" in value_set:
            return {
                "evidence_types": ["experiment", "modeling"],
                "study_designs": ["experimental research", "modeling research"],
            }
        return {
            "evidence_types": ["experiment", "modeling"],
            "study_designs": ["experimental research", "modeling research"],
        }
    if question_id == "battery-chemistry":
        labels = {
            "lithium-ion-general": "lithium-ion",
            "lfp": "lithium iron phosphate",
            "nickel-rich": "nickel-rich layered oxide",
            "solid-state": "solid-state lithium battery",
        }
        return {"battery_chemistries": [labels[value] for value in values]}
    if question_id == "research-route":
        labels = {
            "materials": "materials and interfaces",
            "thermal-management": "thermal management",
            "bms": "battery management and estimation",
            "safety": "safety and failure",
            "aging": "aging and lifetime",
        }
        return {"interventions": [labels[value] for value in values]}
    raise ProtocolError(f"unknown scope question: {question_id}")


def _relative_date_range(
    intake: Mapping[str, Any], question: str, year_range: Mapping[str, int | None]
) -> tuple[dict[str, Any], dict[str, int | None], list[str]]:
    reference_raw = _clean_text(intake.get("reference_date"))
    try:
        reference = date.fromisoformat(reference_raw) if reference_raw else date.today()
    except ValueError as exc:
        raise ProtocolError("reference_date must use YYYY-MM-DD") from exc
    years = dict(year_range)
    assumptions: list[str] = []
    relative = any(marker in question.casefold() for marker in FIVE_YEAR_MARKERS)
    if relative and years.get("from") is None and years.get("to") is None:
        years = {"from": reference.year - 4, "to": reference.year}
        assumptions.append(
            (
                f"将“近五年”解释为 {reference.year - 4}-{reference.year} "
                "五个自然年。"
            )
            if re.search(r"[\u3400-\u9fff]", question)
            else (
                f"Interpreted five years as calendar years "
                f"{reference.year - 4}-{reference.year}."
            )
        )
    start_year = years.get("from")
    end_year = years.get("to")
    start = f"{start_year:04d}-01-01" if isinstance(start_year, int) else None
    end = f"{end_year:04d}-12-31" if isinstance(end_year, int) else None
    chinese = re.search(r"[\u3400-\u9fff]", question) is not None
    interpretation = "未限定日期范围。" if chinese else "No date boundary specified."
    if start and end:
        interpretation = (
            f"按自然年使用 {start_year}-{end_year}。"
            if chinese
            else f"Calendar-year range {start_year}-{end_year}."
        )
        if end_year == reference.year:
            interpretation += (
                f" 当前年度只覆盖截至 {reference.isoformat()} 可获得的记录。"
                if chinese
                else (
                    " The current year includes records available through "
                    f"{reference.isoformat()}."
                )
            )
    return (
        {
            "from": start,
            "to": end,
            "database_years": {"from": start_year, "to": end_year},
            "interpretation": interpretation,
        },
        years,
        assumptions,
    )


def _scope_review(
    intake: Mapping[str, Any], question: str, *, low_temperature_heating: bool, mode: str
) -> tuple[dict[str, Any], dict[str, list[str]]]:
    supplied_fields = {
        field for field in SCIENTIFIC_LIST_FIELDS if _unique_strings(intake.get(field, []))
    }
    questions: list[dict[str, Any]] = []
    applied: dict[str, list[str]] = {}
    text = question.casefold()
    eligible_ids: set[str] = set()
    if mode == "import":
        eligible_ids = set()
    elif low_temperature_heating:
        eligible_ids = {item["id"] for item in LEGACY_SCOPE_QUESTION_DEFINITIONS}
    else:
        if any(marker in text for marker in ("battery", "cell", "pack", "电池", "电芯", "模组")):
            eligible_ids.add("system-level")
        if any(marker in text for marker in HEATING_MARKERS):
            eligible_ids.add("heating-route")
        if question:
            eligible_ids.add("experimental-evidence")
            eligible_ids.add("battery-chemistry")
            eligible_ids.add("research-route")
    for definition in LEGACY_SCOPE_QUESTION_DEFINITIONS:
        if definition["id"] in eligible_ids:
            if definition["field"] in supplied_fields:
                continue
            values = list(definition["default"])
            applied.update(_values_for_question(definition["id"], values))
            questions.append(
                {
                    "id": definition["id"],
                    "field": definition["field"],
                    "prompt": definition["prompt"],
                    "selection_mode": definition["selection_mode"],
                    "options": deepcopy(definition["options"]),
                    "default": values,
                    "answer": [],
                    "status": "open",
                }
            )
            if len(questions) == 5:
                break
    field_sources = {
        field: ("user-supplied" if field in supplied_fields else "unspecified")
        for field in SCIENTIFIC_LIST_FIELDS
    }
    risks = []
    for item in questions:
        definition = next(entry for entry in LEGACY_SCOPE_QUESTION_DEFINITIONS if entry["id"] == item["id"])
        field_sources[item["field"]] = "inferred-default"
        risks.append({"code": definition["risk_code"], "message": definition["risk"]})
    return (
        {
            "state": "needs-review" if questions else "ready",
            "questions": questions,
            "field_sources": field_sources,
            "defaults": {item["id"]: list(item["default"]) for item in questions},
            "risks": risks,
        },
        applied,
    )


def _synthesized_concept_groups(
    question: str,
    concept_groups: dict[str, list[dict[str, Any]]],
    protocol_fields: Mapping[str, Any],
) -> dict[str, list[dict[str, Any]]]:
    if concept_groups["required"] or concept_groups["optional"] or not _is_low_temperature_heating(question):
        return concept_groups
    scope_terms = _unique_strings(
        list(protocol_fields.get("interventions", [])) + list(protocol_fields.get("system_levels", []))
    )
    return {
        "required": [
            {"name": "battery-system", "terms": ["lithium-ion battery", "Li-ion battery"]},
            {"name": "temperature-condition", "terms": ["low temperature", "cold start", "subzero"]},
        ],
        "optional": ([{"name": "heating-scope", "terms": scope_terms}] if scope_terms else []),
        "exclude": [],
    }


def _scope_question_terms(question_id: str, values: Sequence[str]) -> list[str]:
    mapped = _values_for_question(question_id, values)
    terms = [term for field_values in mapped.values() for term in field_values]
    if question_id == "system-level":
        terms.extend(f"battery {value}" for value in values)
    elif question_id == "battery-chemistry":
        synonyms = {
            "lithium-ion-general": ["lithium-ion battery", "Li-ion battery"],
            "lfp": ["lithium iron phosphate", "LFP"],
            "nickel-rich": ["nickel-rich layered oxide", "nickel-rich cathode"],
            "solid-state": ["solid-state lithium battery", "solid-state battery"],
        }
        terms.extend(term for value in values for term in synonyms[value])
    return _unique_strings(terms)


def _merge_named_concept_group(
    groups: list[dict[str, Any]], name: str, terms: Sequence[str]
) -> None:
    merged_terms = list(terms)
    retained: list[dict[str, Any]] = []
    for group in groups:
        if _clean_text(group.get("name")).casefold() == name.casefold():
            merged_terms.extend(group.get("terms", []))
        else:
            retained.append(group)
    retained.append({"name": name, "terms": _unique_strings(merged_terms)})
    groups[:] = retained


def _apply_scope_concepts(
    concept_groups: Mapping[str, Any],
    scope_review: Mapping[str, Any],
    *,
    mode: str,
) -> dict[str, list[dict[str, Any]]]:
    """Compile declared scope choices into the query and topic-screening contract."""

    normalized = _normalize_concept_groups(concept_groups)
    chemistry_terms: list[str] = []
    priority_terms: list[str] = []
    searchable_questions = {
        "system-level",
        "heating-route",
        "priority-outcomes",
        "experimental-evidence",
        "battery-chemistry",
        "research-route",
    }
    questions = scope_review.get("questions", [])
    if not isinstance(questions, Sequence) or isinstance(questions, (str, bytes)):
        return normalized
    for question in questions:
        if not isinstance(question, Mapping) or question.get("id") not in searchable_questions:
            continue
        values = question.get("answer") or question.get("default") or []
        if not isinstance(values, Sequence) or isinstance(values, (str, bytes)):
            continue
        terms = _scope_question_terms(str(question["id"]), list(values))
        if question["id"] == "battery-chemistry":
            chemistry_terms.extend(terms)
        else:
            priority_terms.extend(terms)
    if chemistry_terms:
        _merge_named_concept_group(
            normalized["required"], "battery-chemistry", chemistry_terms
        )
    if priority_terms:
        if mode == "quick":
            priority_terms.extend(
                term
                for group in normalized["optional"]
                for term in group.get("terms", [])
            )
            normalized["optional"] = []
        _merge_named_concept_group(
            normalized["optional"], "scope-priorities", priority_terms
        )
    return _normalize_concept_groups(normalized)


def _execution_plan_v11(
    protocol_fields: Mapping[str, Any], requested_stages: Sequence[str]
) -> dict[str, Any]:
    """Return the frozen Search Protocol 1.1 execution-plan calculation."""

    query_count = len(protocol_fields.get("compiled_queries", []))
    pages_per_query = int(protocol_fields.get("pagination", {}).get("max_pages", 1))
    source_count = sum(
        1
        for role in protocol_fields.get("source_roles", [])
        if role.get("role") != "manual-access"
    )
    page_count = query_count * pages_per_query
    request_limit = page_count * max(source_count, 1)
    source_names = {
        _clean_text(role.get("source")).casefold()
        for role in protocol_fields.get("source_roles", [])
    }
    if "openalex" in source_names and "crossref" in source_names:
        request_limit += query_count * int(protocol_fields.get("pagination", {}).get("limit", 0))
    duration_class = "short" if request_limit <= 6 else "medium" if request_limit <= 30 else "long"
    if requested_stages or protocol_fields.get("workflow") == "recall-and-gap-check":
        duration_class = "long"
    return {
        "query_count": query_count,
        "page_count": page_count,
        "request_limit": request_limit,
        "record_limit": int(protocol_fields.get("pagination", {}).get("limit", 0)),
        "duration_class": duration_class,
        "requested_stages": ["finder", *requested_stages],
        "authorized_stages": [],
    }


def _execution_plan_v12(
    protocol_fields: Mapping[str, Any], requested_stages: Sequence[str]
) -> dict[str, Any]:
    query_count = len(protocol_fields.get("compiled_queries", []))
    pages_per_query = int(protocol_fields.get("pagination", {}).get("max_pages", 1))
    discovery_roles = {"discovery", "fallback-discovery", "citation-expansion", "import", "primary", "fallback"}
    active_sources = {
        _clean_text(role.get("source")).casefold()
        for role in protocol_fields.get("source_roles", [])
        if role.get("role") in discovery_roles
        and role.get("availability_hint", "enabled") == "enabled"
        and _clean_text(role.get("source"))
    }
    source_count = len(active_sources)
    page_count = query_count * pages_per_query
    request_limit = page_count * max(source_count, 1)
    verification_sources = {
        _clean_text(role.get("source")).casefold()
        for role in protocol_fields.get("source_roles", [])
        if role.get("role") in {"metadata-verification", "verification"}
        and role.get("availability_hint", "enabled") == "enabled"
    }
    if "crossref" in verification_sources:
        request_limit += metadata_verification_limit(protocol_fields)
    duration_class = "short" if request_limit <= 6 else "medium" if request_limit <= 30 else "long"
    if requested_stages or protocol_fields.get("workflow") == "recall-and-gap-check":
        duration_class = "long"
    return {
        "query_count": query_count,
        "page_count": page_count,
        "request_limit": request_limit,
        "record_limit": int(protocol_fields.get("pagination", {}).get("limit", 0)),
        "duration_class": duration_class,
        "requested_stages": ["finder", *requested_stages],
        "authorized_stages": [],
    }


def metadata_verification_limit(protocol_fields: Mapping[str, Any]) -> int:
    """Return the maximum unique DOI metadata checks for the source strategy."""

    strategy = _clean_text(protocol_fields.get("source_strategy")).casefold()
    cap = {
        "quick": 10,
        "enhanced": 30,
        "systematic": 100,
    }.get(strategy, 10)
    record_limit = int(protocol_fields.get("pagination", {}).get("limit", 0))
    return min(max(record_limit, 0), cap)


def _execution_plan(
    protocol_fields: Mapping[str, Any], requested_stages: Sequence[str]
) -> dict[str, Any]:
    if protocol_fields.get("protocol_version") == "1.1":
        return _execution_plan_v11(protocol_fields, requested_stages)
    return _execution_plan_v12(protocol_fields, requested_stages)


def substantive_protocol(protocol: Mapping[str, Any]) -> dict[str, Any]:
    """Return the exact payload covered by protocol identity and confirmation."""

    payload = {
        key: deepcopy(value)
        for key, value in protocol.items()
        if key not in IDENTITY_EXCLUDED_FIELDS
    }
    if isinstance(payload.get("scope_review"), dict):
        payload["scope_review"].pop("state", None)
    if isinstance(payload.get("execution_plan"), dict):
        payload["execution_plan"].pop("authorized_stages", None)
    return payload


def canonical_protocol_hash(protocol: Mapping[str, Any]) -> str:
    """Return the full SHA-256 hash of the substantive protocol payload."""

    return _sha256_bytes(_canonical_json(substantive_protocol(protocol)).encode("utf-8"))


def _bind_research_brief(
    policy_versions: Mapping[str, str], brief: Mapping[str, Any]
) -> dict[str, str]:
    """Bind a validated brief and terminology identities into existing 1.2 policy state."""

    research_brief.validate_research_brief(brief)
    bound = dict(policy_versions)
    bound[RESEARCH_BRIEF_POLICY_KEY] = _canonical_json(brief)
    for identity in brief["terminology_packs"]:
        pack_id = identity["pack_id"]
        bound[TERMINOLOGY_VERSION_PREFIX + pack_id] = identity["version"]
        bound[TERMINOLOGY_HASH_PREFIX + pack_id] = identity["sha256"]
    return {key: bound[key] for key in sorted(bound)}


def research_brief_from_protocol(
    protocol: Mapping[str, Any], *, require_current: bool = False
) -> dict[str, Any] | None:
    """Return the bound Research Brief 1.0 without changing Search Protocol 1.2."""

    policies = protocol.get("policy_versions")
    if not isinstance(policies, Mapping):
        return None
    serialized = policies.get(RESEARCH_BRIEF_POLICY_KEY)
    if serialized is None:
        return None
    try:
        brief = json.loads(str(serialized))
    except json.JSONDecodeError as exc:
        raise ProtocolError("bound Research Brief 1.0 is not valid JSON") from exc
    try:
        research_brief.validate_research_brief(brief)
        research_brief.validate_pack_identities(
            brief["terminology_packs"], require_current=require_current
        )
    except research_brief.ResearchBriefError as exc:
        raise ProtocolError(str(exc)) from exc
    for identity in brief["terminology_packs"]:
        pack_id = identity["pack_id"]
        if policies.get(TERMINOLOGY_VERSION_PREFIX + pack_id) != identity["version"]:
            raise ProtocolError(
                f"terminology pack version binding mismatch: {pack_id}"
            )
        if policies.get(TERMINOLOGY_HASH_PREFIX + pack_id) != identity["sha256"]:
            raise ProtocolError(
                f"terminology pack hash binding mismatch: {pack_id}"
            )
    return brief


def protocol_id_for(protocol: Mapping[str, Any]) -> str:
    return PROTOCOL_ID_PREFIX + canonical_protocol_hash(protocol)[:20]


def normalize_intake(
    intake: Mapping[str, Any],
    *,
    base_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Normalize an LLM/user intake into a draft Search Protocol 1.2.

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
    supplied_brief = (
        intake
        if intake.get("brief_version") == research_brief.BRIEF_VERSION
        else intake.get("research_brief")
    )
    if supplied_brief is not None and not isinstance(supplied_brief, Mapping):
        raise ProtocolError("research_brief must be a Research Brief 1.0 object")
    question = _clean_text(
        intake.get("research_question", intake.get("question"))
        or (supplied_brief or {}).get("research_question")
    )
    research_purpose = _research_purpose(intake, question, mode)
    compatibility_mode = _clean_text(intake.get("compatibility_mode")).casefold()
    use_legacy_scope = compatibility_mode == "legacy-low-temperature"
    brief_document: dict[str, Any] | None = None
    if question and not use_legacy_scope:
        try:
            if supplied_brief is not None:
                brief_document = deepcopy(dict(supplied_brief))
                research_brief.validate_research_brief(brief_document)
                if brief_document["research_question"] != question:
                    raise research_brief.ResearchBriefError(
                        "research brief question does not match intake question"
                    )
            else:
                brief_document = research_brief.create_research_brief(
                    intake, question=question, mode=mode
                )
        except research_brief.ResearchBriefError as exc:
            raise ProtocolError(str(exc)) from exc
    if brief_document is not None:
        scope_review = research_brief.scope_review_from_brief(brief_document)
        brief_fields = research_brief.protocol_fields_from_brief(
            brief_document, intake
        )
        field_values = {
            field: _unique_strings(
                brief_fields.get(field, intake.get(field, []))
            )
            for field in SCIENTIFIC_LIST_FIELDS
        }
    else:
        low_temperature_heating = _is_low_temperature_heating(question)
        scope_review, inferred_fields = _scope_review(
            intake,
            question,
            low_temperature_heating=low_temperature_heating,
            mode=mode,
        )
        field_values = {}
        for field in SCIENTIFIC_LIST_FIELDS:
            supplied = _unique_strings(intake.get(field, []))
            field_values[field] = supplied or _unique_strings(
                inferred_fields.get(field, [])
            )
        if low_temperature_heating:
            if not field_values["battery_chemistries"]:
                field_values["battery_chemistries"] = ["lithium-ion"]
                scope_review["field_sources"]["battery_chemistries"] = "inferred-default"
            if not field_values["operating_conditions"]:
                field_values["operating_conditions"] = ["low temperature"]
                scope_review["field_sources"]["operating_conditions"] = "inferred-default"
    year_range = _normalize_year_range(intake.get("year_range", {}))
    date_range, year_range, date_assumptions = _relative_date_range(intake, question, year_range)
    explicit_concepts = _normalize_concept_groups(intake.get("concept_groups", {}))
    if brief_document is not None:
        if explicit_concepts["required"] or explicit_concepts["optional"]:
            concept_groups = explicit_concepts
        else:
            concept_groups = _normalize_concept_groups(
                research_brief.resolve_concept_groups(brief_document)
            )
    else:
        concept_groups = _synthesized_concept_groups(
            question,
            explicit_concepts,
            field_values,
        )
        concept_groups = _apply_scope_concepts(
            concept_groups, scope_review, mode=mode
        )
    if not concept_groups["required"] and question and mode == "quick":
        concept_groups["required"] = [{"name": "research-question", "terms": [question]}]

    input_files, missing_files = _normalize_input_files(
        intake.get("input_files", intake.get("inputs", [])), base
    )
    journal_scope = _journal_scope(intake, research_purpose, base)
    source_strategy = _source_strategy(intake, mode, research_purpose)
    _assert_mode_source_strategy(mode, source_strategy)
    configured_sources = intake.get("configured_sources")
    if configured_sources is not None:
        configured_sources = _unique_strings(configured_sources)
    resolved_source_policy = source_policy.resolve_source_policy(
        source_strategy,
        configured_sources=configured_sources,
        provided_imports=_provided_import_sources(input_files),
        citation_expansion=(workflow == "recall-and-gap-check" or bool(intake.get("citation_expansion"))),
    )
    unresolved = _unique_strings(intake.get("unresolved_questions", []))
    unresolved.extend(item for item in missing_files if item not in unresolved)
    if not question:
        unresolved.append("Research question is missing.")
    if not concept_groups["required"] and not concept_groups["optional"]:
        unresolved.append("At least one searchable concept group is missing.")
    unresolved.extend(
        item["prompt"] for item in scope_review["questions"] if item["prompt"] not in unresolved
    )
    if brief_document is not None:
        assumptions = _unique_strings(
            [*brief_document["assumptions"], *date_assumptions]
        )
    else:
        assumptions = _unique_strings(list(intake.get("assumptions", [])) + date_assumptions)
        if scope_review["questions"]:
            assumptions.append("Scope defaults are provisional until the researcher confirms or revises them.")
    raw_downstream = _unique_strings(intake.get("requested_downstream_stages", []))
    invalid_downstream = [stage for stage in raw_downstream if stage not in DOWNSTREAM_STAGES]
    if invalid_downstream:
        raise ProtocolError("invalid requested downstream stage(s): " + ", ".join(invalid_downstream))
    requested_downstream = [
        stage
        for stage in raw_downstream
        if stage in DOWNSTREAM_STAGES
    ]
    pagination = _normalize_pagination(intake.get("pagination", {}), mode)
    source_roles = _normalize_source_roles(
        intake.get("source_roles", []),
        mode,
        resolved_policy=resolved_source_policy,
    )
    if any(
        role.get("source") == "Crossref"
        and role.get("role") in {"metadata-verification", "verification"}
        and role.get("availability_hint", "enabled") == "enabled"
        for role in source_roles
    ):
        verification_limit = metadata_verification_limit(
            {
                "source_strategy": source_strategy,
                "pagination": pagination,
            }
        )
        assumptions.append(
            (
                f"本次检索最多抽样核验 {verification_limit} 个唯一 DOI；"
                "这不是第二数据库查全。"
            )
            if re.search(r"[\u3400-\u9fff]", question)
            else (
                f"Metadata verification is capped at {verification_limit} "
                "unique DOI records; this is not independent database recall."
            )
        )
    protocol_fields = {
        **field_values,
        "compiled_queries": compile_queries(concept_groups),
        "pagination": pagination,
        "source_roles": source_roles,
    }
    policy_versions = _normalize_policy_versions(intake, base)
    if brief_document is not None:
        policy_versions = _bind_research_brief(
            policy_versions, brief_document
        )

    protocol: dict[str, Any] = {
        "protocol_version": PROTOCOL_VERSION,
        "protocol_id": "",
        "status": "draft",
        "mode": mode,
        "workflow": workflow,
        "research_question": question,
        "research_purpose": research_purpose,
        **field_values,
        "year_range": year_range,
        "date_range": date_range,
        "journal_pool_mode": _journal_pool_mode_for_scope(journal_scope),
        "journal_scope": journal_scope,
        "concept_groups": concept_groups,
        "compiled_queries": protocol_fields["compiled_queries"],
        "source_roles": source_roles,
        "source_strategy": source_strategy,
        "coverage_claim": resolved_source_policy["coverage_claim"],
        "seed_papers": _normalize_seed_papers(intake.get("seed_papers", [])),
        "ranking": _clean_text(intake.get("ranking")) or "composite",
        "pagination": pagination,
        "stopping": _normalize_stopping(intake.get("stopping", {}), mode),
        "input_files": input_files,
        "policy_versions": policy_versions,
        "assumptions": _unique_strings(assumptions),
        "unresolved_questions": _unique_strings(unresolved),
        "scope_review": scope_review,
        "requested_downstream_stages": requested_downstream,
        "execution_plan": {},
        "confirmation": None,
    }
    protocol["execution_plan"] = _execution_plan(protocol, requested_downstream)
    protocol["protocol_id"] = protocol_id_for(protocol)
    issues = validate_protocol(protocol)
    if issues:
        raise ProtocolError(_format_issues(issues))
    return protocol


def validate_protocol(
    protocol: Mapping[str, Any], *, require_runnable: bool = False
) -> tuple[ProtocolIssue, ...]:
    """Validate Search Protocol 1.2 and readable/runnable 1.0/1.1 documents."""

    issues: list[ProtocolIssue] = []
    if not isinstance(protocol, Mapping):
        return (ProtocolIssue("$", "invalid-type", "protocol must be a JSON object"),)

    def enum(path: str, allowed: Sequence[str]) -> None:
        if protocol.get(path) not in allowed:
            issues.append(ProtocolIssue(path, "invalid-enum", f"{path} must be one of: {', '.join(allowed)}"))

    version = protocol.get("protocol_version")
    if version not in {PROTOCOL_VERSION, *LEGACY_PROTOCOL_VERSIONS}:
        issues.append(
            ProtocolIssue(
                "protocol_version",
                "unsupported-version",
                f"protocol_version must be {PROTOCOL_VERSION}, 1.1, or 1.0",
            )
        )
    is_current = version == PROTOCOL_VERSION
    has_interaction_contract = version in {PROTOCOL_VERSION, "1.1"}
    bound_brief: dict[str, Any] | None = None
    enum("status", PROTOCOL_STATUSES)
    enum("mode", MODES)
    enum("workflow", WORKFLOWS)
    enum(
        "journal_pool_mode",
        JOURNAL_POOL_MODES if is_current else ("strict-and-supplement", "strict-only"),
    )
    enum("ranking", RANKING_MODES)

    if is_current:
        enum("research_purpose", RESEARCH_PURPOSES)
        enum("source_strategy", SOURCE_STRATEGIES)
        mode = protocol.get("mode")
        strategy = protocol.get("source_strategy")
        if mode == "quick" and strategy == "systematic":
            issues.append(
                ProtocolIssue(
                    "source_strategy",
                    "mode-strategy-mismatch",
                    "quick mode cannot use the systematic source strategy",
                )
            )
        if mode == "systematic" and strategy != "systematic":
            issues.append(
                ProtocolIssue(
                    "source_strategy",
                    "mode-strategy-mismatch",
                    "systematic mode requires the systematic source strategy",
                )
            )
        if not isinstance(protocol.get("coverage_claim"), str) or not protocol.get("coverage_claim", "").strip():
            issues.append(ProtocolIssue("coverage_claim", "required-value", "coverage_claim must be a non-empty string"))
        scope = protocol.get("journal_scope")
        required_scope = {
            "preset", "profile_id", "profile_version", "as_of", "review_due",
            "profile_hash", "filter_mode", "candidate_label",
        }
        if not isinstance(scope, Mapping):
            issues.append(ProtocolIssue("journal_scope", "invalid-type", "journal_scope must be an object"))
        else:
            allowed_scope = required_scope | {"custom_profile_path", "custom_profile_hash"}
            if not required_scope.issubset(scope) or set(scope) - allowed_scope:
                issues.append(ProtocolIssue("journal_scope", "invalid-fields", "journal_scope has missing or unexpected fields"))
            if scope.get("preset") not in journal_profile.PROFILE_PRESETS:
                issues.append(ProtocolIssue("journal_scope.preset", "invalid-enum", "invalid journal scope preset"))
            if scope.get("filter_mode") not in journal_profile.FILTER_MODES:
                issues.append(ProtocolIssue("journal_scope.filter_mode", "invalid-enum", "invalid journal filter mode"))
            for field in ("profile_id", "profile_version", "as_of", "review_due", "candidate_label"):
                if not isinstance(scope.get(field), str) or not scope.get(field, "").strip():
                    issues.append(ProtocolIssue(f"journal_scope.{field}", "required-value", f"{field} is required"))
            if not re.fullmatch(r"sha256:[0-9a-f]{64}", _clean_text(scope.get("profile_hash"))):
                issues.append(ProtocolIssue("journal_scope.profile_hash", "invalid-hash", "profile_hash must use sha256:<64 hex>"))
            preset = scope.get("preset")
            expected_mode = {
                "core-top": "strict-only",
                "core-engineering": "strict-and-supplement",
                "broad-ranked": "broad-ranked",
                "custom": "custom",
            }.get(preset)
            if expected_mode and protocol.get("journal_pool_mode") != expected_mode:
                issues.append(ProtocolIssue("journal_pool_mode", "scope-mismatch", "journal_pool_mode does not match journal_scope"))
            if preset == "custom":
                if not Path(_clean_text(scope.get("custom_profile_path"))).is_absolute():
                    issues.append(ProtocolIssue("journal_scope.custom_profile_path", "not-absolute", "custom profile path must be absolute"))
                if scope.get("custom_profile_hash") != scope.get("profile_hash"):
                    issues.append(ProtocolIssue("journal_scope.custom_profile_hash", "hash-mismatch", "custom profile hash must match profile_hash"))
        try:
            bound_brief = research_brief_from_protocol(
                protocol, require_current=True
            )
        except ProtocolError as exc:
            message = str(exc)
            issues.append(
                ProtocolIssue(
                    "policy_versions",
                    (
                        "terminology-pack-changed"
                        if "terminology pack changed" in message
                        else "invalid-research-brief"
                    ),
                    message,
                )
            )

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
            allowed_roles = SOURCE_ROLES if is_current else tuple(dict.fromkeys((*LEGACY_SOURCE_ROLES, *SOURCE_ROLES)))
            if role.get("role") not in allowed_roles:
                issues.append(ProtocolIssue(path + ".role", "invalid-enum", "invalid source role"))
            if not _clean_text(role.get("source")):
                issues.append(ProtocolIssue(path + ".source", "required-value", "source is required"))
            if not isinstance(role.get("required"), bool):
                issues.append(ProtocolIssue(path + ".required", "invalid-type", "required must be boolean"))
            if is_current:
                if role.get("availability_hint", "enabled") not in source_policy.AVAILABILITY_HINTS:
                    issues.append(ProtocolIssue(path + ".availability_hint", "invalid-enum", "invalid source availability hint"))
                if role.get("activation", "always") not in {"always", "on-discovery-failure", "when-requested", "when-provided"}:
                    issues.append(ProtocolIssue(path + ".activation", "invalid-enum", "invalid source activation"))
                contribution = role.get("counts_discovery_contribution", role.get("role") in source_policy.DISCOVERY_CONTRIBUTION_ROLES)
                if not isinstance(contribution, bool):
                    issues.append(ProtocolIssue(path + ".counts_discovery_contribution", "invalid-type", "discovery contribution flag must be boolean"))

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

    if has_interaction_contract:
        date_range = protocol.get("date_range")
        if not isinstance(date_range, Mapping):
            issues.append(ProtocolIssue("date_range", "invalid-type", "date_range must be an object"))
        else:
            for key in ("from", "to"):
                value = date_range.get(key)
                if value is not None:
                    try:
                        date.fromisoformat(value)
                    except (TypeError, ValueError):
                        issues.append(ProtocolIssue(f"date_range.{key}", "invalid-date", "date must be null or YYYY-MM-DD"))
            if date_range.get("database_years") != year_range:
                issues.append(ProtocolIssue("date_range.database_years", "year-mismatch", "database_years must match year_range"))
            if not isinstance(date_range.get("interpretation"), str):
                issues.append(ProtocolIssue("date_range.interpretation", "invalid-type", "interpretation must be a string"))

        scope = protocol.get("scope_review")
        if not isinstance(scope, Mapping):
            issues.append(ProtocolIssue("scope_review", "invalid-type", "scope_review must be an object"))
        else:
            if scope.get("state") not in SCOPE_STATES:
                issues.append(ProtocolIssue("scope_review.state", "invalid-enum", "invalid scope-review state"))
            questions = scope.get("questions")
            if not isinstance(questions, list) or len(questions) > 5:
                issues.append(ProtocolIssue("scope_review.questions", "invalid-count", "scope_review must contain at most five questions"))
            else:
                legacy_definitions = {
                    item["id"]: item
                    for item in LEGACY_SCOPE_QUESTION_DEFINITIONS
                }
                brief_questions = {
                    research_brief.SCOPE_ID_BY_DIMENSION[item["dimension"]]: item
                    for item in (bound_brief or {}).get("questions", [])
                    if isinstance(item, Mapping)
                }
                known_ids = set(legacy_definitions) | set(brief_questions)
                for index, item in enumerate(questions):
                    path = f"scope_review.questions[{index}]"
                    if not isinstance(item, Mapping) or item.get("id") not in known_ids:
                        issues.append(ProtocolIssue(path, "invalid-question", "unknown scope question"))
                        continue
                    definition = (
                        brief_questions.get(item["id"])
                        or legacy_definitions[item["id"]]
                    )
                    allowed = {
                        option["value"] for option in definition["options"]
                    }
                    answer = item.get("answer")
                    if not isinstance(answer, list) or any(value not in allowed for value in answer):
                        issues.append(ProtocolIssue(path + ".answer", "invalid-answer", "answer contains an unsupported option"))
                    if item.get("status") not in {"open", "resolved"}:
                        issues.append(ProtocolIssue(path + ".status", "invalid-enum", "question status must be open or resolved"))
            for field in ("field_sources", "defaults"):
                if not isinstance(scope.get(field), Mapping):
                    issues.append(ProtocolIssue(f"scope_review.{field}", "invalid-type", f"{field} must be an object"))
            if not isinstance(scope.get("risks"), list):
                issues.append(ProtocolIssue("scope_review.risks", "invalid-type", "risks must be an array"))
            open_count = sum(
                isinstance(item, Mapping) and item.get("status") == "open"
                for item in (questions or [])
            ) if isinstance(questions, list) else 0
            if scope.get("state") == "needs-review" and open_count == 0:
                issues.append(ProtocolIssue("scope_review.state", "state-mismatch", "needs-review requires an open question"))
            if scope.get("state") in {"ready", "resolved"} and open_count:
                issues.append(ProtocolIssue("scope_review.state", "state-mismatch", "ready/resolved scope cannot contain open questions"))

        requested = protocol.get("requested_downstream_stages")
        if not isinstance(requested, list) or any(stage not in DOWNSTREAM_STAGES for stage in requested):
            issues.append(ProtocolIssue("requested_downstream_stages", "invalid-stage", "invalid downstream stage"))
        execution = protocol.get("execution_plan")
        if not isinstance(execution, Mapping):
            issues.append(ProtocolIssue("execution_plan", "invalid-type", "execution_plan must be an object"))
        else:
            for key in ("query_count", "page_count", "request_limit", "record_limit"):
                value = execution.get(key)
                if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                    issues.append(ProtocolIssue(f"execution_plan.{key}", "invalid-count", f"{key} must be non-negative"))
            if execution.get("duration_class") not in {"short", "medium", "long"}:
                issues.append(ProtocolIssue("execution_plan.duration_class", "invalid-enum", "invalid duration class"))
            if execution.get("requested_stages") != ["finder", *requested]:
                issues.append(ProtocolIssue("execution_plan.requested_stages", "stage-mismatch", "requested stages do not match protocol"))
            authorized = execution.get("authorized_stages")
            if not isinstance(authorized, list) or any(stage != "finder" for stage in authorized):
                issues.append(ProtocolIssue("execution_plan.authorized_stages", "invalid-stage", "only Finder can be authorized by protocol confirmation"))
            expected_execution = _execution_plan(protocol, requested if isinstance(requested, list) else [])
            expected_execution["authorized_stages"] = authorized if isinstance(authorized, list) else []
            if dict(execution) != expected_execution:
                issues.append(ProtocolIssue("execution_plan", "plan-mismatch", "execution plan does not match queries, sources, pagination, and requested stages"))

    expected_id = protocol_id_for(protocol)
    if protocol.get("protocol_id") != expected_id:
        issues.append(ProtocolIssue("protocol_id", "identity-mismatch", f"protocol_id must be {expected_id}"))

    confirmation = protocol.get("confirmation")
    if confirmation is not None:
        if not isinstance(confirmation, Mapping):
            issues.append(ProtocolIssue("confirmation", "invalid-type", "confirmation must be null or an object"))
        else:
            kinds = CONFIRMATION_KINDS if has_interaction_contract else ("implicit-quick", "explicit")
            if confirmation.get("kind") not in kinds:
                issues.append(ProtocolIssue("confirmation.kind", "invalid-enum", "invalid confirmation kind"))
            if has_interaction_contract and confirmation.get("choice") not in CONFIRMATION_CHOICES:
                issues.append(ProtocolIssue("confirmation.choice", "invalid-enum", "invalid confirmation choice"))
            elif has_interaction_contract:
                expected_scope_state = (
                    "defaults-accepted" if confirmation.get("choice") == "defaults" else "resolved"
                )
                if protocol.get("scope_review", {}).get("state") != expected_scope_state:
                    issues.append(ProtocolIssue("scope_review.state", "choice-mismatch", "scope state does not match confirmation choice"))
            if confirmation.get("protocol_hash") != canonical_protocol_hash(protocol):
                issues.append(ProtocolIssue("confirmation.protocol_hash", "confirmation-mismatch", "confirmation hash does not match the current protocol"))

    if require_runnable:
        if protocol.get("status") != "confirmed":
            issues.append(ProtocolIssue("status", "not-confirmed", "protocol is not confirmed"))
        if not isinstance(confirmation, Mapping):
            issues.append(ProtocolIssue("confirmation", "missing-confirmation", "confirmed protocol requires a confirmation record"))
        if has_interaction_contract:
            scope = protocol.get("scope_review", {})
            if scope.get("state") not in {"defaults-accepted", "resolved"}:
                issues.append(ProtocolIssue("scope_review.state", "scope-not-accepted", "scope draft has not been accepted"))
            if "finder" not in protocol.get("execution_plan", {}).get("authorized_stages", []):
                issues.append(ProtocolIssue("execution_plan.authorized_stages", "finder-not-authorized", "Finder execution has not been authorized"))
        if protocol.get("mode") == "systematic":
            if protocol.get("unresolved_questions"):
                issues.append(ProtocolIssue("unresolved_questions", "unresolved-boundary", "systematic protocol has unresolved questions"))
            if isinstance(confirmation, Mapping) and confirmation.get("kind") != "explicit":
                issues.append(ProtocolIssue("confirmation.kind", "explicit-required", "systematic protocol requires explicit confirmation"))
            if has_interaction_contract and isinstance(confirmation, Mapping) and confirmation.get("choice") != "resolved":
                issues.append(ProtocolIssue("confirmation.choice", "resolved-required", "systematic protocol requires resolved scope answers"))
    return tuple(issues)


def _format_issues(issues: Iterable[ProtocolIssue]) -> str:
    return "; ".join(f"{issue.path}: {issue.message}" for issue in issues)


def revise_protocol(protocol: Mapping[str, Any], answers: Mapping[str, Any]) -> dict[str, Any]:
    """Apply answers only to questions declared by the current draft."""

    if protocol.get("protocol_version") != PROTOCOL_VERSION:
        raise ProtocolError("only Search Protocol 1.2 drafts can be revised")
    if protocol.get("status") != "draft":
        raise ProtocolError("only a draft protocol can be revised")
    if not isinstance(answers, Mapping):
        raise ProtocolError("answers must be a JSON object keyed by scope question id")
    original_brief = research_brief_from_protocol(protocol)
    if original_brief is not None:
        revised = deepcopy(dict(protocol))
        try:
            revised_brief = research_brief.revise_research_brief(
                original_brief, answers
            )
        except research_brief.ResearchBriefError as exc:
            raise ProtocolError(str(exc)) from exc
        revised["policy_versions"] = _bind_research_brief(
            {
                key: value
                for key, value in revised["policy_versions"].items()
                if key != RESEARCH_BRIEF_POLICY_KEY
                and not key.startswith(TERMINOLOGY_VERSION_PREFIX)
                and not key.startswith(TERMINOLOGY_HASH_PREFIX)
            },
            revised_brief,
        )
        revised["scope_review"] = research_brief.scope_review_from_brief(
            revised_brief
        )
        updated_fields = research_brief.protocol_fields_from_brief(
            revised_brief, {}
        )
        for field, values in updated_fields.items():
            revised[field] = _unique_strings(values)
        resolved_prompts = {
            item["prompt"]
            for item in revised_brief["questions"]
            if item["status"] == "resolved"
        }
        revised["unresolved_questions"] = [
            item
            for item in revised["unresolved_questions"]
            if item not in resolved_prompts
        ]
        old_brief_assumptions = set(original_brief["assumptions"])
        retained_assumptions = [
            item
            for item in revised["assumptions"]
            if item not in old_brief_assumptions
        ]
        revised["assumptions"] = _unique_strings(
            [*retained_assumptions, *revised_brief["assumptions"]]
        )
        preserved_groups = {
            kind: [
                group
                for group in revised["concept_groups"][kind]
                if _clean_text(group.get("name")).casefold()
                not in BRIEF_SCOPE_GROUP_NAMES
            ]
            for kind in ("required", "optional", "exclude")
        }
        revised["concept_groups"] = _normalize_concept_groups(
            research_brief.resolve_concept_groups(
                revised_brief, explicit=preserved_groups
            )
        )
        revised["compiled_queries"] = compile_queries(
            revised["concept_groups"]
        )
        revised["execution_plan"] = _execution_plan(
            revised, revised["requested_downstream_stages"]
        )
        revised["confirmation"] = None
        revised["protocol_id"] = protocol_id_for(revised)
        issues = validate_protocol(revised)
        if issues:
            raise ProtocolError(_format_issues(issues))
        return revised
    revised = deepcopy(dict(protocol))
    questions = revised["scope_review"]["questions"]
    by_id = {item["id"]: item for item in questions}
    unknown = sorted(set(answers) - set(by_id))
    if unknown:
        raise ProtocolError("unknown scope question id(s): " + ", ".join(unknown))
    for question_id, raw in answers.items():
        question = by_id[question_id]
        values = _unique_strings(raw)
        definition = next(
            item
            for item in LEGACY_SCOPE_QUESTION_DEFINITIONS
            if item["id"] == question_id
        )
        allowed = {item["value"] for item in definition["options"]}
        invalid = [value for value in values if value not in allowed]
        if not values or invalid:
            raise ProtocolError(
                f"invalid answer for {question_id}: " + (", ".join(invalid) if invalid else "empty selection")
            )
        if definition["selection_mode"] == "single" and len(values) != 1:
            raise ProtocolError(f"{question_id} accepts exactly one option")
        for field, field_values in _values_for_question(question_id, values).items():
            revised[field] = _unique_strings(field_values)
            revised["scope_review"]["field_sources"][field] = "user-confirmed"
        question["answer"] = values
        question["status"] = "resolved"
    prompts = {item["prompt"] for item in questions if item["status"] == "resolved"}
    revised["unresolved_questions"] = [
        item for item in revised["unresolved_questions"] if item not in prompts
    ]
    all_resolved = all(item["status"] == "resolved" for item in questions)
    revised["scope_review"]["state"] = "resolved" if all_resolved else "needs-review"
    if all_resolved:
        revised["scope_review"]["risks"] = []
        revised["assumptions"] = [
            item for item in revised["assumptions"]
            if item != "Scope defaults are provisional until the researcher confirms or revises them."
        ]
    if questions:
        preserved_groups = {
            kind: [
                group
                for group in revised["concept_groups"][kind]
                if _clean_text(group.get("name")).casefold() not in AUTO_SCOPE_GROUP_NAMES
            ]
            for kind in ("required", "optional", "exclude")
        }
        revised["concept_groups"] = _synthesized_concept_groups(
            revised["research_question"], preserved_groups, revised
        )
        revised["concept_groups"] = _apply_scope_concepts(
            revised["concept_groups"], revised["scope_review"], mode=revised["mode"]
        )
    revised["compiled_queries"] = compile_queries(revised["concept_groups"])
    revised["execution_plan"] = _execution_plan(
        revised, revised["requested_downstream_stages"]
    )
    revised["confirmation"] = None
    revised["protocol_id"] = protocol_id_for(revised)
    issues = validate_protocol(revised)
    if issues:
        raise ProtocolError(_format_issues(issues))
    return revised


def confirm_protocol(
    protocol: Mapping[str, Any], *, choice: str = "resolved", kind: str = "explicit"
) -> dict[str, Any]:
    """Return a confirmed copy tied to the current canonical protocol hash."""

    legacy = protocol.get("protocol_version") == LEGACY_PROTOCOL_VERSION
    kinds = ("implicit-quick", "explicit") if legacy else CONFIRMATION_KINDS
    if kind not in kinds:
        raise ProtocolError(f"confirmation kind must be one of: {', '.join(kinds)}")
    if not legacy and choice not in CONFIRMATION_CHOICES:
        raise ProtocolError(f"confirmation choice must be one of: {', '.join(CONFIRMATION_CHOICES)}")
    issues = validate_protocol(protocol)
    if issues:
        raise ProtocolError(_format_issues(issues))
    if protocol.get("mode") == "systematic":
        if kind != "explicit":
            raise ProtocolError("systematic protocol requires explicit confirmation")
        if protocol.get("unresolved_questions"):
            raise ProtocolError("systematic protocol cannot be confirmed while unresolved questions remain")
    confirmed = deepcopy(dict(protocol))
    if not legacy:
        if choice == "defaults":
            if confirmed.get("mode") != "quick":
                raise ProtocolError("only quick search can accept provisional defaults")
            confirmed["scope_review"]["state"] = "defaults-accepted"
        else:
            open_questions = [
                item["id"] for item in confirmed["scope_review"]["questions"]
                if item["status"] != "resolved"
            ]
            if open_questions:
                raise ProtocolError("resolved confirmation requires answers for: " + ", ".join(open_questions))
            confirmed["scope_review"]["state"] = "resolved"
        confirmed["execution_plan"]["authorized_stages"] = ["finder"]
    confirmed["status"] = "confirmed"
    confirmed["protocol_id"] = protocol_id_for(confirmed)
    confirmed["confirmation"] = {
        "kind": kind,
        **({"choice": choice} if not legacy else {}),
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
    "CONFIRMATION_CHOICES",
    "CONFIRMATION_KINDS",
    "DOWNSTREAM_STAGES",
    "JOURNAL_POOL_MODES",
    "LEGACY_PROTOCOL_VERSION",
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
    "research_brief_from_protocol",
    "resolve_input_files",
    "revise_protocol",
    "save_protocol",
    "substantive_protocol",
    "validate_protocol",
]
