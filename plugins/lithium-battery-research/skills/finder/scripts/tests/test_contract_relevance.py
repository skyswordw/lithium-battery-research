from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest


SCRIPTS = Path(__file__).resolve().parents[1]
PLUGIN = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(SCRIPTS))

import finder_schema  # noqa: E402
import relevance  # noqa: E402


class LedgerContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        schema_path = PLUGIN / "shared" / "paper-ledger.schema.json"
        cls.schema = json.loads(schema_path.read_text(encoding="utf-8"))

    def test_json_schema_and_python_contract_have_identical_order(self) -> None:
        self.assertEqual("2.0", self.schema["properties"]["schema_version"]["const"])
        self.assertEqual(list(finder_schema.LEDGER_FIELDS), self.schema["required"])
        self.assertEqual(list(finder_schema.LEDGER_FIELDS), self.schema["x-csv-field-order"])
        self.assertEqual(
            set(finder_schema.LEDGER_FIELDS), set(self.schema["properties"])
        )
        self.assertFalse(self.schema["additionalProperties"])

    def test_public_enums_are_canonical(self) -> None:
        properties = self.schema["properties"]
        self.assertEqual(
            ["include", "exclude", "human-review"], properties["decision"]["enum"]
        )
        self.assertEqual(
            ["high", "medium", "low", "unclear"],
            properties["topic_relevance"]["enum"],
        )
        self.assertEqual(
            ["title", "abstract", "metadata"],
            properties["evidence_level"]["enum"],
        )

    def test_empty_row_is_complete_and_explicitly_uncertain(self) -> None:
        row = finder_schema.empty_ledger_row(
            record_id="paper-1",
            title="Low-temperature battery heating",
            source="OpenAlex",
            decision_reason="Document type requires confirmation",
        )
        self.assertEqual(set(finder_schema.LEDGER_FIELDS), set(row))
        self.assertEqual("2.0", row["schema_version"])
        self.assertEqual("human-review", row["decision"])
        self.assertEqual("unclear", row["topic_relevance"])
        self.assertEqual("metadata", row["evidence_level"])
        self.assertEqual((), finder_schema.validate_ledger_row(row))

    def test_decision_aliases_are_boundary_only(self) -> None:
        self.assertEqual("include", finder_schema.canonical_decision("included"))
        self.assertEqual("exclude", finder_schema.canonical_decision("excluded"))
        self.assertEqual("human-review", finder_schema.canonical_decision("maybe"))
        with self.assertRaises(ValueError):
            finder_schema.canonical_decision("probably")

        row = finder_schema.empty_ledger_row(
            record_id="paper-1",
            title="Paper",
            source="import",
            decision="included",
        )
        issues = finder_schema.validate_ledger_row(row)
        self.assertIn(("decision", "invalid-enum"), {(i.field, i.code) for i in issues})

    def test_validation_catches_downstream_breaking_values(self) -> None:
        row = finder_schema.empty_ledger_row(
            record_id="paper-2",
            title="Retracted paper",
            source="Crossref",
            decision="include",
            publication_status="retracted",
            topic_relevance="high",
            relevance_score="1.2",
            source_count="0",
            seed_similarity="1.2",
            extra="not public",
        )
        issues = finder_schema.validate_ledger_row(row)
        pairs = {(issue.field, issue.code) for issue in issues}
        self.assertIn(("extra", "extra-field"), pairs)
        self.assertIn(("source_count", "invalid-count"), pairs)
        self.assertIn(("relevance_score", "out-of-range"), pairs)
        self.assertIn(("seed_similarity", "out-of-range"), pairs)
        self.assertIn(("decision", "retracted-not-excluded"), pairs)
        self.assertIn(("topic_relevance", "missing-topic-evidence"), pairs)

    def test_list_serialization_is_stable_and_deduplicated(self) -> None:
        self.assertEqual(
            "Battery; Heating; low temperature",
            finder_schema.join_list(["Heating", "Battery", "heating", "low temperature"]),
        )
        self.assertEqual(
            ("Battery", "Heating", "low temperature"),
            finder_schema.split_list("Heating; Battery; heating; low temperature"),
        )


class RelevanceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.groups = {
            "battery system": ["lithium ion battery", "li ion battery"],
            "cold condition": ["low temperature", "subzero"],
            "heating method": ["internal heating", "preheating", "heating"],
        }

    def test_three_concept_groups_produce_explainable_high_relevance(self) -> None:
        result = relevance.assess_topic_relevance(
            concept_groups=self.groups,
            title="Internal heating of lithium-ion batteries at low temperature",
            abstract=(
                "A preheating experiment evaluates a lithium ion battery under "
                "subzero conditions."
            ),
        )
        self.assertEqual("high", result.topic_relevance)
        self.assertEqual("abstract", result.evidence_level)
        self.assertEqual(
            ("battery system", "cold condition", "heating method"),
            result.matched_topic_groups,
        )
        self.assertIn("low temperature", result.matched_keywords)
        self.assertIn("abstract", result.matched_by_field)
        self.assertGreaterEqual(result.score, result.thresholds.high)
        self.assertTrue(any("matched 3 topic group" in reason for reason in result.reasons))

    def test_exact_natural_language_query_is_medium_from_title(self) -> None:
        result = relevance.assess_topic_relevance(
            query="low-temperature battery heating",
            title="Low temperature battery heating for cold starts",
        )
        self.assertEqual("medium", result.topic_relevance)
        self.assertEqual("title", result.evidence_level)
        self.assertEqual(("query",), result.matched_topic_groups)
        self.assertEqual("0.571429", result.to_ledger_fields()["relevance_score"])

    def test_abstract_is_stronger_evidence_level_than_title(self) -> None:
        result = relevance.assess_topic_relevance(
            concept_groups={"heating": ["preheating"]},
            title="Battery preheating study",
            abstract="Experiments quantify preheating time and energy use.",
        )
        self.assertEqual("abstract", result.evidence_level)
        self.assertEqual(("preheating",), result.matched_by_field["title"])
        self.assertEqual(("preheating",), result.matched_by_field["abstract"])

    def test_topical_metadata_can_match_but_is_capped_below_high(self) -> None:
        result = relevance.assess_topic_relevance(
            concept_groups=self.groups,
            author_keywords="heating; low temperature; lithium ion battery",
        )
        self.assertEqual("medium", result.topic_relevance)
        self.assertEqual("metadata", result.evidence_level)
        self.assertGreaterEqual(result.score, result.thresholds.high)
        self.assertEqual(1.0, result.normalized_score)

    def test_journal_year_and_ranking_metadata_are_not_topical_evidence(self) -> None:
        record = {
            "journal": "Journal of Battery Research",
            "year": "2025",
            "journal_tier": "strict",
            "cas_zone_candidate": "2025-cas-major-zone-1-candidate",
            "citation_count": "500",
        }
        result = relevance.assess_record(
            record,
            query="low temperature lithium ion battery heating",
            concept_groups=self.groups,
        )
        self.assertEqual("unclear", result.topic_relevance)
        self.assertEqual("metadata", result.evidence_level)
        self.assertEqual(0.0, result.score)
        self.assertEqual((), result.matched_keywords)

    def test_unmatched_title_and_abstract_are_low_not_fabricated(self) -> None:
        result = relevance.assess_topic_relevance(
            concept_groups=self.groups,
            title="Silicon anode binder design",
            abstract="Mechanical adhesion is characterized after cycling.",
        )
        self.assertEqual("low", result.topic_relevance)
        self.assertEqual("metadata", result.evidence_level)
        self.assertEqual(0.0, result.score)
        self.assertIn("no query or concept-group terms matched", result.reasons[0])

    def test_missing_criteria_are_unclear_even_with_rich_text(self) -> None:
        result = relevance.assess_topic_relevance(
            title="Low-temperature lithium-ion battery heating",
            abstract="The paper reports a cold-start heating experiment.",
        )
        self.assertEqual("unclear", result.topic_relevance)
        self.assertEqual(0.0, result.score)
        self.assertIn("no query or concept groups", result.reasons[0])

    def test_matching_is_case_punctuation_and_substring_safe(self) -> None:
        positive = relevance.assess_topic_relevance(
            concept_groups={"cell": ["li-ion"]},
            title="LI ION cell heating",
        )
        false_positive = relevance.assess_topic_relevance(
            concept_groups={"ion": ["ion"]},
            title="Condition monitoring for batteries",
        )
        self.assertEqual(("li ion",), positive.matched_keywords)
        self.assertEqual((), false_positive.matched_keywords)

    def test_repeated_terms_do_not_inflate_score_and_output_is_deterministic(self) -> None:
        first = relevance.assess_topic_relevance(
            concept_groups={"heat": ["heating", "heating", "preheating"]},
            title="Heating heating heating of a cell",
        )
        second = relevance.assess_topic_relevance(
            concept_groups={"heat": ["preheating", "heating"]},
            title="Heating heating heating of a cell",
        )
        self.assertEqual(first.score, second.score)
        self.assertEqual(first.as_dict(), second.as_dict())

    def test_custom_thresholds_are_validated_and_exposed(self) -> None:
        thresholds = relevance.RelevanceThresholds(high=10, medium=5, low=0.5)
        result = relevance.assess_topic_relevance(
            concept_groups={"heat": ["heating"]},
            title="Battery heating",
            thresholds=thresholds,
        )
        self.assertEqual("low", result.topic_relevance)
        self.assertEqual(10, result.as_dict()["thresholds"]["high"])
        with self.assertRaises(ValueError):
            relevance.RelevanceThresholds(high=4, medium=4, low=1)
        with self.assertRaises(ValueError):
            relevance.RelevanceThresholds(title_weight=-1)


if __name__ == "__main__":
    unittest.main()
