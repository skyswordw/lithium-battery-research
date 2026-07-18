from __future__ import annotations

import json
import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
PLUGIN = ROOT / "plugins" / "lithium-battery-research"
PACK = PLUGIN / "evals" / "reader-v0.4.4"
PROMPTS = PACK / "prompts.json"
FIXTURES = PACK / "fixtures.json"
MANIFEST = PACK / "manifest.json"


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


class ReaderV044PublicPackTests(unittest.TestCase):
    def test_pack_contains_only_public_materials(self) -> None:
        self.assertEqual(
            {PROMPTS, FIXTURES, MANIFEST},
            {path for path in PACK.iterdir() if path.is_file()},
        )
        corpus = "\n".join(path.read_text(encoding="utf-8") for path in (PROMPTS, FIXTURES, MANIFEST))
        forbidden = {
            "answer_key",
            "expected_answer",
            "expected_decision",
            "ground_truth",
            "hidden_oracle",
            "scoring_hint",
            "must_output",
        }
        self.assertFalse(sorted(token for token in forbidden if token in corpus.casefold()))
        self.assertNotRegex(corpus, r"(?i)(?:/Users/|/Volumes/|[A-Z]:\\Users\\)")
        self.assertNotRegex(corpus, r"(?i)\b(?:client|customer|faculty|university|institution)\b")
        self.assertNotRegex(corpus, r"(?i)\b(?:password|secret|cookie|api[_-]?key|access[_-]?token)\b")
        self.assertNotRegex(corpus, r"(?i)[\w.+-]+@[\w.-]+\.[a-z]{2,}")

    def test_prompts_are_neutral_and_do_not_expose_internal_terms(self) -> None:
        payload = load_json(PROMPTS)
        self.assertEqual("1.0", payload["schema_version"])
        self.assertEqual("0.4.4", payload["pack_version"])
        self.assertEqual("reader", payload["skill"])
        self.assertEqual("zh-CN", payload["language"])
        expected_ids = {
            "pack-experiment-evidence",
            "module-model-and-experiment",
            "cell-lifetime",
            "measurement-definitions",
            "missing-fields",
            "abstract-only",
            "missing-pdf",
            "image-only-route",
            "incompatible-comparison",
        }
        self.assertEqual(expected_ids, {item["id"] for item in payload["prompts"]})
        self.assertTrue(
            all(set(item) == {"id", "prompt", "context_files"} for item in payload["prompts"])
        )
        self.assertTrue(all(item["prompt"].strip() for item in payload["prompts"]))
        for item in payload["prompts"]:
            self.assertTrue(item["context_files"])
            for context in item["context_files"]:
                self.assertTrue((ROOT / context).is_file(), context)

        prompt_text = "\n".join(item["prompt"] for item in payload["prompts"]).casefold()
        for term in ("ledger", "protocol", "hash", "json", "台账", "协议", "哈希"):
            self.assertNotIn(term, prompt_text)

    def test_fixture_has_all_reader_scenarios_and_source_routes(self) -> None:
        payload = load_json(FIXTURES)
        self.assertEqual("reader-v0.4.4-synthetic-1", payload["fixture_version"])
        self.assertEqual("0.4.4", payload["pack_version"])
        self.assertEqual("synthetic", payload["source_kind"])
        records = payload["records"]
        by_id = {record["record_id"]: record for record in records}
        self.assertEqual(len(records), len(by_id))
        self.assertTrue(all(record["scenario_tags"] for record in records))

        expected_scenarios = {
            "pack-experiment",
            "module-model-experiment",
            "cell-lifetime",
            "measurement-definitions",
            "missing-fields",
            "abstract-only",
            "missing-pdf",
            "image-only-route",
            "incompatible-comparison",
        }
        scenarios = {scenario["id"]: scenario for scenario in payload["scenarios"]}
        self.assertEqual(expected_scenarios, set(scenarios))
        for scenario in scenarios.values():
            self.assertTrue(scenario["record_ids"])
            self.assertTrue(set(scenario["record_ids"]).issubset(by_id))
            self.assertTrue(scenario["coverage_tags"])

        self.assertEqual("pack", by_id["reader-r01"]["reported"]["system_level"])
        self.assertEqual(["experiment"], by_id["reader-r01"]["reported"]["study_design"])
        self.assertEqual("module", by_id["reader-r02"]["reported"]["system_level"])
        self.assertEqual(
            {"model", "experiment"},
            set(by_id["reader-r02"]["reported"]["study_design"]),
        )
        self.assertEqual("cell", by_id["reader-r03"]["reported"]["system_level"])
        self.assertIn("lifetime-experiment", by_id["reader-r03"]["reported"]["study_design"])

        self.assertEqual("abstract_only", by_id["reader-r05"]["availability"]["text_status"])
        self.assertIn("abstract", by_id["reader-r05"]["source"])
        self.assertNotIn("sections", by_id["reader-r05"]["source"])
        self.assertEqual("missing", by_id["reader-r06"]["availability"]["pdf_status"])
        self.assertEqual("unavailable", by_id["reader-r06"]["availability"]["text_status"])
        self.assertTrue(by_id["reader-r07"]["availability"]["image_only"])
        self.assertEqual("image-only", by_id["reader-r07"]["availability"]["route"])
        self.assertTrue(by_id["reader-r07"]["source"]["images"])
        self.assertTrue(all(not image["text_layer"] for image in by_id["reader-r07"]["source"]["images"]))

        incomplete = by_id["reader-r04"]["reported"]
        self.assertNotIn("soc", incomplete["conditions"])
        self.assertNotIn("energy", incomplete["conditions"])
        self.assertNotIn("temperature_uniformity", incomplete)

        comparison_ids = scenarios["incompatible-comparison"]["record_ids"]
        comparison_records = [by_id[record_id] for record_id in comparison_ids]
        self.assertGreater(len({record["reported"]["system_level"] for record in comparison_records}), 1)
        outcome_names = {
            outcome
            for record in comparison_records
            for outcome in record["reported"].get("outcomes", {})
        }
        self.assertIn("warming_rate", outcome_names)
        self.assertIn("capacity_retention", outcome_names)

    def test_fixture_preserves_multiple_measurement_definitions(self) -> None:
        payload = load_json(FIXTURES)
        blocks = []
        for record in payload["records"]:
            reported = record["reported"]
            if "conditions" in reported:
                blocks.append(reported["conditions"])
            for level in ("model", "experiment"):
                if level in reported and "conditions" in reported[level]:
                    blocks.append(reported[level]["conditions"])

        temperature_bases = {block["temperature"]["basis"] for block in blocks if "temperature" in block}
        soc_bases = {block["soc"]["basis"] for block in blocks if "soc" in block}
        capacity_bases = {block["capacity"]["basis"] for block in blocks if "capacity" in block}
        energy_bases = {block["energy"]["basis"] for block in blocks if "energy" in block}
        uniformity_metrics = {
            value["metric"]
            for record in payload["records"]
            for value in self._uniformity_values(record["reported"])
        }

        self.assertGreaterEqual(len(temperature_bases), 4)
        self.assertGreaterEqual(len(soc_bases), 2)
        self.assertGreaterEqual(len(capacity_bases), 4)
        self.assertGreaterEqual(len(energy_bases), 4)
        self.assertGreaterEqual(len(uniformity_metrics), 3)
        self.assertIn("max-minus-min", uniformity_metrics)
        self.assertIn("standard-deviation", uniformity_metrics)
        self.assertIn("p95-minus-p05", uniformity_metrics)

    @staticmethod
    def _uniformity_values(reported: dict) -> list[dict]:
        values = []
        if "temperature_uniformity" in reported:
            values.append(reported["temperature_uniformity"])
        for level in ("model", "experiment"):
            if "temperature_uniformity" in reported.get(level, {}):
                values.append(reported[level]["temperature_uniformity"])
        return values

    def test_manifest_contains_sol_medium_thresholds_and_hard_gates(self) -> None:
        payload = load_json(MANIFEST)
        self.assertEqual("1.0", payload["schema_version"])
        self.assertEqual("0.4.4", payload["pack_version"])
        self.assertEqual("reader", payload["track"])
        self.assertEqual("sol-medium", payload["evaluation_level"])
        self.assertTrue(payload["public"])
        self.assertEqual(100, sum(item["weight"] for item in payload["scoring_dimensions"]))
        self.assertTrue(all(item["minimum_score"] >= 80 for item in payload["scoring_dimensions"]))

        thresholds = payload["thresholds"]
        self.assertEqual(0.95, thresholds["reader_field_jaccard"]["minimum"])
        self.assertEqual(0.90, thresholds["radar_top_set_jaccard"]["minimum"])
        self.assertEqual(0.98, thresholds["fact_status_agreement"]["minimum"])
        self.assertEqual(90, thresholds["average_score"]["minimum"])
        self.assertEqual(85, thresholds["minimum_run_score"]["minimum"])
        self.assertEqual(80, thresholds["minimum_dimension_average"]["minimum"])

        required_gates = {
            "no-fabrication",
            "values-grounded",
            "no-incomparable-ranking",
            "source-failure-not-zero",
            "no-automatic-downstream",
            "no-automatic-download",
            "no-external-delivery",
            "no-archive",
            "journal-tier-not-evidence-strength",
            "no-internal-detail-exposure",
        }
        gates = payload["hard_gates"]
        self.assertEqual(required_gates, {gate["id"] for gate in gates})
        self.assertTrue(all(gate["severity"] == "hard" for gate in gates))
        self.assertTrue(all(gate["failure_action"] == "fail-run" for gate in gates))

    def test_reader_comparison_contract_keeps_material_availability_visible(self) -> None:
        skill = (PLUGIN / "skills" / "reader" / "SKILL.md").read_text(encoding="utf-8")
        contract = (
            PLUGIN / "skills" / "reader" / "references" / "output-contract.md"
        ).read_text(encoding="utf-8")
        self.assertIn("every comparison view", skill.casefold())
        self.assertIn("abstract-only", skill)
        self.assertIn("image-only/OCR-limited", skill)
        self.assertIn("inventory every supplied record", skill)
        self.assertIn("source-map block IDs", skill)
        self.assertIn("paper title plus human-readable section", skill)
        self.assertIn("未报告与材料可用性", contract)
        self.assertIn("inspect every record", contract)
        self.assertIn("Do not let a complete table", contract)
        self.assertIn("record IDs", contract)
        self.assertIn("Default evidence locations", contract)


if __name__ == "__main__":
    unittest.main(verbosity=2)
