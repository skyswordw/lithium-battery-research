from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "protocol.py"
SCHEMA = Path(__file__).resolve().parents[4] / "shared" / "search-protocol.schema.json"
SPEC = importlib.util.spec_from_file_location("finder_protocol", SCRIPT)
protocol = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
sys.modules[SPEC.name] = protocol
SPEC.loader.exec_module(protocol)


def systematic_intake(**overrides):
    intake = {
        "mode": "systematic",
        "workflow": "systematic-search",
        "research_question": "Which heating methods improve low-temperature lithium-ion battery operation?",
        "battery_chemistries": ["lithium-ion"],
        "system_levels": ["cell", "pack"],
        "operating_conditions": ["low temperature"],
        "interventions": ["internal heating", "external heating"],
        "outcomes": ["heating rate", "energy consumption"],
        "evidence_types": ["metadata", "experiment"],
        "study_designs": ["experimental research"],
        "inclusion_criteria": ["Research Article"],
        "exclusion_criteria": ["Review"],
        "year_range": {"from": 2021, "to": 2026},
        "concept_groups": {
            "required": [
                {"name": "battery", "terms": ["lithium-ion battery", "Li-ion battery"]},
                {"name": "condition", "terms": ["low temperature", "cold start"]},
            ],
            "optional": [
                {"name": "heating", "terms": ["preheating", "battery heating"]},
            ],
            "exclude": [
                {"name": "review", "terms": ["review", "perspective"]},
            ],
        },
        "source_roles": [
            {"source": "Crossref", "tier": "T1", "role": "verification", "required": True},
            {"source": "OpenAlex", "tier": "T1", "role": "primary", "required": True},
        ],
        "seed_papers": [{"doi": "https://doi.org/10.1000/EXAMPLE"}],
        "ranking": "composite",
        "unresolved_questions": [],
    }
    intake.update(overrides)
    return intake


class ProtocolTests(unittest.TestCase):
    def test_query_compiler_has_fixed_boolean_semantics(self):
        groups = systematic_intake()["concept_groups"]
        queries = protocol.compile_queries(groups)
        self.assertEqual(
            queries,
            [
                '("Li-ion battery" OR "lithium-ion battery") AND ("cold start" OR "low temperature")',
                '("Li-ion battery" OR "lithium-ion battery") AND ("cold start" OR "low temperature") AND ("battery heating" OR "preheating")',
            ],
        )
        self.assertNotIn("review", " ".join(queries).casefold())

    def test_quick_protocol_stays_draft_until_defaults_are_accepted(self):
        result = protocol.normalize_intake(
            {
                "mode": "quick",
                "research_question": "low-temperature lithium-ion battery heating",
                "assumptions": ["Search both journal tiers"],
                "unresolved_questions": ["Cell or pack level?"],
            }
        )
        self.assertEqual(result["status"], "draft")
        self.assertIsNone(result["confirmation"])
        self.assertRegex(result["protocol_id"], r"^sp1-[0-9a-f]{20}$")
        self.assertEqual(2, len(result["compiled_queries"]))
        self.assertIn("low temperature", " ".join(result["compiled_queries"]))
        self.assertIn("Cell or pack level?", result["unresolved_questions"])
        with self.assertRaisesRegex(protocol.ProtocolError, "not confirmed"):
            protocol.assert_runnable(result)
        confirmed = protocol.confirm_protocol(result, choice="defaults")
        self.assertEqual(result["protocol_id"], confirmed["protocol_id"])
        self.assertEqual(confirmed["confirmation"]["choice"], "defaults")
        self.assertEqual(confirmed["execution_plan"]["authorized_stages"], ["finder"])
        protocol.assert_runnable(confirmed)

    def test_equivalent_intake_has_stable_identity_and_queries(self):
        first = protocol.normalize_intake(systematic_intake())
        reordered = systematic_intake(
            battery_chemistries=["lithium-ion", "lithium-ion"],
            system_levels=["pack", "cell"],
            source_roles=list(reversed(systematic_intake()["source_roles"])),
        )
        reordered["concept_groups"] = {
            key: list(reversed(value))
            for key, value in systematic_intake()["concept_groups"].items()
        }
        second = protocol.normalize_intake(reordered)
        self.assertEqual(first["protocol_id"], second["protocol_id"])
        self.assertEqual(first["compiled_queries"], second["compiled_queries"])
        self.assertEqual(protocol.canonical_protocol_hash(first), protocol.canonical_protocol_hash(second))

    def test_systematic_requires_explicit_confirmation_and_no_open_questions(self):
        draft = protocol.normalize_intake(
            systematic_intake(unresolved_questions=["Include module-level studies?"])
        )
        self.assertEqual(draft["status"], "draft")
        with self.assertRaisesRegex(protocol.ProtocolError, "unresolved questions"):
            protocol.confirm_protocol(draft)
        with self.assertRaisesRegex(protocol.ProtocolError, "not confirmed"):
            protocol.assert_runnable(draft)

        clean = protocol.normalize_intake(systematic_intake())
        with self.assertRaisesRegex(protocol.ProtocolError, "kind must be one of"):
            protocol.confirm_protocol(clean, kind="implicit-quick")
        confirmed = protocol.confirm_protocol(clean, choice="resolved")
        self.assertEqual(confirmed["status"], "confirmed")
        self.assertEqual(confirmed["confirmation"]["kind"], "explicit")
        protocol.assert_runnable(confirmed)

    def test_vague_low_temperature_heating_generates_five_questions_and_dates(self):
        result = protocol.normalize_intake(
            {
                "research_question": "我想了解近五年低温环境下锂离子电池加热技术的研究进展。",
                "reference_date": "2026-07-14",
            }
        )
        self.assertEqual("1.2", result["protocol_version"])
        self.assertEqual("draft", result["status"])
        self.assertEqual("needs-review", result["scope_review"]["state"])
        self.assertEqual(5, len(result["scope_review"]["questions"]))
        self.assertEqual({"from": 2022, "to": 2026}, result["year_range"])
        self.assertEqual("2022-01-01", result["date_range"]["from"])
        self.assertEqual("2026-12-31", result["date_range"]["to"])
        self.assertIn("2026-07-14", result["date_range"]["interpretation"])
        self.assertEqual(100, result["execution_plan"]["record_limit"])
        self.assertEqual("long", result["execution_plan"]["duration_class"])
        self.assertGreater(result["execution_plan"]["request_limit"], 30)
        self.assertEqual([], result["execution_plan"]["authorized_stages"])

    def test_precise_low_temperature_scope_does_not_pad_questions(self):
        result = protocol.normalize_intake(
            systematic_intake(
                system_levels=["pack"],
                interventions=["internal heating"],
                exclusion_criteria=["material-only studies"],
                outcomes=["heating rate"],
                evidence_types=["experimental validation"],
            )
        )
        self.assertEqual([], result["scope_review"]["questions"])
        self.assertEqual("ready", result["scope_review"]["state"])

    def test_revise_changes_scope_query_and_allows_resolved_confirmation(self):
        draft = protocol.normalize_intake(
            {
                "research_question": "我想了解近五年低温环境下锂离子电池加热技术的研究进展。",
                "reference_date": "2026-07-14",
            }
        )
        revised = protocol.revise_protocol(
            draft,
            {
                "object-system": ["battery pack"],
                "intervention-mechanism": ["internal heating"],
                "outcome": ["heating rate", "energy consumption"],
                "evidence-requirement": ["experimental validation required"],
                "exclusions": ["Review", "Perspective", "Conference Paper", "simulation only"],
            },
        )
        self.assertNotEqual(draft["protocol_id"], revised["protocol_id"])
        self.assertNotEqual(draft["compiled_queries"], revised["compiled_queries"])
        self.assertEqual("resolved", revised["scope_review"]["state"])
        self.assertNotIn("provisional", " ".join(revised["assumptions"]).casefold())
        confirmed = protocol.confirm_protocol(revised, choice="resolved")
        self.assertEqual(revised["protocol_id"], confirmed["protocol_id"])
        protocol.assert_runnable(confirmed)

    def test_revise_rejects_undeclared_question_and_option(self):
        draft = protocol.normalize_intake(
            {"research_question": "low-temperature lithium-ion battery heating"}
        )
        with self.assertRaisesRegex(protocol.ProtocolError, "unknown research brief question"):
            protocol.revise_protocol(draft, {"made-up": ["pack"]})
        with self.assertRaisesRegex(protocol.ProtocolError, "invalid answer"):
            protocol.revise_protocol(draft, {"object-system": ["vehicle"]})

    def test_structured_scope_answers_enter_queries_and_topic_groups(self):
        draft = protocol.normalize_intake(
            {"research_question": "我的博士研究想做锂离子电池方向，请帮我找研究论文。"}
        )
        brief = protocol.research_brief_from_protocol(draft)
        self.assertIsNotNone(brief)
        self.assertEqual(
            {
                "object-system",
                "intervention-mechanism",
                "outcome",
                "evidence-requirement",
                "exclusions",
            },
            {item["id"] for item in brief["questions"]},
        )
        revised = protocol.revise_protocol(
            draft,
            {
                "object-system": ["battery pack"],
                "intervention-mechanism": ["thermal management", "battery state estimation"],
                "outcome": ["performance", "lifetime"],
                "evidence-requirement": ["experimental validation preferred"],
                "exclusions": ["Review", "Perspective", "Conference Paper"],
            },
        )
        groups = {
            group["name"]: group["terms"]
            for kind in ("required", "optional")
            for group in revised["concept_groups"][kind]
        }
        self.assertIn("lithium-ion battery", groups["chemistry-material"])
        self.assertIn("battery pack", groups["object-system"])
        self.assertIn("thermal management", groups["intervention-mechanism"])
        self.assertIn("battery state estimation", groups["intervention-mechanism"])
        self.assertIn("performance", groups["scope-priorities"])
        compiled = " ".join(revised["compiled_queries"])
        self.assertIn('"lithium-ion battery"', compiled)
        self.assertIn('"thermal management"', compiled)
        self.assertNotEqual(draft["compiled_queries"], revised["compiled_queries"])
        self.assertLessEqual(len(revised["compiled_queries"]), 2)

    def test_mode_and_source_strategy_compatibility_matrix(self):
        valid = (
            ("quick", "quick"),
            ("quick", "enhanced"),
            ("systematic", "systematic"),
        )
        for mode, strategy in valid:
            with self.subTest(mode=mode, strategy=strategy, valid=True):
                intake = systematic_intake(
                    mode=mode,
                    workflow=("quick-search" if mode == "quick" else "systematic-search"),
                    source_strategy=strategy,
                )
                result = protocol.normalize_intake(intake)
                self.assertEqual(strategy, result["source_strategy"])

        invalid = (
            ("quick", "systematic"),
            ("systematic", "quick"),
            ("systematic", "enhanced"),
        )
        for mode, strategy in invalid:
            with self.subTest(mode=mode, strategy=strategy, valid=False):
                intake = systematic_intake(
                    mode=mode,
                    workflow=("quick-search" if mode == "quick" else "systematic-search"),
                    source_strategy=strategy,
                )
                with self.assertRaisesRegex(protocol.ProtocolError, "source strategy"):
                    protocol.normalize_intake(intake)

        mutated = protocol.normalize_intake(
            systematic_intake(mode="quick", workflow="quick-search", source_strategy="enhanced")
        )
        mutated["source_strategy"] = "systematic"
        self.assertIn(
            "mode-strategy-mismatch",
            {issue.code for issue in protocol.validate_protocol(mutated)},
        )

    def test_search_protocol_10_remains_loadable_and_confirmable(self):
        current = protocol.normalize_intake(systematic_intake())
        legacy = {
            key: value for key, value in current.items()
            if key not in {"date_range", "scope_review", "requested_downstream_stages", "execution_plan"}
        }
        legacy["protocol_version"] = "1.0"
        legacy["journal_pool_mode"] = "strict-and-supplement"
        legacy["protocol_id"] = protocol.protocol_id_for(legacy)
        self.assertFalse(protocol.validate_protocol(legacy))
        confirmed = protocol.confirm_protocol(legacy, kind="explicit")
        protocol.assert_runnable(confirmed)

    def test_search_protocol_11_remains_confirmable_and_reloadable(self):
        current = protocol.normalize_intake(systematic_intake())
        legacy = {
            key: value
            for key, value in current.items()
            if key not in {
                "research_purpose",
                "journal_scope",
                "source_strategy",
                "coverage_claim",
            }
        }
        legacy["protocol_version"] = "1.1"
        legacy["journal_pool_mode"] = "strict-and-supplement"
        legacy["source_roles"] = [
            {"source": "OpenAlex", "tier": "T1", "role": "primary", "required": True},
            {"source": "Crossref", "tier": "T1", "role": "verification", "required": True},
        ]
        legacy["execution_plan"] = {
            "query_count": 2,
            "page_count": 10,
            "request_limit": 1020,
            "record_limit": 500,
            "duration_class": "long",
            "requested_stages": ["finder"],
            "authorized_stages": [],
        }
        self.assertEqual(1020, legacy["execution_plan"]["request_limit"])
        legacy["protocol_id"] = protocol.protocol_id_for(legacy)
        self.assertFalse(protocol.validate_protocol(legacy))
        confirmed = protocol.confirm_protocol(legacy, choice="resolved")
        protocol.assert_runnable(confirmed)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "search-protocol.json"
            protocol.save_protocol(path, confirmed, require_runnable=True)
            self.assertEqual(confirmed, protocol.load_protocol(path, require_runnable=True))

    def test_boundary_mutation_invalidates_identity_and_confirmation(self):
        confirmed = protocol.confirm_protocol(protocol.normalize_intake(systematic_intake()))
        confirmed["year_range"]["from"] = 2020
        issues = protocol.validate_protocol(confirmed, require_runnable=True)
        self.assertIn("identity-mismatch", {issue.code for issue in issues})
        self.assertIn("confirmation-mismatch", {issue.code for issue in issues})
        with self.assertRaises(protocol.ProtocolError):
            protocol.assert_runnable(confirmed)

    def test_model_supplied_query_and_identity_are_ignored(self):
        intake = systematic_intake(
            compiled_queries=["untrusted query"],
            protocol_id="sp1-00000000000000000000",
            status="confirmed",
            confirmation={"kind": "explicit", "protocol_hash": "0" * 64},
        )
        result = protocol.normalize_intake(intake)
        self.assertNotIn("untrusted query", result["compiled_queries"])
        self.assertEqual(result["status"], "draft")
        self.assertIsNone(result["confirmation"])
        self.assertNotEqual(result["protocol_id"], intake["protocol_id"])

    def test_input_and_policy_file_hashes_affect_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bibliography = root / "papers.ris"
            policy = root / "journal.csv"
            bibliography.write_text("TY  - JOUR\nER  -\n", encoding="utf-8")
            policy.write_text("journal\nExample\n", encoding="utf-8")
            intake = {
                "mode": "import",
                "workflow": "import-and-screen",
                "research_question": "",
                "input_files": ["papers.ris"],
                "journal_profile": "journal.csv",
            }
            first = protocol.normalize_intake(intake, base_dir=root)
            self.assertEqual(Path(first["input_files"][0]["path"]), bibliography.resolve())
            self.assertEqual(first["input_files"][0]["size_bytes"], bibliography.stat().st_size)
            self.assertEqual(len(first["input_files"][0]["sha256"]), 64)
            self.assertEqual(len(first["policy_versions"]["journal_pool_sha256"]), 64)

            other_directory = root / "unrelated-output"
            other_directory.mkdir()
            previous_cwd = Path.cwd()
            try:
                os.chdir(other_directory)
                self.assertEqual(protocol.resolve_input_files(first), (bibliography.resolve(),))
            finally:
                os.chdir(previous_cwd)

            policy.write_text("journal\nChanged\n", encoding="utf-8")
            second = protocol.normalize_intake(intake, base_dir=root)
            self.assertNotEqual(first["protocol_id"], second["protocol_id"])

            bibliography.write_text("TY  - JOUR\nTI  - Changed\nER  -\n", encoding="utf-8")
            with self.assertRaisesRegex(protocol.ProtocolError, "changed after planning"):
                protocol.resolve_input_files(first)

    def test_save_and_load_are_validated_and_deterministic(self):
        confirmed = protocol.confirm_protocol(protocol.normalize_intake(systematic_intake()))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "search-protocol.json"
            protocol.save_protocol(path, confirmed, require_runnable=True)
            first_bytes = path.read_bytes()
            loaded = protocol.load_protocol(path, require_runnable=True)
            protocol.save_protocol(path, loaded, require_runnable=True)
            self.assertEqual(first_bytes, path.read_bytes())
            self.assertEqual(confirmed, loaded)

    def test_schema_declares_same_required_protocol_fields(self):
        schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
        normalized = protocol.normalize_intake(systematic_intake())
        self.assertEqual(set(schema["required"]), set(normalized))
        self.assertFalse(schema["additionalProperties"])


if __name__ == "__main__":
    unittest.main()
