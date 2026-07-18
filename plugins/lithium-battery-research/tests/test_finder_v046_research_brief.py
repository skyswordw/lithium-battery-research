from __future__ import annotations

from contextlib import contextmanager
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


PLUGIN = Path(__file__).resolve().parents[1]
FINDER_ROOT = PLUGIN / "skills" / "finder"
SCRIPTS = FINDER_ROOT / "scripts"
FINDER = SCRIPTS / "finder.py"
PROTOCOL_SCRIPT = SCRIPTS / "protocol.py"
SHARED = PLUGIN / "shared"
PACKS = SHARED / "terminology-packs"
FIXTURES = PLUGIN / "tests" / "fixtures"

SPEC = importlib.util.spec_from_file_location(
    "finder_protocol_v046", PROTOCOL_SCRIPT
)
protocol = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
sys.modules[SPEC.name] = protocol
SPEC.loader.exec_module(protocol)
brief_engine = protocol.research_brief


def run_cli(
    *arguments: str,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    environment = dict(os.environ)
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    if env:
        environment.update(env)
    return subprocess.run(
        [sys.executable, str(FINDER), *arguments],
        cwd=PLUGIN,
        text=True,
        capture_output=True,
        timeout=45,
        check=False,
        env=environment,
    )


def write_json(path: Path, value: object) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )


def question_ids(document: dict[str, object]) -> set[str]:
    brief = protocol.research_brief_from_protocol(document)
    assert isinstance(brief, dict)
    questions = brief["questions"]
    assert isinstance(questions, list)
    return {str(item["id"]) for item in questions}


def pack_ids(document: dict[str, object]) -> list[str]:
    brief = protocol.research_brief_from_protocol(document)
    assert isinstance(brief, dict)
    packs = brief["terminology_packs"]
    assert isinstance(packs, list)
    return [str(item["pack_id"]) for item in packs]


def walk_keys(value: object) -> set[str]:
    keys: set[str] = set()
    if isinstance(value, dict):
        for key, child in value.items():
            keys.add(str(key))
            keys.update(walk_keys(child))
    elif isinstance(value, list):
        for child in value:
            keys.update(walk_keys(child))
    return keys


@contextmanager
def copied_pack_directory() -> object:
    original = brief_engine.PACK_DIR
    with tempfile.TemporaryDirectory(prefix="finder-v046-packs-") as directory:
        target = Path(directory) / "terminology-packs"
        shutil.copytree(PACKS, target)
        brief_engine.PACK_DIR = target
        try:
            yield target
        finally:
            brief_engine.PACK_DIR = original


class ResearchBriefDomainTests(unittest.TestCase):
    def plan(self, question: str, **extra: object) -> dict[str, object]:
        intake: dict[str, object] = {
            "research_question": question,
            "reference_date": "2026-07-16",
        }
        intake.update(extra)
        return protocol.normalize_intake(intake)

    def test_low_temperature_heating_asks_only_missing_boundary_dimensions(self) -> None:
        document = self.plan(
            "Which low-temperature lithium-ion battery heating methods are effective?"
        )
        self.assertEqual(
            ["battery-core", "thermal-management-heating"],
            pack_ids(document),
        )
        self.assertEqual(
            {
                "object-system",
                "intervention-mechanism",
                "outcome",
                "evidence-requirement",
                "exclusions",
            },
            question_ids(document),
        )
        self.assertNotIn("chemistry-material", question_ids(document))
        self.assertNotIn("operating-condition", question_ids(document))

    def test_materials_interfaces_does_not_reask_supplied_material_or_object(self) -> None:
        document = self.plan(
            "How does the solid electrolyte interphase affect silicon anodes?"
        )
        self.assertEqual(
            ["battery-core", "materials-interfaces"], pack_ids(document)
        )
        self.assertNotIn("chemistry-material", question_ids(document))
        self.assertNotIn("object-system", question_ids(document))
        compiled = " ".join(document["compiled_queries"])
        self.assertIn("silicon anode", compiled)
        self.assertIn("solid electrolyte interphase", compiled)

    def test_soc_soh_target_is_not_reasked_as_an_outcome(self) -> None:
        document = self.plan(
            "Compare SOC and SOH estimation for lithium-ion batteries."
        )
        self.assertEqual(
            ["battery-core", "state-estimation-diagnostics"],
            pack_ids(document),
        )
        self.assertNotIn("outcome", question_ids(document))
        compiled = " ".join(document["compiled_queries"])
        self.assertIn("state of charge", compiled)
        self.assertIn("state of health", compiled)

    def test_thermal_runaway_propagation_selects_only_safety_pack(self) -> None:
        document = self.plan(
            "Thermal runaway propagation in lithium-ion battery modules"
        )
        self.assertEqual(
            ["battery-core", "safety-thermal-runaway"], pack_ids(document)
        )
        self.assertNotIn("object-system", question_ids(document))
        self.assertLessEqual(len(question_ids(document)), 5)
        self.assertNotIn(
            "hydrometallurgy",
            json.dumps(document["concept_groups"], ensure_ascii=False).casefold(),
        )

    def test_chinese_undecided_system_candidates_remain_an_open_question(self) -> None:
        for prompt in (
            "我想研究电池热失控传播，但还没想好做到单体、模组还是电池包",
            "热失控传播的层级尚未确定，可能是单体、模组或电池包",
        ):
            with self.subTest(prompt=prompt):
                document = self.plan(prompt)
                brief = protocol.research_brief_from_protocol(document)
                question = next(
                    item
                    for item in brief["questions"]
                    if item["id"] == "object-system"
                )
                self.assertEqual(
                    "proposed-default",
                    brief["dimension_sources"]["object_system"],
                )
                self.assertTrue(
                    {"battery cell", "battery module", "battery pack"}.issubset(
                        {item["value"] for item in question["options"]}
                    )
                )
                self.assertEqual(
                    {"battery cell", "battery module", "battery pack"},
                    set(question["default"]),
                )

    def test_english_unsure_system_candidates_remain_an_open_question(self) -> None:
        document = self.plan(
            "I am unsure whether thermal runaway propagation should focus on "
            "the cell, module, or pack level."
        )
        brief = protocol.research_brief_from_protocol(document)
        question = next(
            item for item in brief["questions"] if item["id"] == "object-system"
        )
        self.assertTrue(
            {"battery cell", "battery module", "battery pack"}.issubset(
                {item["value"] for item in question["options"]}
            )
        )
        self.assertEqual(
            {"battery cell", "battery module", "battery pack"},
            set(brief["dimensions"]["object_system"]),
        )

    def test_explicit_module_and_pack_scope_is_still_treated_as_selected(self) -> None:
        for prompt in (
            "Study thermal runaway propagation from battery modules to battery packs.",
            "The trigger temperature is not decided; study propagation from "
            "battery modules to battery packs.",
        ):
            with self.subTest(prompt=prompt):
                document = self.plan(prompt)
                brief = protocol.research_brief_from_protocol(document)
                self.assertNotIn("object-system", question_ids(document))
                self.assertEqual(
                    {"battery module", "battery pack"},
                    set(brief["dimensions"]["object_system"]),
                )

    def test_declared_system_question_is_allowed_for_undecided_candidates(self) -> None:
        document = self.plan(
            "我还没决定研究单体、模组还是电池包层级的热失控传播",
            scope_questions=[
                {
                    "dimension": "object_system",
                    "prompt": "热失控传播应聚焦哪个系统层级？",
                    "selection_mode": "multiple",
                    "options": [
                        {"value": "battery cell", "label": "电芯"},
                        {"value": "battery module", "label": "模组"},
                        {"value": "battery pack", "label": "电池包"},
                    ],
                    "default": ["battery cell", "battery module", "battery pack"],
                    "risk": "不同层级的传播边界和证据不能直接合并。",
                }
            ],
        )
        self.assertIn("object-system", question_ids(document))

    def test_aging_outcome_is_preserved_without_reasking_it(self) -> None:
        document = self.plan(
            "Lithium-ion battery aging measured by capacity fade and resistance growth"
        )
        self.assertEqual(["battery-core", "aging-health"], pack_ids(document))
        self.assertNotIn("outcome", question_ids(document))
        compiled = " ".join(document["compiled_queries"])
        self.assertIn("capacity fade", compiled)
        self.assertIn("resistance growth", compiled)

    def test_recycling_and_second_life_selects_end_of_life_pack(self) -> None:
        document = self.plan(
            "Compare lithium-ion battery recycling and second-life pathways."
        )
        self.assertEqual(
            ["battery-core", "recycling-second-life"], pack_ids(document)
        )
        self.assertNotIn("chemistry-material", question_ids(document))
        self.assertLessEqual(len(question_ids(document)), 5)
        groups = json.dumps(document["concept_groups"], ensure_ascii=False)
        self.assertIn("second-life battery", groups)
        self.assertNotIn("thermal runaway", groups)

    def test_fully_specified_prompt_produces_no_questions(self) -> None:
        document = self.plan(
            "Pack-level LFP low-temperature internal heating with experiments.",
            system_levels=["battery pack"],
            battery_chemistries=["lithium iron phosphate battery"],
            operating_conditions=["low temperature"],
            interventions=["internal heating"],
            outcomes=["heating rate"],
            evidence_types=["experimental validation required"],
            study_designs=["experimental research"],
            exclusion_criteria=["Review", "Conference Paper"],
        )
        self.assertEqual(set(), question_ids(document))
        self.assertEqual("ready", document["scope_review"]["state"])
        confirmed = protocol.confirm_protocol(document, choice="resolved")
        protocol.assert_runnable(confirmed)

    def test_fully_specified_natural_language_prompt_is_not_reasked(self) -> None:
        document = self.plan(
            "Find experimental research on pack-level LFP battery AC internal "
            "heating at low temperature, measuring heating rate and energy "
            "consumption, excluding reviews, conference papers, and "
            "simulation-only studies."
        )
        self.assertEqual(set(), question_ids(document))

    def test_router_declared_questions_replace_topic_templates(self) -> None:
        document = self.plan(
            "硅负极 SEI 形成对首次库仑效率有什么影响？",
            dimensions={
                "object_system": ["硅负极"],
                "chemistry_material": ["硅负极", "SEI"],
                "outcome": ["首次库仑效率"],
            },
            scope_questions=[
                {
                    "dimension": "evidence_requirement",
                    "prompt": "是否只纳入带有电化学实验验证的研究？",
                    "selection_mode": "single",
                    "options": [
                        {
                            "value": "experimental validation required",
                            "label": "只纳入有实验验证的研究",
                        },
                        {
                            "value": "experimental validation preferred",
                            "label": "实验优先，同时保留机理建模",
                        },
                    ],
                    "default": ["experimental validation preferred"],
                    "risk": "设为硬性实验门槛可能遗漏有价值的界面机理模型。",
                }
            ],
        )
        brief = protocol.research_brief_from_protocol(document)
        self.assertEqual(
            ["evidence-requirement"],
            [item["id"] for item in brief["questions"]],
        )
        self.assertEqual(
            "是否只纳入带有电化学实验验证的研究？",
            brief["questions"][0]["prompt"],
        )
        self.assertNotIn("operating-condition", question_ids(document))
        self.assertNotIn("exclusions", question_ids(document))

    def test_declared_question_cannot_repeat_supplied_boundary(self) -> None:
        with self.assertRaisesRegex(
            protocol.ProtocolError, "repeats a supplied boundary"
        ):
            self.plan(
                "Pack-level low-temperature battery heating",
                dimensions={"object_system": ["battery pack"]},
                scope_questions=[
                    {
                        "dimension": "object_system",
                        "prompt": "Which system level?",
                        "selection_mode": "single",
                        "options": [{"value": "battery pack", "label": "Pack"}],
                        "default": ["battery pack"],
                        "risk": "The system level changes inclusion.",
                    }
                ],
            )

    def test_chinese_mixed_acronyms_select_state_estimation_pack(self) -> None:
        document = self.plan("比较锂离子电池SOC和SOH联合估计方法。")
        self.assertEqual(
            ["battery-core", "state-estimation-diagnostics"],
            pack_ids(document),
        )
        self.assertNotIn("outcome", question_ids(document))

    def test_model_and_experiment_with_experiment_priority_is_not_hard_required(self) -> None:
        document = self.plan(
            "实验与建模都可以，但优先展示有电池包实验验证的内部加热研究。"
        )
        brief = protocol.research_brief_from_protocol(document)
        self.assertEqual(
            ["experimental validation preferred"],
            brief["dimensions"]["evidence_requirement"],
        )


class TerminologyContractTests(unittest.TestCase):
    def test_material_scope_uses_a_researcher_accurate_heading(self) -> None:
        with tempfile.TemporaryDirectory(prefix="finder-v046-material-plan-") as directory:
            intake = Path(directory) / "intake.json"
            output = Path(directory) / "output"
            write_json(
                intake,
                {
                    "research_question": "硅负极界面膜如何影响首次库仑效率？",
                    "reference_date": "2026-07-16",
                    "dimensions": {
                        "object_system": ["硅负极"],
                        "chemistry_material": ["硅基负极", "界面膜"],
                        "outcome": ["首次库仑效率"],
                    },
                    "scope_questions": [],
                },
            )
            result = run_cli(
                "plan",
                "--intake",
                str(intake),
                "--output-dir",
                str(output),
            )
            self.assertEqual(0, result.returncode, result.stderr)
            visible = (output / "01-search-plan.md").read_text(encoding="utf-8")
            self.assertIn("化学体系与材料：", visible)
            self.assertIn("硅基负极", visible)
            self.assertIn("界面膜", visible)
            self.assertNotIn("电池化学体系：硅基负极", visible)

    def test_packs_are_data_only_and_independently_valid(self) -> None:
        forbidden = {
            "question",
            "questions",
            "prompt",
            "default",
            "defaults",
            "template",
            "template_fields",
            "field",
            "fields",
        }
        for pack_id in brief_engine.PACK_IDS:
            with self.subTest(pack_id=pack_id):
                pack, identity = brief_engine.load_pack(pack_id)
                brief_engine.validate_pack(pack)
                self.assertFalse(forbidden.intersection(walk_keys(pack)))
                self.assertEqual(pack_id, identity["pack_id"])
                self.assertRegex(identity["sha256"], r"^[0-9a-f]{64}$")

    def test_research_brief_contains_no_executable_state(self) -> None:
        document = protocol.normalize_intake(
            {
                "research_question": "low-temperature lithium-ion battery heating",
                "reference_date": "2026-07-16",
            }
        )
        brief = protocol.research_brief_from_protocol(document)
        self.assertIsNotNone(brief)
        brief_engine.validate_research_brief(brief)
        self.assertFalse(
            brief_engine.FORBIDDEN_BRIEF_KEYS.intersection(walk_keys(brief))
        )
        persisted = brief_engine.brief_fingerprint(brief)
        self.assertRegex(persisted, r"^[0-9a-f]{64}$")

    def test_pack_semantic_change_invalidates_confirmation(self) -> None:
        with copied_pack_directory() as copied:
            draft = protocol.normalize_intake(
                {
                    "research_question": "low-temperature lithium-ion battery heating",
                    "reference_date": "2026-07-16",
                }
            )
            confirmed = protocol.confirm_protocol(draft, choice="defaults")
            protocol.assert_runnable(confirmed)

            thermal = copied / "thermal-management-heating.json"
            payload = json.loads(thermal.read_text(encoding="utf-8"))
            payload["concepts"][0]["ambiguity_notes"].append(
                "Semantic change for deterministic invalidation test."
            )
            write_json(thermal, payload)

            issues = protocol.validate_protocol(
                confirmed, require_runnable=True
            )
            self.assertIn(
                "terminology-pack-changed",
                {issue.code for issue in issues},
            )
            with self.assertRaisesRegex(
                protocol.ProtocolError, "terminology pack changed"
            ):
                protocol.assert_runnable(confirmed)


class CompatibilityAndPresentationTests(unittest.TestCase):
    def test_fixed_low_temperature_questions_require_explicit_legacy_mode(self) -> None:
        current = protocol.normalize_intake(
            {"research_question": "low-temperature lithium-ion battery heating"}
        )
        legacy = protocol.normalize_intake(
            {
                "research_question": "low-temperature lithium-ion battery heating",
                "compatibility_mode": "legacy-low-temperature",
            }
        )
        self.assertIsNotNone(protocol.research_brief_from_protocol(current))
        self.assertIsNone(protocol.research_brief_from_protocol(legacy))
        self.assertEqual(
            [
                "system-level",
                "heating-route",
                "exclude-adjacent",
                "priority-outcomes",
                "experimental-evidence",
            ],
            [item["id"] for item in legacy["scope_review"]["questions"]],
        )

    def test_pre_brief_search_protocol_12_can_revise_confirm_save_and_load(self) -> None:
        legacy = protocol.normalize_intake(
            {
                "research_question": "low-temperature lithium-ion battery heating",
                "compatibility_mode": "legacy-low-temperature",
            }
        )
        revised = protocol.revise_protocol(
            legacy,
            {
                "system-level": ["pack"],
                "heating-route": ["internal-heating"],
                "exclude-adjacent": [
                    "material-modification",
                    "insulation-only",
                    "charging-only",
                ],
                "priority-outcomes": ["heating-rate"],
                "experimental-evidence": ["experimental-required"],
            },
        )
        confirmed = protocol.confirm_protocol(revised, choice="resolved")
        protocol.assert_runnable(confirmed)
        with tempfile.TemporaryDirectory(prefix="finder-v046-legacy12-") as directory:
            saved = Path(directory) / "search-protocol.json"
            protocol.save_protocol(saved, confirmed, require_runnable=True)
            self.assertEqual(
                confirmed,
                protocol.load_protocol(saved, require_runnable=True),
            )

    def test_plan_revise_confirm_are_offline_and_hide_internal_state(self) -> None:
        with tempfile.TemporaryDirectory(prefix="finder-v046-offline-") as directory:
            root = Path(directory)
            guard = root / "guard"
            guard.mkdir()
            marker = root / "network-attempted"
            (guard / "sitecustomize.py").write_text(
                """
import os
import pathlib
import socket

def blocked(address, *args, **kwargs):
    pathlib.Path(os.environ["FINDER_NETWORK_MARKER"]).write_text(
        str(address), encoding="utf-8"
    )
    raise RuntimeError("network disabled")

socket.create_connection = blocked
""".strip()
                + "\n",
                encoding="utf-8",
            )
            environment = {
                "FINDER_NETWORK_MARKER": str(marker),
                "PYTHONPATH": os.pathsep.join(
                    item
                    for item in (str(guard), os.environ.get("PYTHONPATH", ""))
                    if item
                ),
            }
            intake = root / "intake.json"
            answers = root / "answers.json"
            output = root / "output"
            write_json(
                intake,
                {
                    "research_question": (
                        "Which low-temperature lithium-ion battery heating methods "
                        "are effective?"
                    ),
                    "reference_date": "2026-07-16",
                },
            )
            planned = run_cli(
                "plan",
                "--intake",
                str(intake),
                "--output-dir",
                str(output),
                env=environment,
            )
            self.assertEqual(0, planned.returncode, planned.stderr)
            document = json.loads(
                (output / "search-protocol.json").read_text(encoding="utf-8")
            )
            write_json(
                answers,
                {
                    "answers": {
                        item["id"]: item["default"]
                        for item in document["scope_review"]["questions"]
                    }
                },
            )
            revised = run_cli(
                "revise",
                "--output-dir",
                str(output),
                "--answers",
                str(answers),
                env=environment,
            )
            self.assertEqual(0, revised.returncode, revised.stderr)
            confirmed = run_cli(
                "confirm",
                "--output-dir",
                str(output),
                "--choice",
                "resolved",
                env=environment,
            )
            self.assertEqual(0, confirmed.returncode, confirmed.stderr)
            self.assertFalse(marker.exists())

            visible = "\n".join(
                [
                    planned.stdout,
                    revised.stdout,
                    confirmed.stdout,
                    (output / "00-intake.md").read_text(encoding="utf-8"),
                    (output / "01-search-plan.md").read_text(encoding="utf-8"),
                ]
            ).casefold()
            for forbidden in (
                "sp1-",
                "sha256",
                "compiled quer",
                "search-protocol",
                "protocol_id",
                "terminology_packs",
                "thermal-management-heating",
                "/private/",
                "\"tier\"",
                "t1",
                "t2",
                "t3",
            ):
                self.assertNotIn(forbidden, visible)

    def test_run_refuses_before_confirmation_without_network(self) -> None:
        with tempfile.TemporaryDirectory(prefix="finder-v046-refuse-") as directory:
            root = Path(directory)
            intake = root / "intake.json"
            output = root / "output"
            write_json(
                intake,
                {
                    "research_question": "SOC estimation for lithium-ion batteries",
                    "reference_date": "2026-07-16",
                },
            )
            self.assertEqual(
                0,
                run_cli(
                    "plan",
                    "--intake",
                    str(intake),
                    "--output-dir",
                    str(output),
                ).returncode,
            )
            rejected = run_cli("run", "--output-dir", str(output))
            self.assertNotEqual(0, rejected.returncode)
            self.assertRegex(
                (rejected.stderr + rejected.stdout).casefold(),
                r"not confirmed|missing-confirmation",
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
