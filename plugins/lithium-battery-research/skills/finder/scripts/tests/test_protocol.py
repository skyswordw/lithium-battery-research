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

    def test_quick_protocol_is_implicitly_confirmed_and_records_assumptions(self):
        result = protocol.normalize_intake(
            {
                "mode": "quick",
                "research_question": "low-temperature lithium-ion battery heating",
                "assumptions": ["Search both journal tiers"],
                "unresolved_questions": ["Cell or pack level?"],
            }
        )
        self.assertEqual(result["status"], "confirmed")
        self.assertEqual(result["confirmation"]["kind"], "implicit-quick")
        self.assertRegex(result["protocol_id"], r"^sp1-[0-9a-f]{20}$")
        self.assertEqual(result["compiled_queries"], ['"low-temperature lithium-ion battery heating"'])
        self.assertIn("Cell or pack level?", result["unresolved_questions"])
        protocol.assert_runnable(result)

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
        with self.assertRaisesRegex(protocol.ProtocolError, "explicit confirmation"):
            protocol.confirm_protocol(clean, kind="implicit-quick")
        confirmed = protocol.confirm_protocol(clean)
        self.assertEqual(confirmed["status"], "confirmed")
        self.assertEqual(confirmed["confirmation"]["kind"], "explicit")
        protocol.assert_runnable(confirmed)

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
