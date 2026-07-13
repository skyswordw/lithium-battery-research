from __future__ import annotations

import json
import tempfile
import unittest
import urllib.parse
from pathlib import Path


SCRIPTS = Path(__file__).resolve().parents[1]
import sys

if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import citation_expansion as citations  # noqa: E402
from source_runtime import CheckpointStore  # noqa: E402


def response(payload, status=200):
    return status, {"Content-Type": "application/json"}, json.dumps(payload).encode("utf-8")


class RoutingHttp:
    def __init__(self, routes):
        self.routes = list(routes)
        self.calls = []

    def __call__(self, url, headers):
        self.calls.append((url, dict(headers)))
        for marker, result in self.routes:
            if marker in urllib.parse.unquote(url):
                if isinstance(result, BaseException):
                    raise result
                return response(result)
        raise AssertionError(f"unexpected URL: {url}")


def work(identifier, *, doi="", title="", references=None):
    return {
        "id": f"https://openalex.org/{identifier}",
        "doi": f"https://doi.org/{doi}" if doi else None,
        "title": title or identifier,
        "publication_date": "2025-01-02",
        "type": "article",
        "authorships": [{"author": {"display_name": "A. Researcher"}}],
        "primary_location": {
            "source": {"display_name": "Journal of Energy Storage", "issn": ["2352-152X"]}
        },
        "cited_by_count": 7,
        "referenced_works": [f"https://openalex.org/{item}" for item in (references or [])],
    }


class QueryConstructionTests(unittest.TestCase):
    def test_doi_and_openalex_seed_urls_are_canonical(self):
        doi_url = citations.build_seed_metadata_url("https://doi.org/10.1000/ABC.1")
        openalex_url = citations.build_seed_metadata_url("https://openalex.org/w123")

        self.assertIn("filter=doi%3A10.1000%2Fabc.1", doi_url)
        self.assertTrue(openalex_url.startswith("https://api.openalex.org/works/W123?"))

    def test_cited_by_and_reference_urls_request_metadata_only(self):
        cited_url = citations.build_cited_by_url("W123", cursor="next", per_page=50)
        reference_url = citations.build_references_url(["W3", "W2", "W3"])

        self.assertIn("filter=cites%3AW123", cited_url)
        self.assertIn("cursor=next", cited_url)
        self.assertIn("filter=openalex_id%3AW2%7CW3", reference_url)
        self.assertNotIn("pdf", urllib.parse.unquote(cited_url).casefold())
        self.assertNotIn("pdf", urllib.parse.unquote(reference_url).casefold())

    def test_invalid_seed_is_rejected_before_network_access(self):
        with self.assertRaises(ValueError):
            citations.build_seed_metadata_url("not a scholarly identifier")


class ExpansionTests(unittest.TestCase):
    def test_expands_references_and_cited_by_and_counts_only_unique_new_records(self):
        seed = work("W1", doi="10.1000/seed", references=["W2", "W3"])
        reference_payload = {"results": [
            work("W2", doi="10.1000/two", title="Reference two"),
            work("W3", doi="10.1000/three", title="Reference three"),
        ], "meta": {"next_cursor": None}}
        cited_payload = {"results": [
            work("W3", doi="10.1000/three", title="Reference three"),
            work("W4", doi="10.1000/four", title="Citing four"),
        ], "meta": {"next_cursor": None}}
        http = RoutingHttp([
            ("filter=doi:10.1000/seed", {"results": [seed]}),
            ("filter=openalex_id:W2|W3", reference_payload),
            ("filter=cites:W1", cited_payload),
        ])

        result = citations.expand_citations(
            ["10.1000/seed"], http_get=http, rounds=1, per_page=100, max_pages=1
        )

        self.assertEqual([row["openalex_id"] for row in result["candidates"]], ["W2", "W3", "W4"])
        self.assertEqual(result["rounds"][0]["hits"], 4)
        self.assertEqual(result["rounds"][0]["unique_additions"], 3)
        self.assertEqual(result["rounds"][0]["duplicate_hits"], 1)
        relation = next(row for row in result["candidates"] if row["openalex_id"] == "W3")
        self.assertEqual(relation["discovery_relations"], ["cited-by", "reference"])
        self.assertEqual(result["failures"], [])
        self.assertNotIn("pdf_url", result["candidates"][0])

    def test_existing_records_and_seed_are_not_new_additions(self):
        http = RoutingHttp([
            ("/works/W1?", work("W1", references=["W2"])),
            ("filter=openalex_id:W2", {"results": [work("W2", doi="10.1000/two")]}),
            ("filter=cites:W1", {"results": [work("W9", doi="10.1000/existing")], "meta": {}}),
        ])

        result = citations.expand_citations(
            ["W1"],
            http_get=http,
            known_records=[{"doi": "10.1000/existing"}],
            rounds=1,
        )

        self.assertEqual([row["openalex_id"] for row in result["candidates"]], ["W2"])
        self.assertEqual(result["rounds"][0]["unique_additions"], 1)
        self.assertEqual(result["rounds"][0]["known_hits"], 1)

    def test_one_direction_failure_preserves_other_candidates(self):
        seed = work("W1", references=["W2"])
        http = RoutingHttp([
            ("/works/W1?", seed),
            ("filter=openalex_id:W2", {"results": [work("W2")]}),
            ("filter=cites:W1", RuntimeError("temporary source failure")),
        ])

        result = citations.expand_citations(["W1"], http_get=http, rounds=1)

        self.assertEqual([row["openalex_id"] for row in result["candidates"]], ["W2"])
        self.assertEqual(len(result["failures"]), 1)
        self.assertEqual(result["failures"][0]["operation"], "cited-by")
        self.assertTrue(result["partial"])
        self.assertFalse(result["rounds"][0]["complete"])

    def test_later_page_failure_preserves_earlier_page_candidates(self):
        http = RoutingHttp([
            ("/works/W1?", work("W1")),
            (
                "cursor=*",
                {
                    "results": [work("W2", doi="10.1000/two")],
                    "meta": {"next_cursor": "page-two"},
                },
            ),
            ("cursor=page-two", RuntimeError("page two unavailable")),
        ])

        result = citations.expand_citations(
            ["W1"],
            http_get=http,
            rounds=1,
            directions=("cited-by",),
            max_pages=2,
        )

        self.assertEqual([row["openalex_id"] for row in result["candidates"]], ["W2"])
        self.assertEqual(result["rounds"][0]["hits"], 1)
        self.assertEqual(result["rounds"][0]["unique_additions"], 1)
        self.assertEqual(result["rounds"][0]["failure_count"], 1)

    def test_checkpoint_resume_avoids_second_network_call(self):
        seed = work("W1", references=[])
        http = RoutingHttp([
            ("/works/W1?", seed),
            ("filter=cites:W1", {"results": [work("W2")], "meta": {}}),
        ])
        with tempfile.TemporaryDirectory() as tmp:
            store = CheckpointStore(tmp)
            first = citations.expand_citations(
                ["W1"], http_get=http, rounds=1, directions=("cited-by",), checkpoint_store=store
            )
            first_call_count = len(http.calls)
            second = citations.expand_citations(
                ["W1"],
                http_get=lambda *_: (_ for _ in ()).throw(AssertionError("network should not run")),
                rounds=1,
                directions=("cited-by",),
                checkpoint_store=store,
            )

        self.assertEqual(first["candidates"], second["candidates"])
        self.assertEqual(first_call_count, 2)
        self.assertTrue(second["rounds"][0]["resumed_requests"] >= 1)

    def test_multi_round_frontier_is_deterministic(self):
        http = RoutingHttp([
            ("/works/W1?", work("W1")),
            ("filter=cites:W1", {"results": [work("W2")], "meta": {}}),
            ("/works/W2?", work("W2")),
            ("filter=cites:W2", {"results": [work("W3")], "meta": {}}),
        ])

        result = citations.expand_citations(
            ["W1"], http_get=http, rounds=2, directions=("cited-by",)
        )

        self.assertEqual([item["unique_additions"] for item in result["rounds"]], [1, 1])
        self.assertEqual([item["discovery_round"] for item in result["candidates"]], [1, 2])


class SaturationTests(unittest.TestCase):
    def test_consecutive_low_additions_trigger_only_a_cautious_hint(self):
        analysis = citations.analyze_saturation(
            [{"round": 1, "unique_additions": 12},
             {"round": 2, "unique_additions": 2},
             {"round": 3, "unique_additions": 1}],
            low_new_threshold=2,
            consecutive_low_rounds=2,
        )

        self.assertTrue(analysis["hint_reached"])
        self.assertEqual(analysis["low_addition_streak"], 2)
        self.assertIn("not proof", analysis["disclaimer"].lower())
        self.assertNotIn("complete", analysis["message"].lower())

    def test_failed_round_cannot_establish_a_saturation_streak(self):
        analysis = citations.analyze_saturation(
            [{"round": 1, "unique_additions": 1, "complete": True},
             {"round": 2, "unique_additions": 0, "complete": False}],
            low_new_threshold=2,
            consecutive_low_rounds=2,
        )

        self.assertFalse(analysis["hint_reached"])
        self.assertEqual(analysis["low_addition_streak"], 0)


class CliTests(unittest.TestCase):
    def test_offline_fixture_writes_metadata_only_json(self):
        fixture = {
            "responses": [
                {"url_contains": "/works/W1?", "payload": work("W1")},
                {
                    "url_contains": "filter=cites:W1",
                    "payload": {"results": [work("W2", doi="10.1000/two")], "meta": {}},
                },
            ]
        }
        with tempfile.TemporaryDirectory() as tmp:
            fixture_path = Path(tmp) / "fixture.json"
            output_path = Path(tmp) / "result.json"
            fixture_path.write_text(json.dumps(fixture), encoding="utf-8")

            status = citations.main([
                "--seed", "W1",
                "--direction", "cited-by",
                "--offline-fixture", str(fixture_path),
                "--output", str(output_path),
            ])
            result = json.loads(output_path.read_text(encoding="utf-8"))

        self.assertEqual(status, 0)
        self.assertTrue(result["metadata_only"])
        self.assertEqual(result["candidates"][0]["openalex_id"], "W2")


if __name__ == "__main__":
    unittest.main()
