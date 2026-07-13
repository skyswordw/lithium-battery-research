from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path


PLUGIN = Path(__file__).resolve().parents[1]
SCRIPTS = PLUGIN / "skills" / "finder" / "scripts"
FIXTURE = PLUGIN / "tests" / "fixtures" / "finder-v03-failure-schedules.json"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from preflight import Endpoint, preflight_sources
from source_runtime import (
    CheckpointStore,
    HttpRequestError,
    RetryPolicy,
    RetryingHttp,
    SourceRunReport,
    run_paginated,
)


class FixtureTransport:
    def __init__(self, requests: list[dict[str, object]]) -> None:
        self.requests = list(requests)
        self.calls = 0

    def __call__(self, _url: str, _headers: dict[str, str], _timeout: float):
        self.calls += 1
        if not self.requests:
            raise AssertionError("failure schedule was exhausted")
        item = self.requests.pop(0)
        if "raise" in item:
            failure = item["raise"]
            if not isinstance(failure, dict) or failure.get("type") != "TimeoutError":
                raise AssertionError(f"unsupported fixture exception: {failure!r}")
            raise TimeoutError(str(failure.get("message") or "simulated timeout"))
        if "raw_body" in item:
            body = str(item["raw_body"]).encode("utf-8")
        else:
            body = json.dumps(item.get("json", {}), sort_keys=True).encode("utf-8")
        return int(item["status"]), dict(item.get("headers", {})), body


def schedules() -> dict[str, dict[str, object]]:
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return {item["id"]: item for item in payload["schedules"]}


class FinderV03FailureInjectionTests(unittest.TestCase):
    def test_rate_limit_schedule_retries_then_returns_the_valid_response(self) -> None:
        schedule = schedules()["rate-limit-then-success"]
        transport = FixtureTransport(schedule["requests"])
        client = RetryingHttp(
            transport=transport,
            policy=RetryPolicy(max_attempts=3, base_delay=0, max_delay=0),
            sleep=lambda _delay: None,
        )
        status, _, body = client.get("https://api.openalex.org/works")
        self.assertEqual(200, status)
        self.assertEqual([], json.loads(body)["results"])
        self.assertEqual(2, transport.calls)

    def test_permanent_503_schedule_stops_at_the_configured_bound(self) -> None:
        schedule = schedules()["permanent-service-unavailable"]
        transport = FixtureTransport(schedule["requests"])
        client = RetryingHttp(
            transport=transport,
            policy=RetryPolicy(max_attempts=4, base_delay=0, max_delay=0),
            sleep=lambda _delay: None,
        )
        with self.assertRaises(HttpRequestError) as raised:
            client.get("https://api.crossref.org/works")
        self.assertEqual(4, raised.exception.attempts)
        self.assertEqual(503, raised.exception.status)
        self.assertTrue(raised.exception.retryable)
        self.assertEqual(4, transport.calls)

    def test_transport_timeout_schedule_retries_without_discarding_the_run(self) -> None:
        schedule = schedules()["transport-timeout-then-success"]
        transport = FixtureTransport(schedule["requests"])
        client = RetryingHttp(
            transport=transport,
            policy=RetryPolicy(max_attempts=2, base_delay=0, max_delay=0),
            sleep=lambda _delay: None,
        )
        status, _, body = client.get("https://api.openalex.org/works")
        self.assertEqual(200, status)
        self.assertEqual([], json.loads(body)["results"])
        self.assertEqual(2, transport.calls)

    def test_malformed_success_schedule_is_a_failure_not_zero_results(self) -> None:
        schedule = schedules()["malformed-success-response"]
        transport = FixtureTransport(schedule["requests"])
        report = preflight_sources(
            http=RetryingHttp(
                transport=transport,
                policy=RetryPolicy(max_attempts=1, base_delay=0, max_delay=0),
            ),
            endpoints=(Endpoint("OpenAlex", "T1", "https://api.openalex.org/works"),),
        )
        entry = next(item for item in report.records() if item["source"] == "OpenAlex")
        self.assertEqual("failed", entry["status"])
        self.assertNotEqual("zero-results", entry["status"])
        self.assertEqual(1, len(entry["errors"]))
        self.assertEqual("preflight", entry["errors"][0]["stage"])

    def test_interrupted_pagination_resumes_without_refetching_page_one(self) -> None:
        schedule = schedules()["pagination-interrupted-after-checkpoint"]
        first_transport = FixtureTransport(schedule["requests"])
        first_client = RetryingHttp(
            transport=first_transport,
            policy=RetryPolicy(max_attempts=3, base_delay=0, max_delay=0),
            sleep=lambda _delay: None,
        )

        def fetch_first(_page: int):
            _, _, body = first_client.get("https://api.openalex.org/works")
            return json.loads(body)

        with tempfile.TemporaryDirectory(prefix="finder-v03-checkpoint-") as directory:
            store = CheckpointStore(directory, protocol_id="sp1-11111111111111111111")
            report = SourceRunReport(include_defaults=False)
            first = run_paginated(
                query="low-temperature battery heating",
                source="OpenAlex",
                tier="T1",
                pages=[1, 2],
                fetch_page=fetch_first,
                checkpoint_store=store,
                report=report,
                item_identity=lambda item: item["id"],
            )
            self.assertFalse(first.complete)
            self.assertEqual([1], first.completed_pages)
            self.assertEqual(2, first.failed_page)
            self.assertEqual(4, first_transport.calls)
            entry = next(item for item in report.records() if item["source"] == "OpenAlex")
            self.assertEqual("partial", entry["status"])
            error = entry["errors"][0]
            self.assertEqual("pagination", error["stage"])
            self.assertEqual(2, error["page"])
            self.assertEqual(503, error["http_status"])
            self.assertEqual(3, error["attempts"])
            self.assertTrue(error["retryable"])

            second_transport = FixtureTransport(
                [
                    {
                        "status": 200,
                        "headers": {},
                        "json": {"meta": {"next_cursor": None}, "results": []},
                    }
                ]
            )
            second_client = RetryingHttp(
                transport=second_transport,
                policy=RetryPolicy(max_attempts=1, base_delay=0, max_delay=0),
            )

            def fetch_second(_page: int):
                _, _, body = second_client.get("https://api.openalex.org/works")
                return json.loads(body)

            resumed = run_paginated(
                query="low-temperature battery heating",
                source="OpenAlex",
                tier="T1",
                pages=[1, 2],
                fetch_page=fetch_second,
                checkpoint_store=store,
                item_identity=lambda item: item["id"],
            )
            self.assertTrue(resumed.complete)
            self.assertEqual([1], resumed.resumed_pages)
            self.assertEqual(1, second_transport.calls)


if __name__ == "__main__":
    unittest.main(verbosity=2)
