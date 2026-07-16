"""Deterministic Research Brief 1.0 and lithium terminology helpers.

The brief is scientific intake only. It cannot authorize execution and it
contains no source, query, journal, date, pagination, cost, or confirmation
fields. Search Protocol 1.2 remains the executable Finder contract.
"""

from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Iterable, Mapping, Sequence


BRIEF_VERSION = "1.0"
PACK_SCHEMA_VERSION = "1.0"
SCRIPT_DIR = Path(__file__).resolve().parent
SHARED_DIR = SCRIPT_DIR.parents[2] / "shared"
PACK_DIR = SHARED_DIR / "terminology-packs"
PACK_IDS = (
    "battery-core",
    "materials-interfaces",
    "thermal-management-heating",
    "state-estimation-diagnostics",
    "safety-thermal-runaway",
    "aging-health",
    "recycling-second-life",
)
DIMENSIONS = (
    "object_system",
    "chemistry_material",
    "operating_condition",
    "intervention_mechanism",
    "outcome",
    "evidence_requirement",
    "exclusions",
)
DIMENSION_IDS = {dimension.replace("_", "-"): dimension for dimension in DIMENSIONS}
SCOPE_ID_BY_DIMENSION = {
    "object_system": "system-level",
    "chemistry_material": "battery-chemistry",
    "operating_condition": "heating-route",
    "intervention_mechanism": "research-route",
    "outcome": "priority-outcomes",
    "evidence_requirement": "experimental-evidence",
    "exclusions": "exclude-adjacent",
}
SOURCE_VALUES = {
    "user-supplied",
    "question-derived",
    "proposed-default",
    "user-confirmed",
    "unspecified",
}
FORBIDDEN_BRIEF_KEYS = {
    "compiled_queries",
    "confirmation",
    "date_range",
    "execution_plan",
    "journal_scope",
    "pagination",
    "protocol_id",
    "source_roles",
    "source_strategy",
    "year_range",
}

FIELD_DIMENSIONS = {
    "system_levels": "object_system",
    "battery_chemistries": "chemistry_material",
    "materials": "chemistry_material",
    "operating_conditions": "operating_condition",
    "interventions": "intervention_mechanism",
    "outcomes": "outcome",
    "evidence_types": "evidence_requirement",
    "study_designs": "evidence_requirement",
    "exclusion_criteria": "exclusions",
}

CONCEPT_DIMENSIONS = {
    "cell": "object_system",
    "module": "object_system",
    "pack": "object_system",
    "electrode": "object_system",
    "anode": "object_system",
    "cathode": "object_system",
    "lithium-ion-battery": "chemistry_material",
    "lfp-battery": "chemistry_material",
    "nmc-battery": "chemistry_material",
    "solid-state-battery": "chemistry_material",
    "lithium-metal-battery": "chemistry_material",
    "silicon-anode": "chemistry_material",
    "electrolyte": "chemistry_material",
    "solid-electrolyte": "chemistry_material",
    "sei": "chemistry_material",
    "cei": "chemistry_material",
    "low-temperature": "operating_condition",
    "drive-cycle": "operating_condition",
    "thermal-management": "intervention_mechanism",
    "battery-heating": "intervention_mechanism",
    "internal-heating": "intervention_mechanism",
    "external-heating": "intervention_mechanism",
    "hybrid-heating": "intervention_mechanism",
    "interface-engineering": "intervention_mechanism",
    "state-estimation": "intervention_mechanism",
    "equivalent-circuit-model": "intervention_mechanism",
    "kalman-filter": "intervention_mechanism",
    "data-driven-diagnostics": "intervention_mechanism",
    "thermal-runaway": "intervention_mechanism",
    "thermal-runaway-propagation": "intervention_mechanism",
    "internal-short-circuit": "intervention_mechanism",
    "propagation-mitigation": "intervention_mechanism",
    "early-warning": "intervention_mechanism",
    "battery-aging": "intervention_mechanism",
    "calendar-aging": "intervention_mechanism",
    "cycle-aging": "intervention_mechanism",
    "accelerated-aging": "intervention_mechanism",
    "battery-recycling": "intervention_mechanism",
    "direct-recycling": "intervention_mechanism",
    "hydrometallurgy": "intervention_mechanism",
    "pyrometallurgy": "intervention_mechanism",
    "second-life": "intervention_mechanism",
    "remanufacturing": "intervention_mechanism",
    "soc": "outcome",
    "soh": "outcome",
    "heating-rate": "outcome",
    "temperature-uniformity": "outcome",
    "energy-consumption": "outcome",
    "capacity-fade": "outcome",
    "resistance-growth": "outcome",
    "remaining-useful-life": "outcome",
    "material-recovery": "outcome",
    "life-cycle-assessment": "outcome",
    "abuse-test": "evidence_requirement",
}

BROAD_CONCEPTS = {
    "thermal-management",
    "battery-heating",
    "state-estimation",
    "thermal-runaway",
    "thermal-runaway-propagation",
    "battery-aging",
    "battery-recycling",
}

TOPIC_QUESTION_ORDER = {
    "materials-interfaces": (
        "chemistry_material", "object_system", "operating_condition",
        "outcome", "evidence_requirement", "exclusions",
    ),
    "thermal-management-heating": (
        "object_system", "chemistry_material", "intervention_mechanism",
        "outcome", "evidence_requirement", "exclusions", "operating_condition",
    ),
    "state-estimation-diagnostics": (
        "object_system", "chemistry_material", "operating_condition",
        "intervention_mechanism", "evidence_requirement", "exclusions",
    ),
    "safety-thermal-runaway": (
        "object_system", "chemistry_material", "intervention_mechanism",
        "evidence_requirement", "exclusions", "operating_condition",
    ),
    "aging-health": (
        "chemistry_material", "operating_condition", "intervention_mechanism",
        "outcome", "evidence_requirement", "object_system", "exclusions",
    ),
    "recycling-second-life": (
        "chemistry_material", "intervention_mechanism", "outcome",
        "evidence_requirement", "exclusions", "object_system",
    ),
    "battery-core": (
        "object_system", "chemistry_material", "intervention_mechanism",
        "outcome", "evidence_requirement", "exclusions",
    ),
}

BASE_QUESTION_SPECS = {
    "object_system": {
        "prompt": "Which physical object or system level should bound inclusion?",
        "selection_mode": "multiple",
        "options": [
            ("electrode or interface", "Electrode or interface"),
            ("battery cell", "Cell"),
            ("battery module", "Module"),
            ("battery pack", "Battery pack"),
        ],
        "default": ["battery cell", "battery module", "battery pack"],
        "risk": ("object-boundary-open", "Mixing material, cell, module, and pack evidence can change both recall and comparability."),
    },
    "chemistry_material": {
        "prompt": "Which chemistry or material boundary should define inclusion?",
        "selection_mode": "multiple",
        "options": [
            ("lithium-ion battery", "Lithium-ion, chemistry unrestricted"),
            ("lithium iron phosphate battery", "Lithium iron phosphate"),
            ("NMC battery", "Nickel manganese cobalt"),
            ("lithium-metal battery", "Lithium metal"),
            ("solid-state battery", "Solid-state lithium battery"),
        ],
        "default": ["lithium-ion battery"],
        "risk": ("chemistry-boundary-open", "Chemistry and material choices change terminology, operating limits, and transferable evidence."),
    },
    "operating_condition": {
        "prompt": "Which operating condition should bound retrieval and inclusion?",
        "selection_mode": "multiple",
        "options": [
            ("condition not restricted", "No operating-condition restriction"),
            ("low temperature", "Low temperature"),
            ("elevated temperature", "Elevated temperature"),
            ("fast charging", "Fast charging"),
            ("dynamic load profile", "Dynamic load profile"),
            ("storage", "Storage"),
        ],
        "default": ["condition not restricted"],
        "risk": ("condition-boundary-open", "Unrestricted operating conditions can mix evidence produced under materially different stressors."),
    },
    "intervention_mechanism": {
        "prompt": "Which intervention or mechanism focus should bound the search?",
        "selection_mode": "multiple",
        "options": [],
        "default": [],
        "risk": ("mechanism-boundary-open", "A broad mechanism family can retrieve adjacent approaches that answer different technical questions."),
    },
    "outcome": {
        "prompt": "Which outcome should determine topical inclusion or priority?",
        "selection_mode": "multiple",
        "options": [],
        "default": [],
        "risk": ("outcome-boundary-open", "Different outcomes can retain technically related papers that do not answer the same research objective."),
    },
    "evidence_requirement": {
        "prompt": "What evidence level should affect inclusion?",
        "selection_mode": "single",
        "options": [
            ("experimental validation required", "Require experimental validation"),
            ("experimental validation preferred", "Prefer experiments but retain modeling"),
            ("modeling and experimental evidence", "Treat modeling and experiments equally"),
        ],
        "default": ["experimental validation preferred"],
        "risk": ("evidence-boundary-open", "Allowing modeling studies improves technical coverage but does not establish experimental validation."),
    },
    "exclusions": {
        "prompt": "Which adjacent evidence should be excluded from inclusion?",
        "selection_mode": "multiple",
        "options": [
            ("Review", "Review articles"),
            ("Perspective", "Perspectives and editorials"),
            ("Conference Paper", "Conference papers"),
            ("simulation only", "Simulation-only studies"),
            ("adjacent strategy only", "Adjacent strategies without the target mechanism"),
        ],
        "default": ["Review", "Perspective", "Conference Paper"],
        "risk": ("exclusion-boundary-open", "Unstated exclusions can increase screening noise and change the included evidence set."),
    },
}

TOPIC_OPTIONS = {
    "materials-interfaces": {
        "intervention_mechanism": [
            ("interface engineering", "Interface engineering"),
            ("interfacial modification", "Interfacial modification"),
            ("solid electrolyte interphase", "SEI formation or control"),
        ],
        "outcome": [
            ("interfacial stability", "Interfacial stability"),
            ("capacity retention", "Capacity retention"),
            ("ionic conductivity", "Ionic conductivity"),
        ],
    },
    "thermal-management-heating": {
        "intervention_mechanism": [
            ("internal heating", "Internal heating"),
            ("external heating", "External heating"),
            ("hybrid heating", "Hybrid heating"),
        ],
        "outcome": [
            ("heating rate", "Heating rate"),
            ("energy consumption", "Energy consumption"),
            ("temperature uniformity", "Temperature uniformity"),
        ],
    },
    "state-estimation-diagnostics": {
        "intervention_mechanism": [
            ("equivalent circuit model", "Equivalent-circuit methods"),
            ("Kalman filter", "Kalman-filter methods"),
            ("data-driven estimation", "Data-driven methods"),
        ],
        "outcome": [
            ("state of charge", "State of charge"),
            ("state of health", "State of health"),
            ("remaining useful life", "Remaining useful life"),
        ],
    },
    "safety-thermal-runaway": {
        "intervention_mechanism": [
            ("thermal runaway propagation", "Propagation characterization"),
            ("propagation mitigation", "Propagation mitigation"),
            ("thermal runaway early warning", "Detection or early warning"),
        ],
        "outcome": [
            ("propagation time", "Propagation time"),
            ("peak temperature", "Peak temperature"),
            ("propagation prevention", "Propagation prevention"),
        ],
    },
    "aging-health": {
        "intervention_mechanism": [
            ("calendar aging", "Calendar aging"),
            ("cycle aging", "Cycle aging"),
            ("accelerated aging", "Accelerated aging"),
        ],
        "outcome": [
            ("capacity fade", "Capacity fade"),
            ("resistance growth", "Resistance growth"),
            ("remaining useful life", "Remaining useful life"),
        ],
    },
    "recycling-second-life": {
        "intervention_mechanism": [
            ("direct recycling", "Direct recycling"),
            ("hydrometallurgy", "Hydrometallurgy"),
            ("pyrometallurgy", "Pyrometallurgy"),
            ("second-life battery", "Second-life use"),
        ],
        "outcome": [
            ("material recovery", "Material recovery"),
            ("life cycle assessment", "Environmental performance"),
            ("economic feasibility", "Economic feasibility"),
            ("second-life performance", "Second-life performance"),
        ],
    },
    "battery-core": {
        "intervention_mechanism": [
            ("materials and interfaces", "Materials and interfaces"),
            ("thermal management", "Thermal management"),
            ("battery state estimation", "State estimation and diagnostics"),
            ("battery aging", "Aging and health"),
            ("battery recycling", "Recycling or second life"),
        ],
        "outcome": [
            ("performance", "Performance"),
            ("safety", "Safety"),
            ("lifetime", "Lifetime"),
        ],
    },
}


class ResearchBriefError(ValueError):
    """Raised when a brief or terminology pack violates its deterministic contract."""


def _clean(value: Any) -> str:
    return " ".join(str(value or "").split())


def _unique(value: Any) -> list[str]:
    if value is None:
        raw: Iterable[Any] = ()
    elif isinstance(value, str):
        raw = (value,)
    elif isinstance(value, Iterable) and not isinstance(value, Mapping):
        raw = value
    else:
        raw = (value,)
    found: dict[str, str] = {}
    for item in raw:
        text = _clean(item)
        if text:
            found.setdefault(text.casefold(), text)
    return [found[key] for key in sorted(found)]


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _alias_in_text(alias: str, text: str) -> bool:
    alias_normalized = _clean(alias).casefold()
    text_normalized = _clean(text).casefold()
    if not alias_normalized:
        return False
    if re.search(r"[\u3400-\u9fff]", alias_normalized):
        return alias_normalized in text_normalized
    plural = r"(?:s|es)?" if alias_normalized[-1:].isalpha() else ""
    pattern = (
        r"(?<![\w])"
        + re.escape(alias_normalized).replace(r"\ ", r"[\s-]+")
        + plural
        + r"(?![\w])"
    )
    return re.search(pattern, text_normalized) is not None


def validate_pack(pack: Mapping[str, Any]) -> None:
    if not isinstance(pack, Mapping):
        raise ResearchBriefError("terminology pack must be an object")
    if set(pack) != {"schema_version", "pack_id", "version", "concepts"}:
        raise ResearchBriefError("terminology pack has missing or unsupported fields")
    if pack.get("schema_version") != PACK_SCHEMA_VERSION:
        raise ResearchBriefError("unsupported terminology pack schema version")
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", _clean(pack.get("pack_id"))):
        raise ResearchBriefError("invalid terminology pack id")
    if not re.fullmatch(r"\d+\.\d+\.\d+", _clean(pack.get("version"))):
        raise ResearchBriefError("invalid terminology pack version")
    concepts = pack.get("concepts")
    if not isinstance(concepts, list) or not concepts:
        raise ResearchBriefError("terminology pack concepts must be a non-empty array")
    seen: set[str] = set()
    for concept in concepts:
        if not isinstance(concept, Mapping) or set(concept) != {
            "id", "aliases", "hierarchy", "ambiguity_notes",
        }:
            raise ResearchBriefError("terminology concepts may contain only aliases, hierarchy, and ambiguity notes")
        concept_id = _clean(concept.get("id"))
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", concept_id) or concept_id in seen:
            raise ResearchBriefError("terminology concept ids must be unique kebab-case values")
        seen.add(concept_id)
        aliases = concept.get("aliases")
        hierarchy = concept.get("hierarchy")
        notes = concept.get("ambiguity_notes")
        if not isinstance(aliases, list) or not _unique(aliases):
            raise ResearchBriefError(f"{concept_id}: aliases must be a non-empty array")
        if not isinstance(hierarchy, Mapping) or set(hierarchy) != {"broader", "narrower"}:
            raise ResearchBriefError(f"{concept_id}: hierarchy must contain broader and narrower arrays")
        if any(not isinstance(hierarchy.get(key), list) for key in ("broader", "narrower")):
            raise ResearchBriefError(f"{concept_id}: hierarchy values must be arrays")
        if not isinstance(notes, list):
            raise ResearchBriefError(f"{concept_id}: ambiguity_notes must be an array")


def load_pack(pack_id: str) -> tuple[dict[str, Any], dict[str, str]]:
    if pack_id not in PACK_IDS:
        raise ResearchBriefError(f"unknown terminology pack: {pack_id}")
    path = PACK_DIR / f"{pack_id}.json"
    try:
        pack = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ResearchBriefError(f"cannot load terminology pack {pack_id}: {exc}") from exc
    validate_pack(pack)
    if pack["pack_id"] != pack_id:
        raise ResearchBriefError(f"terminology pack filename/id mismatch: {pack_id}")
    return pack, {
        "pack_id": pack_id,
        "version": pack["version"],
        "sha256": _sha256(path),
    }


def load_selected_packs(question: str) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    selected = ["battery-core"]
    for pack_id in PACK_IDS[1:]:
        pack, _ = load_pack(pack_id)
        if any(
            _alias_in_text(alias, question)
            for concept in pack["concepts"]
            for alias in concept["aliases"]
        ):
            selected.append(pack_id)
    packs: list[dict[str, Any]] = []
    identities: list[dict[str, str]] = []
    for pack_id in selected:
        pack, identity = load_pack(pack_id)
        packs.append(pack)
        identities.append(identity)
    return packs, identities


def validate_pack_identities(identities: Any, *, require_current: bool = False) -> None:
    if not isinstance(identities, list) or not identities:
        raise ResearchBriefError("terminology_packs must be a non-empty array")
    seen: set[str] = set()
    for identity in identities:
        if not isinstance(identity, Mapping) or set(identity) != {"pack_id", "version", "sha256"}:
            raise ResearchBriefError("invalid terminology pack identity")
        pack_id = _clean(identity.get("pack_id"))
        if pack_id in seen or pack_id not in PACK_IDS:
            raise ResearchBriefError("terminology pack identities must be unique and bundled")
        seen.add(pack_id)
        if not re.fullmatch(r"\d+\.\d+\.\d+", _clean(identity.get("version"))):
            raise ResearchBriefError(f"{pack_id}: invalid pack version")
        if not re.fullmatch(r"[0-9a-f]{64}", _clean(identity.get("sha256"))):
            raise ResearchBriefError(f"{pack_id}: invalid pack hash")
        if require_current:
            _, current = load_pack(pack_id)
            if dict(identity) != current:
                raise ResearchBriefError(f"terminology pack changed after planning: {pack_id}")


def _concepts(packs: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    return [
        {"pack_id": pack["pack_id"], **dict(concept)}
        for pack in packs
        for concept in pack["concepts"]
    ]


def _concept_matches(question: str, packs: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    matches = []
    for concept in _concepts(packs):
        matched_aliases = [
            alias for alias in concept["aliases"] if _alias_in_text(alias, question)
        ]
        if matched_aliases:
            matches.append({**concept, "matched_aliases": matched_aliases})
    return matches


def _question_topic(selected_ids: Sequence[str]) -> str:
    for pack_id in PACK_IDS[1:]:
        if pack_id in selected_ids:
            return pack_id
    return "battery-core"


def _topic_spec(dimension: str, topic: str) -> dict[str, Any]:
    spec = deepcopy(BASE_QUESTION_SPECS[dimension])
    if dimension in {"intervention_mechanism", "outcome"}:
        options = TOPIC_OPTIONS.get(topic, TOPIC_OPTIONS["battery-core"])[dimension]
        spec["options"] = options
        spec["default"] = [value for value, _ in options]
    return spec


def _structured_dimensions(intake: Mapping[str, Any]) -> tuple[dict[str, list[str]], dict[str, str]]:
    dimensions = {dimension: [] for dimension in DIMENSIONS}
    sources = {dimension: "unspecified" for dimension in DIMENSIONS}
    supplied_dimensions = intake.get("dimensions")
    if isinstance(supplied_dimensions, Mapping):
        for dimension in DIMENSIONS:
            values = _unique(supplied_dimensions.get(dimension))
            if values:
                dimensions[dimension] = values
                sources[dimension] = "user-supplied"
    for field, dimension in FIELD_DIMENSIONS.items():
        values = _unique(intake.get(field))
        if values:
            dimensions[dimension] = _unique([*dimensions[dimension], *values])
            sources[dimension] = "user-supplied"
    return dimensions, sources


def _derive_dimensions(
    question: str,
    packs: Sequence[Mapping[str, Any]],
    dimensions: dict[str, list[str]],
    sources: dict[str, str],
) -> set[str]:
    broad_dimensions: set[str] = set()
    for concept in _concept_matches(question, packs):
        dimension = CONCEPT_DIMENSIONS.get(concept["id"])
        if not dimension or sources[dimension] == "user-supplied":
            continue
        value = concept["matched_aliases"][0]
        dimensions[dimension] = _unique([*dimensions[dimension], value])
        sources[dimension] = "question-derived"
        if concept["id"] in BROAD_CONCEPTS:
            broad_dimensions.add(dimension)
    if sources["evidence_requirement"] == "unspecified":
        if re.search(r"\b(?:experiment|experimental|bench test)\b|实验|台架", question, re.I):
            dimensions["evidence_requirement"] = ["experimental validation required"]
            sources["evidence_requirement"] = "question-derived"
        elif re.search(r"\b(?:modeling|simulation)\b|模型|仿真", question, re.I):
            dimensions["evidence_requirement"] = ["modeling and experimental evidence"]
            sources["evidence_requirement"] = "question-derived"
    if sources["exclusions"] == "unspecified":
        exclusions = []
        lowered = question.casefold()
        for marker, value in (
            ("exclude review", "Review"),
            ("exclude conference", "Conference Paper"),
            ("simulation only", "simulation only"),
            ("排除综述", "Review"),
            ("排除会议", "Conference Paper"),
            ("排除仅仿真", "simulation only"),
            ("仅仿真工作", "simulation only"),
            ("纯材料改性", "material modification only"),
            ("保温", "insulation only"),
        ):
            if marker in lowered:
                exclusions.append(value)
        has_exclusion_clause = bool(
            re.search(
                r"\b(?:exclude|excluding|without|omit|omitting)\b|排除|不包括|不要",
                lowered,
            )
        )
        if has_exclusion_clause:
            for pattern, value in (
                (r"\breviews?\b|综述", "Review"),
                (r"\bperspectives?\b|\beditorials?\b|观点|社论", "Perspective"),
                (r"\bconference papers?\b|会议论文", "Conference Paper"),
                (r"\b(?:simulation|modeling)[ -]?only\b|仅仿真|纯仿真", "simulation only"),
                (r"\bmaterial modification\b|材料改性", "material modification only"),
                (r"\binsulation\b|保温", "insulation only"),
            ):
                if re.search(pattern, lowered):
                    exclusions.append(value)
        if exclusions:
            dimensions["exclusions"] = _unique(exclusions)
            sources["exclusions"] = "question-derived"
    return broad_dimensions


def create_research_brief(
    intake: Mapping[str, Any],
    *,
    question: str,
    mode: str,
) -> dict[str, Any]:
    """Create and validate a non-executable Research Brief 1.0."""

    if not question:
        raise ResearchBriefError("Research Brief 1.0 requires a research question")
    packs, identities = load_selected_packs(question)
    dimensions, sources = _structured_dimensions(intake)
    broad_dimensions = _derive_dimensions(question, packs, dimensions, sources)
    selected_ids = [identity["pack_id"] for identity in identities]
    topic = _question_topic(selected_ids)
    question_order = TOPIC_QUESTION_ORDER[topic]
    questions: list[dict[str, Any]] = []
    risks: list[dict[str, str]] = []
    if mode != "import":
        for dimension in question_order:
            if sources[dimension] in {"user-supplied", "user-confirmed"}:
                continue
            if dimensions[dimension] and dimension not in broad_dimensions:
                continue
            spec = _topic_spec(dimension, topic)
            risk = {"code": spec["risk"][0], "message": spec["risk"][1]}
            question_item = {
                "id": dimension.replace("_", "-"),
                "dimension": dimension,
                "prompt": spec["prompt"],
                "selection_mode": spec["selection_mode"],
                "options": [
                    {"value": value, "label": label}
                    for value, label in spec["options"]
                ],
                "default": list(spec["default"]),
                "answer": [],
                "status": "open",
                "risk": risk,
            }
            questions.append(question_item)
            risks.append(risk)
            dimensions[dimension] = list(spec["default"])
            sources[dimension] = "proposed-default"
            if len(questions) == 5:
                break
    assumptions = _unique(intake.get("assumptions"))
    if questions:
        assumptions.append("Scientific boundary defaults are provisional until accepted or revised.")
    brief = {
        "brief_version": BRIEF_VERSION,
        "status": "draft" if questions else "ready",
        "research_question": question,
        "dimensions": {dimension: _unique(dimensions[dimension]) for dimension in DIMENSIONS},
        "dimension_sources": sources,
        "questions": questions,
        "assumptions": _unique(assumptions),
        "risks": risks,
        "terminology_packs": identities,
    }
    validate_research_brief(brief)
    return brief


def _walk_keys(value: Any) -> Iterable[str]:
    if isinstance(value, Mapping):
        for key, child in value.items():
            yield str(key)
            yield from _walk_keys(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_keys(child)


def validate_research_brief(brief: Mapping[str, Any]) -> None:
    if not isinstance(brief, Mapping):
        raise ResearchBriefError("research brief must be an object")
    required = {
        "brief_version", "status", "research_question", "dimensions",
        "dimension_sources", "questions", "assumptions", "risks",
        "terminology_packs",
    }
    if set(brief) != required:
        raise ResearchBriefError("research brief has missing or unsupported fields")
    forbidden = sorted(FORBIDDEN_BRIEF_KEYS.intersection(_walk_keys(brief)))
    if forbidden:
        raise ResearchBriefError("research brief contains executable fields: " + ", ".join(forbidden))
    if brief.get("brief_version") != BRIEF_VERSION:
        raise ResearchBriefError("unsupported research brief version")
    if brief.get("status") not in {"draft", "ready", "resolved"}:
        raise ResearchBriefError("invalid research brief status")
    if not _clean(brief.get("research_question")):
        raise ResearchBriefError("research brief requires a research question")
    dimensions = brief.get("dimensions")
    sources = brief.get("dimension_sources")
    if not isinstance(dimensions, Mapping) or set(dimensions) != set(DIMENSIONS):
        raise ResearchBriefError("research brief dimensions are incomplete")
    if not isinstance(sources, Mapping) or set(sources) != set(DIMENSIONS):
        raise ResearchBriefError("research brief dimension_sources are incomplete")
    for dimension in DIMENSIONS:
        if not isinstance(dimensions[dimension], list) or dimensions[dimension] != _unique(dimensions[dimension]):
            raise ResearchBriefError(f"{dimension}: values must be a deterministic string array")
        if sources[dimension] not in SOURCE_VALUES:
            raise ResearchBriefError(f"{dimension}: invalid source")
    questions = brief.get("questions")
    if not isinstance(questions, list) or len(questions) > 5:
        raise ResearchBriefError("research brief must contain at most five questions")
    question_ids: set[str] = set()
    for question in questions:
        expected = {
            "id", "dimension", "prompt", "selection_mode", "options",
            "default", "answer", "status", "risk",
        }
        if not isinstance(question, Mapping) or set(question) != expected:
            raise ResearchBriefError("invalid research brief question")
        question_id = question.get("id")
        dimension = question.get("dimension")
        if question_id in question_ids or DIMENSION_IDS.get(question_id) != dimension:
            raise ResearchBriefError("question id and dimension must be unique and aligned")
        question_ids.add(str(question_id))
        options = question.get("options")
        if not isinstance(options, list) or not options:
            raise ResearchBriefError(f"{question_id}: options must be non-empty")
        allowed = {
            option.get("value")
            for option in options
            if isinstance(option, Mapping) and set(option) == {"value", "label"}
        }
        if len(allowed) != len(options) or not all(_clean(value) for value in allowed):
            raise ResearchBriefError(f"{question_id}: invalid options")
        for field in ("default", "answer"):
            values = question.get(field)
            if not isinstance(values, list) or any(value not in allowed for value in values):
                raise ResearchBriefError(f"{question_id}: invalid {field}")
        if question.get("selection_mode") == "single" and len(question["default"]) != 1:
            raise ResearchBriefError(f"{question_id}: single-select default must contain one value")
        if question.get("selection_mode") not in {"single", "multiple"}:
            raise ResearchBriefError(f"{question_id}: invalid selection mode")
        if question.get("status") not in {"open", "resolved"}:
            raise ResearchBriefError(f"{question_id}: invalid status")
        risk = question.get("risk")
        if not isinstance(risk, Mapping) or set(risk) != {"code", "message"}:
            raise ResearchBriefError(f"{question_id}: invalid risk")
    if brief["status"] == "draft" and not any(item["status"] == "open" for item in questions):
        raise ResearchBriefError("draft research brief requires an open question")
    if brief["status"] in {"ready", "resolved"} and any(item["status"] == "open" for item in questions):
        raise ResearchBriefError("ready or resolved research brief cannot have open questions")
    if not isinstance(brief.get("assumptions"), list) or not isinstance(brief.get("risks"), list):
        raise ResearchBriefError("research brief assumptions and risks must be arrays")
    validate_pack_identities(brief.get("terminology_packs"))


def revise_research_brief(
    brief: Mapping[str, Any], answers: Mapping[str, Any]
) -> dict[str, Any]:
    validate_research_brief(brief)
    if brief.get("status") not in {"draft", "resolved"}:
        raise ResearchBriefError("only a draft or resolved research brief can be revised")
    if not isinstance(answers, Mapping):
        raise ResearchBriefError("answers must be an object keyed by research brief question id")
    revised = deepcopy(dict(brief))
    by_id = {question["id"]: question for question in revised["questions"]}
    scope_to_brief = {
        SCOPE_ID_BY_DIMENSION[question["dimension"]]: question["id"]
        for question in revised["questions"]
    }
    normalized_answers = {
        scope_to_brief.get(question_id, question_id): value
        for question_id, value in answers.items()
    }
    unknown = sorted(set(normalized_answers) - set(by_id))
    if unknown:
        raise ResearchBriefError("unknown research brief question id(s): " + ", ".join(unknown))
    for question_id, raw_values in normalized_answers.items():
        question = by_id[question_id]
        values = _unique(raw_values)
        allowed = {option["value"] for option in question["options"]}
        invalid = [value for value in values if value not in allowed]
        if not values or invalid:
            raise ResearchBriefError(
                f"invalid answer for {question_id}: "
                + (", ".join(invalid) if invalid else "empty selection")
            )
        if question["selection_mode"] == "single" and len(values) != 1:
            raise ResearchBriefError(f"{question_id} accepts exactly one option")
        dimension = question["dimension"]
        revised["dimensions"][dimension] = values
        revised["dimension_sources"][dimension] = "user-confirmed"
        question["answer"] = values
        question["status"] = "resolved"
    open_questions = [item for item in revised["questions"] if item["status"] == "open"]
    revised["status"] = "draft" if open_questions else "resolved"
    revised["risks"] = [item["risk"] for item in open_questions]
    if not open_questions:
        revised["assumptions"] = [
            item for item in revised["assumptions"]
            if item != "Scientific boundary defaults are provisional until accepted or revised."
        ]
    validate_research_brief(revised)
    return revised


def scope_review_from_brief(brief: Mapping[str, Any]) -> dict[str, Any]:
    validate_research_brief(brief)
    questions = [
        {
            key: deepcopy(question[key])
            for key in (
                "prompt", "selection_mode", "options", "default", "answer", "status"
            )
        }
        | {
            "id": SCOPE_ID_BY_DIMENSION[question["dimension"]],
            "field": _primary_field(question["dimension"]),
        }
        for question in brief["questions"]
    ]
    field_sources = {
        field: _legacy_source(brief["dimension_sources"][dimension])
        for field, dimension in FIELD_DIMENSIONS.items()
    }
    return {
        "state": (
            "needs-review" if any(item["status"] == "open" for item in questions)
            else "resolved" if brief["status"] == "resolved"
            else "ready"
        ),
        "questions": questions,
        "field_sources": field_sources,
        "defaults": {item["id"]: list(item["default"]) for item in questions},
        "risks": deepcopy(brief["risks"]),
    }


def _legacy_source(source: str) -> str:
    return {
        "user-supplied": "user-supplied",
        "question-derived": "user-supplied",
        "proposed-default": "inferred-default",
        "user-confirmed": "user-confirmed",
        "unspecified": "unspecified",
    }[source]


def _primary_field(dimension: str) -> str:
    return {
        "object_system": "system_levels",
        "chemistry_material": "battery_chemistries",
        "operating_condition": "operating_conditions",
        "intervention_mechanism": "interventions",
        "outcome": "outcomes",
        "evidence_requirement": "evidence_types",
        "exclusions": "exclusion_criteria",
    }[dimension]


def protocol_fields_from_brief(
    brief: Mapping[str, Any],
    intake: Mapping[str, Any],
) -> dict[str, list[str]]:
    validate_research_brief(brief)
    fields = {
        field: _unique(intake.get(field))
        for field in FIELD_DIMENSIONS
    }
    material_markers = {
        "electrode or interface", "silicon anode", "electrolyte",
        "solid electrolyte", "solid electrolyte interphase",
    }
    for dimension, values in brief["dimensions"].items():
        if dimension == "chemistry_material":
            if not fields["battery_chemistries"] and not fields["materials"]:
                materials = [value for value in values if value.casefold() in material_markers]
                fields["materials"] = _unique(materials)
                fields["battery_chemistries"] = _unique(
                    value for value in values if value not in materials
                )
        elif dimension == "evidence_requirement":
            if not fields["evidence_types"]:
                fields["evidence_types"] = _unique(values)
            if not fields["study_designs"]:
                designs = []
                if any("experimental" in value.casefold() for value in values):
                    designs.append("experimental research")
                if any(
                    marker in value.casefold()
                    for value in values
                    for marker in ("modeling", "simulation")
                ):
                    designs.append("modeling research")
                fields["study_designs"] = _unique(designs)
        else:
            target = _primary_field(dimension)
            if not fields[target]:
                fields[target] = _unique(values)
    return fields


def _aliases_for_value(
    value: str, concepts: Sequence[Mapping[str, Any]]
) -> list[str]:
    exact = [
        concept
        for concept in concepts
        if any(_clean(alias).casefold() == _clean(value).casefold() for alias in concept["aliases"])
    ]
    if not exact:
        return [value]
    return _unique(alias for concept in exact for alias in concept["aliases"])


def resolve_concept_groups(
    brief: Mapping[str, Any],
    *,
    explicit: Mapping[str, Any] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Resolve brief dimensions into deterministic query-compiler concept groups."""

    validate_research_brief(brief)
    selected_packs = [load_pack(item["pack_id"])[0] for item in brief["terminology_packs"]]
    concepts = _concepts(selected_packs)
    groups = {"required": [], "optional": [], "exclude": []}
    for dimension in (
        "object_system",
        "chemistry_material",
        "operating_condition",
        "intervention_mechanism",
    ):
        values = [
            value for value in brief["dimensions"][dimension]
            if value not in {"condition not restricted"}
        ]
        terms = _unique(
            alias
            for value in values
            for alias in _aliases_for_value(value, concepts)
        )
        if terms:
            groups["required"].append(
                {"name": dimension.replace("_", "-"), "terms": terms}
            )
    priority_terms = _unique(
        alias
        for dimension in ("outcome", "evidence_requirement")
        for value in brief["dimensions"][dimension]
        for alias in _aliases_for_value(value, concepts)
    )
    if priority_terms:
        groups["optional"].append({"name": "scope-priorities", "terms": priority_terms})
    exclusion_terms = _unique(
        alias
        for value in brief["dimensions"]["exclusions"]
        for alias in _aliases_for_value(value, concepts)
    )
    if exclusion_terms:
        groups["exclude"].append({"name": "exclusions", "terms": exclusion_terms})
    if explicit:
        for kind in ("required", "optional", "exclude"):
            entries = explicit.get(kind, []) if isinstance(explicit, Mapping) else []
            if isinstance(entries, list):
                for entry in entries:
                    if isinstance(entry, Mapping) and _clean(entry.get("name")) and _unique(entry.get("terms")):
                        groups[kind].append(
                            {"name": _clean(entry["name"]), "terms": _unique(entry["terms"])}
                        )
    for kind in groups:
        merged: dict[str, list[str]] = {}
        for group in groups[kind]:
            merged.setdefault(group["name"].casefold(), []).extend(group["terms"])
        groups[kind] = [
            {"name": name, "terms": _unique(terms)}
            for name, terms in sorted(merged.items())
        ]
    return groups


def brief_fingerprint(brief: Mapping[str, Any]) -> str:
    validate_research_brief(brief)
    return hashlib.sha256(_canonical_json(brief).encode("utf-8")).hexdigest()


__all__ = [
    "BRIEF_VERSION",
    "DIMENSIONS",
    "PACK_IDS",
    "ResearchBriefError",
    "brief_fingerprint",
    "create_research_brief",
    "load_pack",
    "load_selected_packs",
    "protocol_fields_from_brief",
    "resolve_concept_groups",
    "revise_research_brief",
    "scope_review_from_brief",
    "validate_pack",
    "validate_pack_identities",
    "validate_research_brief",
]
