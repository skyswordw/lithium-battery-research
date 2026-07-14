from __future__ import annotations

import csv
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PLUGIN = Path(__file__).resolve().parents[1]
FIXTURES = PLUGIN / "tests" / "fixtures"
SCRIPT = PLUGIN / "skills" / "downloader" / "scripts" / "downloader.py"
TRANSPORT_FIXTURE = FIXTURES / "downloader-v031-transport.json"
LEDGER_FIXTURE = FIXTURES / "downloader-v031-ledger.csv"
QUEUE_FIXTURE = FIXTURES / "downloader-v031-queue.csv"

SPEC = importlib.util.spec_from_file_location("downloader_v031", SCRIPT)
downloader = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
SPEC.loader.exec_module(downloader)


def pdf_bytes(doi: str, title: str, size: int) -> bytes:
    prefix = f"%PDF-1.7\n{doi}\n{title}\n".encode("utf-8")
    return prefix + b"x" * max(0, size - len(prefix))


class FixtureHttpGet:
    """Replay frozen responses while emulating urllib's redirect following."""

    def __init__(self, schedule_id: str) -> None:
        payload = json.loads(TRANSPORT_FIXTURE.read_text(encoding="utf-8"))
        schedule = next(item for item in payload["schedules"] if item["id"] == schedule_id)
        self.responses = {item["url"].casefold(): item for item in schedule["requests"]}
        self.calls: list[dict[str, object]] = []
        self.raw_urls: list[str] = []

    def __call__(self, url: str, headers: dict[str, str], max_bytes: int):
        self.calls.append({"url": url, "headers": dict(headers), "max_bytes": max_bytes})
        current = url
        followed: set[str] = set()
        while True:
            if current in followed:
                raise AssertionError(f"fixture redirect loop: {current}")
            followed.add(current)
            self.raw_urls.append(current)
            try:
                item = self.responses[current.casefold()]
            except KeyError as exc:
                raise AssertionError(f"unexpected fixture request: {current}") from exc
            status = int(item["status"])
            response_headers = {
                key.casefold(): value for key, value in item.get("headers", {}).items()
            }
            if status in {301, 302, 303, 307, 308} and response_headers.get("location"):
                current = response_headers["location"]
                continue
            if "body_pdf" in item:
                body_spec = item["body_pdf"]
                body = pdf_bytes(
                    body_spec["doi"],
                    body_spec["title"],
                    int(body_spec["size_bytes"]),
                )
            else:
                body = item.get("body", "").encode("utf-8")
            response_headers["x-final-url"] = current
            return status, response_headers, body[: max_bytes + 1]


class DownloaderV031NetworkTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="downloader-v031-network-")
        self.root = Path(self.temp.name)
        self.finder = self.root / "finder"
        self.finder.mkdir()
        self.ledger = self.finder / "02-paper-ledger.csv"
        self.queue = self.finder / "03-download-queue.csv"
        shutil.copyfile(LEDGER_FIXTURE, self.ledger)
        shutil.copyfile(QUEUE_FIXTURE, self.queue)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def rows(self, output: Path, name: str) -> list[dict[str, str]]:
        with (output / name).open(encoding="utf-8", newline="") as handle:
            return list(csv.DictReader(handle))

    def plan_isolated(self, output: Path) -> None:
        downloader.plan_workspace(
            self.ledger,
            self.queue,
            output,
            require_consent=False,
            allow_local_urls=True,
        )

    def test_downloader_planning_requires_separate_finder_handoff_by_default(self) -> None:
        with self.assertRaises(downloader.DownloaderError):
            downloader.plan_workspace(self.ledger, self.queue, self.root / "no-consent")
        self.assertFalse((self.root / "no-consent" / "01-download-ledger.csv").exists())

    def test_execute_before_task_authorization_makes_zero_requests(self) -> None:
        output = self.root / "unauthorized"
        self.plan_isolated(output)
        calls: list[str] = []

        def forbidden_get(url, _headers, _max_bytes):
            calls.append(url)
            raise AssertionError("network must not be called before task authorization")

        with self.assertRaises(downloader.DownloaderError):
            downloader.execute_workspace(
                output,
                http_get=forbidden_get,
                allow_local_urls=True,
            )
        self.assertEqual([], calls)

    def test_ieee_direct_succeeds_and_sciencedirect_challenge_stops(self) -> None:
        output = self.root / "institution-direct"
        self.plan_isolated(output)
        authorization = downloader.authorize_workspace(output, "institution-network-direct")
        self.assertEqual("institution-network-direct", authorization["access_mode"])

        ieee = FixtureHttpGet("ieee-network-direct")
        science_direct = FixtureHttpGet("sciencedirect-access-challenge")

        def transport(url, headers, max_bytes):
            folded = url.casefold()
            if "10.1109/tte.2020.3028475" in folded or "ieeexplore.ieee.org" in folded:
                return ieee(url, headers, max_bytes)
            if "10.1016/j.apenergy.2018.08.070" in folded or "sciencedirect.com" in folded:
                return science_direct(url, headers, max_bytes)
            raise AssertionError(f"unexpected request: {url}")

        rows, tasks = downloader.execute_workspace(
            output,
            http_get=transport,
            allow_local_urls=True,
        )
        by_id = {row["record_id"]: row for row in rows}
        success = by_id["ieee-drt"]
        self.assertEqual("1.1", success["schema_version"])
        self.assertEqual("acquired", success["status"])
        self.assertEqual("institution-network-direct", success["requested_route"])
        self.assertEqual("institution-network-direct", success["acquisition_method"])
        self.assertEqual("institution-network-direct", success["access_status"])
        self.assertEqual("valid-pdf", success["validation_status"])
        self.assertEqual("verified-doi", success["identity_status"])
        self.assertEqual("200", success["http_status"])
        self.assertEqual("application/pdf", success["content_type"])
        pdf = output / success["file_path"]
        self.assertTrue(pdf.read_bytes().startswith(b"%PDF-"))
        self.assertGreaterEqual(pdf.stat().st_size, 1024)

        challenged = by_id["applied-energy-heating"]
        self.assertEqual("manual-required", challenged["status"])
        self.assertEqual("access-challenge", challenged["access_status"])
        self.assertEqual("access-challenge", challenged["reason_code"])
        self.assertEqual("403", challenged["http_status"])
        self.assertEqual("", challenged["file_path"])
        self.assertTrue(
            any(
                task["record_id"] == "applied-energy-heating"
                and task["access_route"] == "access-challenge"
                for task in tasks
            )
        )
        self.assertEqual(1, len(science_direct.calls), "challenge response must stop exploration")
        self.assertNotIn("pdf", " ".join(science_direct.raw_urls).casefold())
        self.assertEqual([], downloader.validate_workspace(output))

        for call in [*ieee.calls, *science_direct.calls]:
            self.assertEqual({"Accept", "User-Agent"}, set(call["headers"]))
            for forbidden in ("Cookie", "Authorization", "Proxy-Authorization"):
                self.assertNotIn(forbidden, call["headers"])

        corpus = "\n".join(
            path.read_text(encoding="utf-8", errors="replace")
            for path in output.rglob("*")
            if path.is_file() and path.suffix.lower() in {".csv", ".json", ".md", ".txt"}
        ).casefold()
        for secret in ("set-cookie", "fake-test-only", "authorization:", "session="):
            self.assertNotIn(secret, corpus)
        self.assertNotIn("学校没有订阅", corpus)
        self.assertNotIn("not subscribed", corpus)

    def test_oa_only_authorization_does_not_probe_closed_records(self) -> None:
        output = self.root / "oa-only"
        self.plan_isolated(output)
        downloader.authorize_workspace(output, "oa-only")
        calls: list[str] = []

        def forbidden_get(url, _headers, _max_bytes):
            calls.append(url)
            raise AssertionError("closed records must not be probed in OA-only mode")

        rows, tasks = downloader.execute_workspace(
            output,
            http_get=forbidden_get,
            allow_local_urls=True,
        )
        self.assertEqual([], calls)
        self.assertTrue(all(row["access_status"] == "not-attempted" for row in rows))
        self.assertTrue(all(row["status"] == "manual-required" for row in rows))
        self.assertEqual(2, len(tasks))

    def test_unknown_entitlement_never_claims_the_institution_lacks_a_subscription(self) -> None:
        output = self.root / "unknown-entitlement"
        self.plan_isolated(output)
        downloader.authorize_workspace(output, "institution-network-direct")

        def not_found(url, _headers, _max_bytes):
            return 404, {"content-type": "text/html", "x-final-url": url}, b"<html>Not found</html>"

        rows, tasks = downloader.execute_workspace(
            output,
            http_get=not_found,
            allow_local_urls=True,
        )
        self.assertTrue(all(row["access_status"] == "not-entitled-or-unknown" for row in rows))
        self.assertTrue(all(row["status"] == "manual-required" for row in rows))
        self.assertTrue(all(task["access_route"] == "not-entitled-or-unknown" for task in tasks))
        corpus = "\n".join(
            path.read_text(encoding="utf-8", errors="replace")
            for path in output.rglob("*")
            if path.is_file() and path.suffix.lower() in {".csv", ".json", ".md"}
        ).casefold()
        self.assertIn("entitlement remains unknown", corpus)
        self.assertNotIn("not subscribed", corpus)
        self.assertNotIn("学校没有订阅", corpus)

    def test_wrong_paper_pdf_is_not_marked_acquired(self) -> None:
        output = self.root / "wrong-paper"
        self.plan_isolated(output)
        downloader.authorize_workspace(output, "institution-network-direct")
        wrong = FixtureHttpGet("wrong-paper-pdf")
        wrong_url = next(iter(wrong.responses.values()))["url"]

        def wrong_pdf(_url, headers, max_bytes):
            return wrong(wrong_url, headers, max_bytes)

        rows, tasks = downloader.execute_workspace(
            output,
            http_get=wrong_pdf,
            allow_local_urls=True,
        )
        self.assertTrue(all(row["status"] == "needs-human-review" for row in rows))
        self.assertTrue(all(row["identity_status"] == "conflict-doi" for row in rows))
        self.assertFalse(any(row["status"] == "acquired" for row in rows))
        self.assertTrue(all(task["access_route"] == "identity-check" for task in tasks))
        self.assertEqual([], list((output / "papers").iterdir()))

    def test_authorization_is_invalidated_when_finder_input_changes(self) -> None:
        output = self.root / "stale"
        self.plan_isolated(output)
        downloader.authorize_workspace(output, "institution-network-direct")
        self.ledger.write_text(
            self.ledger.read_text(encoding="utf-8") + "\n",
            encoding="utf-8",
        )
        calls: list[str] = []
        with self.assertRaises(downloader.DownloaderError):
            downloader.execute_workspace(
                output,
                http_get=lambda url, _headers, _max_bytes: calls.append(url),
                allow_local_urls=True,
            )
        self.assertEqual([], calls)

    def test_response_classifier_keeps_access_states_distinct(self) -> None:
        cases = (
            (401, {"content-type": "text/html"}, b"Sign in", "interactive-login-required"),
            (403, {"content-type": "text/html"}, b"Access denied", "access-challenge"),
            (407, {"content-type": "text/html"}, b"", "access-challenge"),
            (429, {"content-type": "text/html"}, b"unusual traffic", "access-challenge"),
            (202, {"content-type": "text/html"}, b"", "access-challenge"),
            (404, {"content-type": "text/html"}, b"Not found", "not-entitled-or-unknown"),
            (503, {"content-type": "text/html"}, b"Unavailable", "failed"),
            (200, {"content-type": "text/html"}, b"<html><form>Sign in</form></html>", "interactive-login-required"),
            (200, {"content-type": "text/html"}, b"<html>No PDF here</html>", "not-entitled-or-unknown"),
        )
        for status, headers, body, expected in cases:
            with self.subTest(status=status, expected=expected):
                access_status, reason = downloader.classify_response(status, headers, body)
                self.assertEqual(expected, access_status)
                self.assertTrue(reason)


class DownloaderV031CliGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="downloader-v031-cli-")
        self.root = Path(self.temp.name)
        self.finder = self.root / "finder"
        self.finder.mkdir()
        self.ledger = self.finder / "02-paper-ledger.csv"
        self.queue = self.finder / "03-download-queue.csv"
        shutil.copyfile(LEDGER_FIXTURE, self.ledger)
        shutil.copyfile(QUEUE_FIXTURE, self.queue)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def run_cli(
        self,
        *arguments: str,
        env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(SCRIPT), *arguments],
            cwd=PLUGIN,
            text=True,
            capture_output=True,
            timeout=30,
            check=False,
            env=env,
        )

    def network_guard(self) -> tuple[dict[str, str], Path]:
        guard = self.root / "network-guard"
        guard.mkdir()
        marker = guard / "network-attempted.txt"
        (guard / "sitecustomize.py").write_text(
            """import os
import pathlib
import socket

def blocked(address, *args, **kwargs):
    pathlib.Path(os.environ["DOWNLOADER_NETWORK_MARKER"]).write_text(str(address), encoding="utf-8")
    raise RuntimeError("network disabled by Downloader v0.3.1 CLI test")

socket.create_connection = blocked
""",
            encoding="utf-8",
        )
        environment = dict(os.environ)
        environment["DOWNLOADER_NETWORK_MARKER"] = str(marker)
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        environment["PYTHONPATH"] = os.pathsep.join(
            item for item in (str(guard), environment.get("PYTHONPATH", "")) if item
        )
        return environment, marker

    def test_cli_exposes_plan_authorize_run_and_completion_validation(self) -> None:
        top = self.run_cli("--help")
        self.assertEqual(0, top.returncode, top.stderr)
        for command in ("plan", "authorize", "run", "import-pdf", "validate"):
            self.assertRegex(top.stdout, rf"\b{command}\b")
        self.assertIn("--access-mode", self.run_cli("authorize", "--help").stdout)
        self.assertIn("--completion", self.run_cli("validate", "--help").stdout)

    def test_cli_requires_both_handoff_and_task_authorization_before_network(self) -> None:
        missing_handoff = self.root / "missing-handoff"
        planned = self.run_cli(
            "plan",
            "--ledger",
            str(self.ledger),
            "--download-queue",
            str(self.queue),
            "--output-dir",
            str(missing_handoff),
        )
        self.assertNotEqual(0, planned.returncode)
        self.assertFalse((missing_handoff / "01-download-ledger.csv").exists())

        output = self.root / "isolated"
        downloader.plan_workspace(
            self.ledger,
            self.queue,
            output,
            require_consent=False,
            allow_local_urls=True,
        )
        environment, marker = self.network_guard()
        rejected = self.run_cli("run", "--output-dir", str(output), env=environment)
        self.assertNotEqual(0, rejected.returncode)
        self.assertFalse(marker.exists(), "unauthorized CLI run contacted a network endpoint")

        authorized = self.run_cli(
            "authorize",
            "--output-dir",
            str(output),
            "--access-mode",
            "oa-only",
            env=environment,
        )
        self.assertEqual(0, authorized.returncode, authorized.stderr or authorized.stdout)
        executed = self.run_cli("run", "--output-dir", str(output), env=environment)
        self.assertEqual(0, executed.returncode, executed.stderr or executed.stdout)
        self.assertFalse(marker.exists(), "OA-only CLI run probed closed records")
        validated = self.run_cli(
            "validate", "--output-dir", str(output), "--completion", env=environment
        )
        self.assertEqual(0, validated.returncode, validated.stderr or validated.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
