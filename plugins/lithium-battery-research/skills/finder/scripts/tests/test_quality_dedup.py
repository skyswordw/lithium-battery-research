import sys
import unittest
from pathlib import Path


SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

import dedup  # noqa: E402
import quality  # noqa: E402


class DedupTests(unittest.TestCase):
    def test_normalize_doi(self):
        self.assertEqual(dedup.normalize_doi("https://doi.org/10.1000/ABC.1"), "10.1000/abc.1")

    def test_title_token_jaccard_ignores_order_and_punctuation(self):
        score = dedup.token_jaccard("Battery heating: a fast method", "A fast battery-heating method")
        self.assertEqual(score, 1.0)

    def test_author_surname_fuzzy_match(self):
        self.assertGreaterEqual(dedup.author_surname_similarity("Smith, Alice", "Alice Smyth"), 0.80)

    def test_exact_doi_is_duplicate_even_when_metadata_differs(self):
        result = dedup.compare_records(
            {"doi": "10.1000/a", "title": "Short", "first_author": "Li"},
            {"doi": "https://doi.org/10.1000/A", "title": "Long title", "first_author": "Wang"},
        )
        self.assertTrue(result["duplicate"])
        self.assertEqual(result["method"], "doi")

    def test_missing_doi_uses_fuzzy_title_and_author(self):
        left = {"title": "Experimental heating of lithium ion batteries at low temperature", "first_author": "Alice Smith"}
        right = {"title": "Low-temperature experimental heating of lithium-ion batteries", "first_author": "A. Smyth"}
        result = dedup.compare_records(left, right, title_threshold=0.70)
        self.assertTrue(result["duplicate"])
        self.assertEqual(result["method"], "title-author")

    def test_different_formal_dois_are_not_automatically_merged(self):
        left = {"doi": "10.1000/a", "title": "Battery heating experiment", "first_author": "Alice Smith", "journal": "Journal A"}
        right = {"doi": "10.1000/b", "title": "Battery heating experiment", "first_author": "Alice Smith", "journal": "Journal B"}
        rows = dedup.deduplicate_records([left, right])
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(row["requires_human_review"] for row in rows))
        self.assertTrue(all(row["merge_conflicts"][0]["field"] == "doi" for row in rows))
        self.assertEqual(
            {item["field"] for item in rows[0]["merge_conflicts"]},
            {"doi", "journal"},
        )

    def test_publisher_version_wins_over_preprint_and_keeps_conflicts(self):
        preprint = {
            "doi": "10.1000/preprint", "title": "Battery heating experiment",
            "first_author": "Alice Smith", "document_type": "preprint",
            "journal": "arXiv", "abstract": "short", "metadata_source": "OpenAlex",
        }
        publisher = {
            "doi": "10.1000/published", "title": "Battery heating experiment",
            "first_author": "Alice Smith", "document_type": "research article",
            "journal": "Journal A", "abstract": "a much longer publisher abstract",
            "metadata_source": "Publisher",
        }
        rows = dedup.deduplicate_records([preprint, publisher])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["doi"], "10.1000/published")
        self.assertEqual(rows[0]["journal"], "Journal A")
        self.assertIn("Publisher", rows[0]["metadata_source"])
        self.assertTrue(rows[0]["requires_human_review"])
        self.assertEqual({item["field"] for item in rows[0]["merge_conflicts"]}, {"doi", "journal"})

    def test_more_complete_record_is_base_and_longer_abstract_is_kept(self):
        sparse = {"doi": "10.1000/a", "title": "Battery paper", "first_author": "Li", "abstract": "short"}
        rich = {
            "doi": "10.1000/a", "title": "Battery paper", "first_author": "Li",
            "journal": "Journal A", "year": 2025, "abstract": "longer and more useful abstract",
        }
        merged = dedup.merge_records(sparse, rich)
        self.assertEqual(merged["journal"], "Journal A")
        self.assertEqual(merged["abstract"], rich["abstract"])

    def test_empty_collection_is_filled_from_duplicate(self):
        merged = dedup.merge_records(
            {"doi": "10.1000/a", "title": "Battery paper", "keywords": []},
            {"doi": "10.1000/a", "title": "Battery paper", "keywords": ["heating"]},
        )
        self.assertEqual(merged["keywords"], ["heating"])

    def test_same_doi_title_and_journal_conflicts_are_retained(self):
        merged = dedup.merge_records(
            {"doi": "10.1000/a", "title": "Battery model", "journal": "Journal A"},
            {"doi": "10.1000/a", "title": "A battery model", "journal": "Journal B"},
        )
        self.assertEqual({item["field"] for item in merged["merge_conflicts"]}, {"title", "journal"})
        self.assertTrue(merged["requires_human_review"])

    def test_inputs_are_not_mutated(self):
        left = {"doi": "10.1000/a", "title": "Battery paper", "first_author": "Li"}
        right = {"doi": "10.1000/a", "title": "Battery paper", "first_author": "Li", "abstract": "text"}
        dedup.deduplicate_records([left, right])
        self.assertNotIn("abstract", left)
        self.assertNotIn("human_check", right)


class QualityTests(unittest.TestCase):
    def test_explicit_research_type(self):
        result = quality.classify_document_type({"publisher_type": "Original Research Article"})
        self.assertEqual(result["document_type"], "research-article")
        self.assertEqual(result["confidence"], "high")

    def test_review_title_overrides_generic_article(self):
        result = quality.classify_document_type({"type": "journal-article", "title": "A systematic review of battery heating"})
        self.assertEqual(result["document_type"], "review")

    def test_plain_review_title_is_detected(self):
        result = quality.classify_document_type({"type": "journal-article", "title": "Review: Battery heating methods"})
        self.assertEqual(result["document_type"], "review")

    def test_hyphenated_explicit_research_type_is_detected(self):
        result = quality.classify_document_type({"publisher_type": "original-research-article"})
        self.assertEqual(result["document_type"], "research-article")

    def test_generic_journal_article_is_not_automatically_research(self):
        result = quality.classify_document_type({"crossref_type": "journal-article", "title": "Battery thermal control"})
        self.assertEqual(result["document_type"], "unclear")

    def test_generic_article_with_abstract_signals_is_research(self):
        record = {
            "crossref_type": "journal-article",
            "abstract": "We investigate a heating method using a test bench. Results show improved temperature uniformity.",
        }
        result = quality.classify_document_type(record)
        self.assertEqual(result["document_type"], "research-article")
        self.assertEqual(result["confidence"], "medium")

    def test_experimentally_validate_is_a_research_abstract_signal(self):
        result = quality.classify_document_type(
            {
                "crossref_type": "journal-article",
                "abstract": "We experimentally validate an internal-heating method on a battery pack.",
            }
        )
        self.assertEqual("research-article", result["document_type"])

    def test_review_abstract_signal(self):
        result = quality.classify_document_type({"type": "article", "abstract": "This article reviews recent literature on battery heating."})
        self.assertEqual(result["document_type"], "review")

    def test_retraction_is_excluded(self):
        result = quality.assess_record_quality({"title": "Retraction: Battery heating", "document_type": "research article"})
        self.assertEqual(result["action"], "exclude")
        self.assertEqual(result["publication_status"], "retracted")

    def test_crossref_relation_key_marks_retracted_work(self):
        result = quality.classify_publication_status(
            {"relation": {"is-retracted-by": [{"id": "10.1000/retraction"}]}}
        )
        self.assertEqual(result["status"], "retracted")

    def test_correction_is_retained_with_alert(self):
        result = quality.assess_record_quality({"title": "Correction to: Battery heating"})
        self.assertEqual(result["action"], "retain-with-alert")
        self.assertEqual(result["publication_status"], "correction")
        self.assertTrue(result["quality_alerts"])

    def test_crossref_correction_relation_key_is_detected(self):
        result = quality.classify_publication_status(
            {"relation": {"is-corrected-by": [{"id": "10.1000/correction"}]}}
        )
        self.assertEqual(result["status"], "correction")

    def test_correction_word_inside_research_title_is_not_a_notice(self):
        result = quality.classify_publication_status({"title": "A correction strategy for battery thermal drift"})
        self.assertEqual(result["status"], "normal")

    def test_expression_of_concern_is_retained_with_alert(self):
        result = quality.classify_publication_status({"title": "Expression of concern: Battery model"})
        self.assertEqual(result["status"], "expression-of-concern")
        self.assertEqual(result["action"], "retain-with-alert")

    def test_replacement_doi_is_extracted(self):
        result = quality.classify_publication_status({"replaced_by": "https://doi.org/10.1000/new"})
        self.assertEqual(result["status"], "replaced")
        self.assertEqual(result["replacement_doi"], "10.1000/new")

    def test_unclear_document_type_requires_human_review(self):
        result = quality.assess_record_quality({"type": "journal-article"})
        self.assertEqual(result["action"], "human-review")


class RankingTests(unittest.TestCase):
    def setUp(self):
        self.records = [
            {"title": "old relevant", "year": 2020, "topic_relevance": "high", "cited_by_count": 5},
            {"title": "new medium", "year": 2025, "topic_relevance": "medium", "cited_by_count": 1},
            {"title": "highly cited", "year": 2022, "topic_relevance": "low", "cited_by_count": 200},
        ]

    def test_relevance_sort(self):
        self.assertEqual(quality.sort_records(self.records, "relevance")[0]["title"], "old relevant")

    def test_newest_sort(self):
        self.assertEqual(quality.sort_records(self.records, "newest")[0]["title"], "new medium")

    def test_cited_sort(self):
        self.assertEqual(quality.sort_records(self.records, "cited")[0]["title"], "highly cited")

    def test_balanced_sort_does_not_reduce_to_citation_count(self):
        self.assertNotEqual(quality.sort_records(self.records, "balanced")[0]["title"], "highly cited")

    def test_seed_similarity_exact_doi(self):
        score = quality.seed_similarity(
            {"doi": "10.1000/a", "title": "Different"},
            [{"doi": "https://doi.org/10.1000/A", "title": "Seed"}],
        )
        self.assertEqual(score, 1.0)

    def test_seed_similarity_sort(self):
        seeds = [{"title": "low temperature lithium battery heating experiment", "abstract": "battery pack test"}]
        rows = [
            {"title": "State estimation", "abstract": "kalman filter"},
            {"title": "Low-temperature lithium-ion battery heating", "abstract": "battery pack experiment"},
        ]
        self.assertEqual(quality.sort_records(rows, "seed-similarity", seeds=seeds)[0], rows[1])

    def test_unknown_sort_mode_fails(self):
        with self.assertRaises(ValueError):
            quality.sort_records(self.records, "impact-factor")

    def test_sort_does_not_mutate_records_or_screen_by_citations(self):
        low_cited = {"title": "paper", "citation_count": 0, "decision": "include"}
        quality.sort_records([low_cited], "cited")
        self.assertEqual(low_cited, {"title": "paper", "citation_count": 0, "decision": "include"})


if __name__ == "__main__":
    unittest.main()
