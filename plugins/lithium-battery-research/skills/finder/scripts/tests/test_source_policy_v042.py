from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "source_policy.py"
SPEC = importlib.util.spec_from_file_location("finder_source_policy_v042", SCRIPT)
source_policy = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
sys.modules[SPEC.name] = source_policy
SPEC.loader.exec_module(source_policy)


class SourcePolicyV042Tests(unittest.TestCase):
    def test_bundled_policy_is_valid(self) -> None:
        document = source_policy.load_source_policies()
        self.assertEqual([], source_policy.validate_source_policies(document))
        self.assertEqual(
            ("quick", "enhanced", "systematic"), source_policy.SOURCE_STRATEGIES
        )

    def test_quick_roles_are_explicit_and_not_a_false_dual_database_claim(self) -> None:
        policy = source_policy.resolve_source_policy("quick")
        summary = source_policy.user_facing_summary(policy)
        self.assertEqual(["OpenAlex"], summary["discovery"])
        self.assertEqual(["Crossref"], summary["metadata_verification"])
        self.assertEqual(["Crossref"], summary["fallback_discovery"])
        self.assertEqual(["Semantic Scholar"], summary["not_enabled"])
        self.assertEqual(["Scopus", "WoS"], summary["not_provided"])
        self.assertEqual("快速摸底，不代表系统查全", summary["coverage_claim"])

    def test_crossref_verification_never_counts_as_discovery(self) -> None:
        policy = source_policy.resolve_source_policy("quick")
        verification = next(
            item for item in policy["sources"]
            if item["source"] == "Crossref" and item["role"] == "metadata-verification"
        )
        fallback = next(
            item for item in policy["sources"]
            if item["source"] == "Crossref" and item["role"] == "fallback-discovery"
        )
        self.assertFalse(source_policy.counts_as_discovery_contribution(verification))
        self.assertFalse(source_policy.counts_as_discovery_contribution(fallback))
        activated = source_policy.activate_fallback_discovery(
            policy, failed_discovery_sources=["OpenAlex"]
        )
        active_fallback = next(
            item for item in activated["sources"]
            if item["source"] == "Crossref" and item["role"] == "fallback-discovery"
        )
        self.assertTrue(source_policy.counts_as_discovery_contribution(active_fallback))

    def test_enhanced_semantic_scholar_is_independent_discovery(self) -> None:
        policy = source_policy.resolve_source_policy("enhanced")
        semantic = next(
            item for item in policy["sources"] if item["source"] == "Semantic Scholar"
        )
        self.assertEqual("discovery", semantic["role"])
        self.assertEqual("enabled", semantic["availability_hint"])
        self.assertTrue(source_policy.counts_as_discovery_contribution(semantic))

    def test_systematic_without_imports_has_a_completion_ceiling(self) -> None:
        limited = source_policy.resolve_source_policy("systematic")
        limitations = source_policy.coverage_limitations(limited)
        self.assertEqual("complete-with-limitations", source_policy.completion_ceiling(limited))
        self.assertEqual({"Scopus", "WoS"}, {item["source"] for item in limitations})
        self.assertTrue(all(item["availability"] == "not-provided" for item in limitations))

        supplied = source_policy.resolve_source_policy(
            "systematic", provided_imports=["WoS", "Scopus"]
        )
        self.assertEqual("complete", source_policy.completion_ceiling(supplied))
        self.assertEqual([], source_policy.coverage_limitations(supplied))

    def test_explicit_missing_required_api_is_incomplete_not_zero_results(self) -> None:
        policy = source_policy.resolve_source_policy(
            "enhanced", configured_sources=["OpenAlex", "Crossref"]
        )
        semantic = next(
            item for item in policy["sources"] if item["source"] == "Semantic Scholar"
        )
        self.assertEqual("not-configured", semantic["availability_hint"])
        self.assertNotEqual("zero-results", semantic["availability_hint"])
        self.assertEqual("complete", source_policy.completion_ceiling(policy))

        systematic = source_policy.resolve_source_policy(
            "systematic", configured_sources=["OpenAlex", "Crossref"]
        )
        self.assertEqual("incomplete", source_policy.completion_ceiling(systematic))

    def test_legacy_roles_map_to_protocol_12_roles(self) -> None:
        self.assertEqual("discovery", source_policy.normalize_source_role("primary"))
        self.assertEqual(
            "metadata-verification", source_policy.normalize_source_role("verification")
        )
        self.assertEqual(
            "fallback-discovery", source_policy.normalize_source_role("fallback")
        )
        entries = source_policy.normalize_source_entries(
            [{"source": "OpenAlex", "role": "primary", "required": True}]
        )
        self.assertEqual("discovery", entries[0]["role"])

    def test_resolution_is_deterministic(self) -> None:
        first = source_policy.resolve_source_policy(
            "systematic",
            configured_sources=["Crossref", "Semantic Scholar", "OpenAlex"],
            provided_imports=["Scopus", "WoS"],
            citation_expansion=True,
        )
        second = source_policy.resolve_source_policy(
            "systematic",
            configured_sources=["OpenAlex", "Crossref", "Semantic Scholar"],
            provided_imports=["WoS", "Scopus"],
            citation_expansion=True,
        )
        self.assertEqual(
            json.dumps(first, ensure_ascii=False, sort_keys=True),
            json.dumps(second, ensure_ascii=False, sort_keys=True),
        )


if __name__ == "__main__":
    unittest.main()
