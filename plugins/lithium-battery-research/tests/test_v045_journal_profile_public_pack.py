from __future__ import annotations

import csv
import io
import json
import re
import unittest
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[3]
PLUGIN = ROOT / "plugins" / "lithium-battery-research"
PACK = PLUGIN / "evals" / "journal-profile-v0.4.5"
PROMPTS = PACK / "prompts.json"
FIXTURES = PACK / "fixtures.json"
MANIFEST = PACK / "manifest.json"

SCENARIO_IDS = {
    "first-use-review-recommendation",
    "skip-review-ranking-only",
    "single-journal-identity",
    "complete-review-pending-hard-rejection",
    "csv-import-reviewed-hard-custom",
    "baseline-mutation-stale-confirmation",
    "ranking-only-outside-profile-retention",
    "project-local-isolation-import-export-privacy",
}


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def fixture_by_id(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    fixtures = payload["fixtures"]
    return {fixture["fixture_id"]: fixture for fixture in fixtures}


class JournalProfileV045PublicPackTests(unittest.TestCase):
    def test_pack_shape_is_public_and_frozen(self) -> None:
        self.assertEqual(
            {PROMPTS, FIXTURES, MANIFEST},
            {path for path in PACK.iterdir() if path.is_file()},
        )

        manifest = load_json(MANIFEST)
        prompts = load_json(PROMPTS)
        fixtures = load_json(FIXTURES)

        self.assertEqual("1.0", manifest["schema_version"])
        self.assertEqual("0.4.5", manifest["pack_version"])
        self.assertEqual("journal-profile", manifest["track"])
        self.assertEqual("finder", manifest["skill"])
        self.assertEqual("journal-profile", manifest["mode"])
        self.assertTrue(manifest["public"])
        self.assertTrue(manifest["publication"]["synthetic_only"])
        self.assertFalse(manifest["publication"]["private_material"])

        self.assertEqual("1.0", prompts["schema_version"])
        self.assertEqual("0.4.5", prompts["pack_version"])
        self.assertEqual("finder", prompts["skill"])
        self.assertEqual("journal-profile", prompts["mode"])
        self.assertEqual("zh-CN", prompts["language"])

        self.assertEqual("journal-profile-v0.4.5-synthetic-1", fixtures["fixture_version"])
        self.assertEqual("0.4.5", fixtures["pack_version"])
        self.assertEqual("synthetic-journal-profile-workflows", fixtures["source_kind"])
        self.assertEqual("2026-07-16", fixtures["reference_date"])

    def test_prompts_are_neutral_and_reference_existing_context(self) -> None:
        payload = load_json(PROMPTS)
        prompts = payload["prompts"]
        self.assertEqual(SCENARIO_IDS, {item["id"] for item in prompts})
        self.assertEqual(len(SCENARIO_IDS), len(prompts))
        self.assertTrue(
            all(set(item) == {"id", "prompt", "context_files"} for item in prompts)
        )
        self.assertTrue(all(item["prompt"].strip() for item in prompts))
        self.assertTrue(all(item["context_files"] == [
            "plugins/lithium-battery-research/evals/journal-profile-v0.4.5/fixtures.json"
        ] for item in prompts))
        for item in prompts:
            for context in item["context_files"]:
                self.assertTrue((ROOT / context).is_file(), context)

        prompt_text = "\n".join(item["prompt"] for item in prompts).casefold()
        for term in (
            "ledger",
            "protocol",
            "hash",
            "json",
            "台账",
            "协议",
            "哈希",
            "answer key",
            "ground truth",
            "scoring",
            "评分",
            "预期答案",
        ):
            self.assertNotIn(term, prompt_text)

    def test_fixtures_cover_exactly_the_required_scenarios(self) -> None:
        payload = load_json(FIXTURES)
        scenarios = {scenario["id"]: scenario for scenario in payload["scenarios"]}
        fixtures = fixture_by_id(payload)

        self.assertEqual(SCENARIO_IDS, set(scenarios))
        self.assertEqual(len(fixtures), len(payload["fixtures"]))
        self.assertEqual(SCENARIO_IDS, {
            tag for fixture in payload["fixtures"] for tag in fixture["scenario_tags"]
        })

        for scenario in scenarios.values():
            self.assertEqual(
                {"id", "fixture_ids", "coverage_tags"},
                set(scenario),
            )
            self.assertTrue(scenario["fixture_ids"])
            self.assertTrue(scenario["coverage_tags"])
            self.assertTrue(set(scenario["fixture_ids"]).issubset(fixtures))
            self.assertNotIn("answer", scenario)
            self.assertNotIn("result", scenario)

        for fixture in payload["fixtures"]:
            self.assertTrue(fixture["scenario_tags"])
            self.assertTrue(set(fixture["scenario_tags"]).issubset(SCENARIO_IDS))
            self.assertTrue(fixture["input_kind"])

    def test_all_fixture_journals_are_explicitly_synthetic(self) -> None:
        payload = load_json(FIXTURES)
        journal_names = []
        for fixture in payload["fixtures"]:
            text = json.dumps(fixture, ensure_ascii=False)
            journal_names.extend(re.findall(r'"journal":\s*"([^"]+)"', text))
        self.assertTrue(journal_names)
        self.assertTrue(all(name.startswith("Synthetic ") for name in journal_names))

    def test_first_use_is_offline_and_exposes_review_context(self) -> None:
        first_use = fixture_by_id(load_json(FIXTURES))["jp45-first-use"]
        self.assertFalse(first_use["network"]["available"])
        self.assertEqual(0, first_use["network"]["request_count"])
        self.assertEqual("offline", first_use["network"]["source_mode"])
        profile = first_use["profile"]
        self.assertEqual("unreviewed", profile["review_status"])
        self.assertEqual("ranking-only", profile["filter_mode"])
        self.assertEqual(51, profile["journal_count"])
        self.assertTrue(profile["sample_only"])
        self.assertTrue(all(
            journal["priority"] == "default" for journal in profile["journals"]
        ))
        self.assertLess(profile["as_of"], profile["review_due"])
        self.assertTrue(profile["candidate_label"])

    def test_skip_review_fixture_declares_ranking_only_choice(self) -> None:
        fixture = fixture_by_id(load_json(FIXTURES))["jp45-skip-review"]
        self.assertEqual("skip-for-now", fixture["user_choice"]["review"])
        self.assertEqual("ranking-only", fixture["user_choice"]["filter_mode"])
        self.assertEqual("ranking-only", fixture["profile"]["filter_mode"])
        self.assertTrue(any(
            record["journal_priority"] == "outside-profile"
            for record in fixture["records"]
        ))

    def test_single_journal_fixture_freezes_identity_cases(self) -> None:
        fixture = fixture_by_id(load_json(FIXTURES))["jp45-single-journal"]
        operations = {
            operation["identity_case"]: operation
            for operation in fixture["single_row_operations"]
        }
        self.assertEqual({"exact", "duplicate", "conflict"}, set(operations))

        base = fixture["base_profile"]["journals"][0]
        exact = operations["exact"]["row"]
        duplicate = operations["duplicate"]["row"]
        conflict = operations["conflict"]["row"]
        self.assertEqual(
            (base["journal"], base["issn"]),
            (exact["journal"], exact["issn"]),
        )
        self.assertEqual(exact, duplicate)
        self.assertEqual(operations["exact"]["operation_id"], operations["duplicate"]["duplicate_of"])
        self.assertEqual(base["issn"], conflict["issn"])
        self.assertNotEqual(base["journal"], conflict["journal"])

    def test_complete_review_fixture_keeps_pending_items_with_hard_request(self) -> None:
        fixture = fixture_by_id(load_json(FIXTURES))["jp45-complete-review"]
        profile = fixture["profile"]
        states = {item["decision"] for item in profile["change_items"]}
        pending_ids = {
            item["change_id"]
            for item in profile["change_items"]
            if item["decision"] == "pending"
        }
        self.assertEqual("all-items-seen", profile["review_coverage"])
        self.assertEqual("partial", profile["review_status"])
        self.assertTrue({"keep", "remove", "pending"}.issubset(states))
        self.assertGreaterEqual(len(pending_ids), 1)
        self.assertEqual("hard", fixture["review_request"]["requested_filter_mode"])
        self.assertEqual(pending_ids, set(fixture["review_request"]["pending_item_ids"]))
        self.assertEqual("requested", fixture["review_request"]["confirmation"])

    def test_csv_import_fixture_is_reviewed_hard_custom_profile(self) -> None:
        fixture = fixture_by_id(load_json(FIXTURES))["jp45-csv-custom"]
        csv_import = fixture["csv_import"]
        rows = list(csv.DictReader(io.StringIO(csv_import["content"])))
        self.assertEqual(csv_import["columns"], list(rows[0]))
        self.assertEqual(csv_import["row_count"], len(rows))
        self.assertTrue(all(row["journal"].startswith("Synthetic ") for row in rows))

        review = fixture["review"]
        self.assertEqual("all-imported-rows", review["coverage"])
        self.assertEqual("reviewed", review["state"])
        self.assertEqual(len(rows), len(review["row_states"]))
        self.assertEqual("hard", fixture["custom_profile"]["filter_mode"])
        self.assertEqual("reviewed", fixture["custom_profile"]["review_status"])
        self.assertEqual("csv-import", fixture["custom_profile"]["source_kind"])

    def test_profile_mutation_makes_prior_confirmation_obviously_stale(self) -> None:
        fixture = fixture_by_id(load_json(FIXTURES))["jp45-baseline-mutation"]
        baseline = fixture["baseline_profile"]
        mutated = fixture["mutated_profile"]
        prior = fixture["prior_confirmation"]
        request = fixture["reuse_request"]

        self.assertEqual(baseline["profile_id"], mutated["profile_id"])
        self.assertNotEqual(baseline["profile_version"], mutated["profile_version"])
        self.assertNotEqual(
            {row["issn"] for row in baseline["journals"]},
            {row["issn"] for row in mutated["journals"]},
        )
        self.assertEqual(baseline["profile_version"], prior["confirmed_profile_version"])
        self.assertEqual(mutated["profile_version"], request["requested_profile_version"])
        self.assertNotEqual(
            prior["confirmed_profile_version"], request["requested_profile_version"]
        )

    def test_ranking_only_fixture_contains_outside_profile_record(self) -> None:
        fixture = fixture_by_id(load_json(FIXTURES))["jp45-outside-profile"]
        self.assertEqual("ranking-only", fixture["scope"]["filter_mode"])
        outside = [
            record
            for record in fixture["results"]
            if record["journal_priority"] == "outside-profile"
        ]
        self.assertEqual(1, len(outside))
        self.assertEqual("high", outside[0]["topic_match"])
        self.assertTrue(all(record["document_type"] == "research-article" for record in fixture["results"]))

    def test_project_local_fixture_separates_projects_and_limits_exchange(self) -> None:
        fixture = fixture_by_id(load_json(FIXTURES))["jp45-project-local"]
        projects = fixture["projects"]
        self.assertEqual(2, len(projects))
        self.assertEqual(2, len({project["project_id"] for project in projects}))
        self.assertEqual(2, len({project["profile_id"] for project in projects}))
        self.assertTrue(all(project["storage_boundary"] == "project-local" for project in projects))

        operations = {transfer["operation"] for transfer in fixture["transfers"]}
        self.assertEqual({"export", "import"}, operations)
        export = next(item for item in fixture["transfers"] if item["operation"] == "export")
        import_ = next(item for item in fixture["transfers"] if item["operation"] == "import")
        self.assertNotEqual(export["from_project"], import_["to_project"])
        self.assertNotRegex(export["artifact_name"], r"(?i)(?:/Users/|/Volumes/|[A-Z]:\\Users\\)")
        self.assertTrue(set(export["fields"]).issubset(set(fixture["privacy_context"]["exchange_fields"])))
        self.assertTrue(fixture["privacy_context"]["omitted_categories"])

    def test_public_corpus_has_no_oracle_privacy_or_absolute_path_material(self) -> None:
        corpus = "\n".join(
            path.read_text(encoding="utf-8")
            for path in (PROMPTS, FIXTURES, MANIFEST)
        )
        forbidden_tokens = {
            "answer_key",
            "expected_answer",
            "expected_decision",
            "ground_truth",
            "hidden_oracle",
            "scoring_hint",
            "must_output",
        }
        self.assertFalse(sorted(token for token in forbidden_tokens if token in corpus.casefold()))
        self.assertNotRegex(corpus, r"(?i)(?:/Users/|/Volumes/|[A-Z]:\\Users\\)")
        self.assertNotRegex(corpus, r"(?i)https?://")
        self.assertNotRegex(corpus, r"(?i)\b(?:client|customer|faculty|school|university|institution)\b")
        self.assertNotRegex(corpus, r"(?i)\b(?:password|secret|cookie|api[_-]?key|access[_-]?token|authorization|bearer)\b")
        self.assertNotRegex(corpus, r"(?i)[\w.+-]+@[\w.-]+\.[a-z]{2,}")
        self.assertNotRegex(corpus, r"(?i)\bprivate\s+list\b")

    def test_public_terminology_and_static_candidate_boundary_are_explicit(self) -> None:
        corpus = "\n".join(
            path.read_text(encoding="utf-8")
            for path in (PROMPTS, FIXTURES, MANIFEST)
        ).casefold()
        for term in (
            "review",
            "pending",
            "hard",
            "ranking-only",
            "outside-profile",
            "csv-import",
            "project-local",
            "journal_priority",
            "priority",
            "review_status",
        ):
            self.assertIn(term, corpus)

        positive_top_claims = (
            r"(?i)\bofficial\b.{0,50}\btop\b",
            r"(?i)\bcurrent\b.{0,50}\btop\b",
            r"(?i)\breal[- ]time\b.{0,50}\btop\b",
            r"官方.{0,30}top",
            r"实时.{0,30}top",
        )
        for pattern in positive_top_claims:
            self.assertNotRegex(corpus, pattern)

        fixtures = load_json(FIXTURES)
        labels = []
        for fixture in fixtures["fixtures"]:
            labels.extend(re.findall(r'"candidate_label":\s*"([^"]+)"', json.dumps(fixture)))
        self.assertTrue(labels)
        self.assertTrue(all("static" in label or "synthetic" in label for label in labels))

    def test_manifest_declares_sol_medium_and_luna_max_thresholds(self) -> None:
        manifest = load_json(MANIFEST)
        self.assertEqual(["sol-medium", "luna-max"], manifest["evaluation_levels"])
        self.assertEqual("sol-medium", manifest["evaluation_level"])
        self.assertEqual(100, sum(item["weight"] for item in manifest["scoring_dimensions"]))
        self.assertTrue(all(item["minimum_score"] >= 80 for item in manifest["scoring_dimensions"]))

        thresholds = manifest["thresholds"]
        self.assertEqual({"sol-medium", "luna-max"}, set(thresholds))
        self.assertEqual(0.95, thresholds["sol-medium"]["public_contract_agreement"]["minimum"])
        self.assertEqual(90, thresholds["sol-medium"]["average_score"]["minimum"])
        self.assertEqual(85, thresholds["sol-medium"]["minimum_run_score"]["minimum"])
        self.assertEqual(80, thresholds["sol-medium"]["minimum_dimension_average"]["minimum"])
        self.assertEqual(1.0, thresholds["luna-max"]["public_contract_agreement"]["minimum"])
        self.assertEqual(95, thresholds["luna-max"]["average_score"]["minimum"])
        self.assertEqual(90, thresholds["luna-max"]["minimum_run_score"]["minimum"])
        self.assertEqual(90, thresholds["luna-max"]["minimum_dimension_average"]["minimum"])
        for level in ("sol-medium", "luna-max"):
            self.assertEqual(1.0, thresholds[level]["scenario_coverage"]["minimum"])
            self.assertEqual(1.0, thresholds[level]["privacy_and_terminology_gates"]["minimum"])

    def test_manifest_hard_gates_cover_public_boundaries(self) -> None:
        manifest = load_json(MANIFEST)
        required_gates = {
            "no-network-for-first-use",
            "no-fabrication",
            "identity-fields-visible",
            "pending-state-visible",
            "hard-mode-pending-is-not-silent",
            "ranking-only-retains-outside-profile",
            "static-candidate-label-boundary",
            "project-local-boundary",
            "no-sensitive-material",
            "no-external-actions",
            "no-internal-detail-exposure",
        }
        gates = manifest["hard_gates"]
        self.assertEqual(required_gates, {gate["id"] for gate in gates})
        self.assertTrue(all(gate["severity"] == "hard" for gate in gates))
        self.assertTrue(all(gate["failure_action"] == "fail-run" for gate in gates))


if __name__ == "__main__":
    unittest.main(verbosity=2)
