from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPTS = Path(__file__).resolve().parents[1]
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from preflight import Endpoint, preflight_sources
from source_runtime import (
    CheckpointError,
    CheckpointStore,
    HttpRequestError,
    RetryPolicy,
    RetryingHttp,
    SOURCE_STATUSES,
    SOURCE_TIERS,
    SourceRunReport,
    add_polite_mailto,
    query_id,
    run_paginated,
)


class SequenceTransport:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, url, headers, timeout):
        self.calls.append((url, dict(headers), timeout))
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return response


class SourceRuntimeTests(unittest.TestCase):
    def test_retry_429_honours_bounded_retry_after_and_polite_mailto(self):
        transport = SequenceTransport([
            (429, {"Retry-After": "120"}, b""),
            (200, {"Content-Type": "application/json"}, b"{}"),
        ])
        sleeps = []
        client = RetryingHttp(
            transport=transport,
            policy=RetryPolicy(max_attempts=3, base_delay=0.1, max_delay=2.0, timeout=4.0),
            mailto="researcher@example.org",
            sleep=sleeps.append,
        )

        status, _, _ = client.get("https://api.openalex.org/works?search=battery")

        self.assertEqual(status, 200)
        self.assertEqual(sleeps, [2.0])
        self.assertEqual(len(transport.calls), 2)
        self.assertIn("mailto=researcher%40example.org", transport.calls[0][0])
        self.assertIn("mailto:researcher@example.org", transport.calls[0][1]["User-Agent"])
        self.assertIn("finder/0.3", transport.calls[0][1]["User-Agent"])
        self.assertEqual(transport.calls[0][2], 4.0)

    def test_polite_mailto_is_not_leaked_to_unrelated_hosts(self):
        url = "https://publisher.example/paper?x=1"
        self.assertEqual(add_polite_mailto(url, "researcher@example.org"), url)

    def test_timeout_and_5xx_retry_is_finite(self):
        transport = SequenceTransport([
            TimeoutError("slow"),
            (503, {}, b""),
            (500, {}, b""),
        ])
        sleeps = []
        client = RetryingHttp(
            transport=transport,
            policy=RetryPolicy(max_attempts=3, base_delay=0.25, max_delay=1.0),
            sleep=sleeps.append,
        )

        with self.assertRaises(HttpRequestError) as raised:
            client.get("https://api.crossref.org/works")

        self.assertEqual(raised.exception.attempts, 3)
        self.assertEqual(raised.exception.status, 500)
        self.assertEqual(sleeps, [0.25, 0.5])
        self.assertEqual(len(transport.calls), 3)

    def test_non_retryable_status_fails_once(self):
        transport = SequenceTransport([(400, {}, b"bad request")])
        client = RetryingHttp(transport=transport, policy=RetryPolicy(max_attempts=4))
        with self.assertRaises(HttpRequestError) as raised:
            client.get("https://api.openalex.org/works")
        self.assertFalse(raised.exception.retryable)
        self.assertEqual(len(transport.calls), 1)

    def test_source_report_has_uniform_t1_t2_t3_records(self):
        report = SourceRunReport()
        report.record_success("OpenAlex", "T1", hits=8, unique_additions=6)
        report.record_failure("Semantic Scholar", "T2", "HTTP 503", fallback_used=True)
        report.record_success("WoS import", "T3", hits=3, unique_additions=2, fallback_used=True)
        records = report.records()

        self.assertEqual({record["tier"] for record in records}, set(SOURCE_TIERS))
        self.assertTrue(all({
            "source", "tier", "status", "availability", "hits", "unique_additions",
            "failures", "errors", "fallback_used"
        }.issubset(record) for record in records))
        semantic = next(record for record in records if record["source"] == "Semantic Scholar")
        self.assertEqual(set(SOURCE_STATUSES), {
            "success", "zero-results", "partial", "failed", "skipped", "not-configured"
        })
        self.assertEqual(semantic["status"], "failed")
        self.assertEqual(semantic["availability"], "unavailable")
        self.assertTrue(semantic["fallback_used"])

    def test_source_status_distinguishes_zero_skipped_and_structured_failure(self):
        report = SourceRunReport(include_defaults=False)
        report.record_success("OpenAlex", "T1", hits=0, unique_additions=0)
        report.record_skipped("Semantic Scholar", "T2", "not requested")
        report.record_failure(
            "Crossref",
            "T1",
            HttpRequestError(
                "HTTP 503 after 3 attempt(s)",
                url="https://api.crossref.org/works",
                attempts=3,
                status=503,
                retryable=True,
            ),
            stage="search",
        )
        records = {record["source"]: record for record in report.records()}

        self.assertEqual("zero-results", records["OpenAlex"]["status"])
        self.assertEqual("skipped", records["Semantic Scholar"]["status"])
        error = records["Crossref"]["errors"][0]
        self.assertEqual(
            {
                "code": "http-503",
                "type": "HttpRequestError",
                "message": "HTTP 503 after 3 attempt(s)",
                "retryable": True,
                "attempts": 3,
                "http_status": 503,
                "stage": "search",
                "page": None,
            },
            error,
        )

    def test_success_after_recorded_failure_remains_partial(self):
        report = SourceRunReport()
        report.record_failure("OpenAlex", "T1", "preflight timeout")
        report.record_success("OpenAlex", "T1", hits=4, unique_additions=3)
        entry = next(item for item in report.records() if item["source"] == "OpenAlex")
        self.assertEqual("partial", entry["availability"])
        self.assertEqual(["preflight timeout"], entry["failures"])

    def test_preflight_keeps_independent_source_failure(self):
        transport = SequenceTransport([
            (200, {}, b'{"results": []}'),
            (503, {}, b""),
        ])
        client = RetryingHttp(
            transport=transport,
            policy=RetryPolicy(max_attempts=1),
        )
        endpoints = (
            Endpoint("OpenAlex", "T1", "https://api.openalex.org/works?per-page=1"),
            Endpoint("Crossref", "T1", "https://api.crossref.org/works?rows=0"),
        )

        report = preflight_sources(http=client, endpoints=endpoints)
        records = {record["source"]: record for record in report.records()}

        self.assertEqual(records["OpenAlex"]["availability"], "available")
        self.assertEqual(records["Crossref"]["availability"], "unavailable")
        self.assertIn("HTTP 503", records["Crossref"]["failures"][0])
        self.assertEqual("preflight", records["Crossref"]["errors"][0]["stage"])

    def test_preflight_rejects_malformed_success_payload(self):
        transport = SequenceTransport([(200, {}, b"{}")])
        client = RetryingHttp(transport=transport, policy=RetryPolicy(max_attempts=1))
        report = preflight_sources(
            http=client,
            endpoints=(Endpoint("OpenAlex", "T1", "https://api.openalex.org/works"),),
        )
        openalex = next(record for record in report.records() if record["source"] == "OpenAlex")
        self.assertEqual(openalex["availability"], "unavailable")
        self.assertIn("missing results", openalex["failures"][0])

    def test_checkpoint_identity_and_json_are_deterministic(self):
        self.assertEqual(
            query_id("  low-temperature   heating ", {"year": 2025, "pool": "strict"}),
            query_id("low-temperature heating", {"pool": "strict", "year": 2025}),
        )
        with tempfile.TemporaryDirectory() as tmp:
            store = CheckpointStore(tmp)
            path = store.save_completed(
                query="battery heating",
                source="OpenAlex",
                tier="T1",
                page=1,
                payload={"results": [{"id": "W1"}]},
                parameters={"per-page": 100},
            )
            payload = store.load_completed(
                query="battery heating",
                source="OpenAlex",
                tier="T1",
                page=1,
                parameters={"per-page": 100},
            )

            self.assertEqual(payload["results"][0]["id"], "W1")
            document = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(document["status"], "completed")
            self.assertEqual(document["schema_version"], "1")
            self.assertEqual(list(path.parent.glob(".checkpoint-*")), [])
            original = path.read_bytes()
            store.save_completed(
                query="battery heating",
                source="OpenAlex",
                tier="T1",
                page=1,
                payload={"results": [{"id": "W1"}]},
                parameters={"per-page": 100},
            )
            self.assertEqual(path.read_bytes(), original)

    def test_resume_skips_completed_pages_and_counts_unique_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = CheckpointStore(tmp)
            store.save_completed(
                query="battery", source="OpenAlex", tier="T1", page=1,
                payload={"results": [{"id": "W1"}]},
            )
            calls = []

            def fetch(page):
                calls.append(page)
                return {"results": [{"id": "W1" if page == 2 else "W3"}]}

            report = SourceRunReport()
            result = run_paginated(
                query="battery", source="OpenAlex", tier="T1", pages=[3, 1, 2, 2],
                fetch_page=fetch, checkpoint_store=store, report=report,
                item_identity=lambda item: item["id"],
            )

            self.assertTrue(result.complete)
            self.assertEqual(result.completed_pages, [1, 2, 3])
            self.assertEqual(result.resumed_pages, [1])
            self.assertEqual(calls, [2, 3])
            source = next(record for record in report.records() if record["source"] == "OpenAlex")
            self.assertEqual(source["hits"], 3)
            self.assertEqual(source["unique_additions"], 2)

    def test_failure_preserves_pages_and_next_run_resumes_them(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = CheckpointStore(tmp)
            first_calls = []

            def first_fetch(page):
                first_calls.append(page)
                if page == 2:
                    raise RuntimeError("source unavailable")
                return {"results": [{"id": f"W{page}"}]}

            first_report = SourceRunReport()
            first = run_paginated(
                query="battery", source="OpenAlex", tier="T1", pages=[1, 2, 3],
                fetch_page=first_fetch, checkpoint_store=store, report=first_report,
                item_identity=lambda item: item["id"],
            )
            self.assertFalse(first.complete)
            self.assertEqual(first.completed_pages, [1])
            status = next(record for record in first_report.records() if record["source"] == "OpenAlex")
            self.assertEqual(status["availability"], "partial")
            self.assertEqual("pagination", status["errors"][0]["stage"])
            self.assertEqual(2, status["errors"][0]["page"])
            self.assertEqual(status["errors"][0], first.error)

            second_calls = []

            def second_fetch(page):
                second_calls.append(page)
                return {"results": [{"id": f"W{page}"}]}

            second = run_paginated(
                query="battery", source="OpenAlex", tier="T1", pages=[1, 2, 3],
                fetch_page=second_fetch, checkpoint_store=store,
                item_identity=lambda item: item["id"],
            )
            self.assertTrue(second.complete)
            self.assertEqual(second.resumed_pages, [1])
            self.assertEqual(second_calls, [2, 3])

    def test_corrupt_checkpoint_is_not_silently_refetched(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = CheckpointStore(tmp)
            path = store.page_path("battery", "OpenAlex", 1)
            path.parent.mkdir(parents=True)
            path.write_text("not-json", encoding="utf-8")
            with self.assertRaises(CheckpointError):
                store.load_completed(
                    query="battery", source="OpenAlex", tier="T1", page=1
                )

    def test_checkpoint_identity_is_namespaced_by_protocol(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = CheckpointStore(tmp, protocol_id="sp1-first")
            second = CheckpointStore(tmp, protocol_id="sp1-second")
            first_path = first.save_completed(
                query="battery",
                source="OpenAlex",
                tier="T1",
                page=1,
                payload={"results": [{"id": "W1"}]},
            )
            second_path = second.save_completed(
                query="battery",
                source="OpenAlex",
                tier="T1",
                page=1,
                payload={"results": [{"id": "W2"}]},
            )

            self.assertNotEqual(first_path, second_path)
            self.assertIn("protocol-sp1-first", first_path.parts)
            self.assertEqual(
                "W1",
                first.load_completed(
                    query="battery", source="OpenAlex", tier="T1", page=1
                )["results"][0]["id"],
            )
            self.assertEqual(
                "sp1-first",
                json.loads(first_path.read_text(encoding="utf-8"))["protocol_id"],
            )


if __name__ == "__main__":
    unittest.main()
