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
import urllib.request
from pathlib import Path


PLUGIN = Path(__file__).resolve().parents[1]
FIXTURES = PLUGIN / "tests" / "fixtures"
SCRIPT = PLUGIN / "skills" / "downloader" / "scripts" / "downloader.py"
LEDGER_FIXTURE = FIXTURES / "downloader-v032-ledger.csv"
QUEUE_FIXTURE = FIXTURES / "downloader-v032-queue.csv"

SPEC = importlib.util.spec_from_file_location("downloader_v032", SCRIPT)
downloader = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
SPEC.loader.exec_module(downloader)


def pdf_bytes(doi: str, title: str, size: int = 4096) -> bytes:
    prefix = f"%PDF-1.7\n{doi}\n{title}\n".encode("utf-8")
    return prefix + b"x" * max(0, size - len(prefix))


class DownloaderV032RoutingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="downloader-v032-routing-")
        self.root = Path(self.temp.name)
        self.finder = self.root / "finder"
        self.finder.mkdir()
        self.ledger = self.finder / "02-paper-ledger.csv"
        self.queue = self.finder / "03-download-queue.csv"
        shutil.copyfile(LEDGER_FIXTURE, self.ledger)
        shutil.copyfile(QUEUE_FIXTURE, self.queue)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def plan_isolated(self, output: Path) -> None:
        downloader.plan_workspace(
            self.ledger,
            self.queue,
            output,
            require_consent=False,
            allow_local_urls=True,
        )

    def rows(self, output: Path, name: str) -> list[dict[str, str]]:
        with (output / name).open(encoding="utf-8", newline="") as handle:
            return list(csv.DictReader(handle))

    def test_strict_sites_are_centralized_and_extensible(self) -> None:
        policy = downloader.load_strict_sites()
        self.assertEqual(
            {"ieeexplore.ieee.org", "sciencedirect.com", "linkinghub.elsevier.com"},
            {item["host"] for item in policy},
        )
        self.assertEqual(
            "sciencedirect.com",
            downloader.strict_site_for_url("https://www.sciencedirect.com/science/article/pii/x"),
        )
        self.assertEqual("", downloader.strict_site_for_url("https://api.openalex.org/works/x"))

    def test_ieee_and_sciencedirect_make_zero_cli_requests(self) -> None:
        output = self.root / "strict"
        self.plan_isolated(output)
        downloader.authorize_workspace(output, "institution-network-direct")
        calls: list[str] = []

        def forbidden_get(url, _headers, _max_bytes):
            calls.append(url)
            raise AssertionError("strict publisher route must not reach CLI transport")

        rows, tasks = downloader.execute_workspace(
            output, http_get=forbidden_get, allow_local_urls=True
        )
        self.assertEqual([], calls)
        self.assertTrue(all(row["status"] == "manual-required" for row in rows))
        self.assertTrue(all(row["reason_code"] == "browser-handoff-required" for row in rows))
        self.assertTrue(all(row["access_status"] == "interactive-login-required" for row in rows))
        self.assertEqual({"browser-required"}, {task["access_route"] for task in tasks})
        status = json.loads((output / "03-download-status.json").read_text(encoding="utf-8"))
        self.assertEqual("oa-only", status["effective_access_mode"])
        self.assertEqual([], downloader.validate_workspace(output, completion=True))

    def test_redirect_handler_stops_before_strict_site(self) -> None:
        handler = downloader.SafeRedirectHandler()
        request = urllib.request.Request("https://repository.example/article")
        with self.assertRaises(downloader.BrowserHandoffError):
            handler.redirect_request(
                request,
                None,
                302,
                "Found",
                {},
                "https://ieeexplore.ieee.org/document/9214912",
            )

    def test_access_challenge_on_non_strict_oa_url_pauses_without_bypass(self) -> None:
        output = self.root / "challenge"
        fields, records = downloader.read_csv(self.ledger)
        record = records[0]
        record.update(oa_status="open", pdf_url="https://repository.example/open.pdf")
        downloader.write_csv(self.ledger, fields, [record])
        downloader.write_csv(self.queue, ["record_id", "access_route", "queue_reason", "status"], [])
        self.plan_isolated(output)
        downloader.authorize_workspace(output, "oa-only")
        calls: list[str] = []

        def challenge(url, _headers, _max_bytes):
            calls.append(url)
            return 202, {"content-type": "text/html", "x-final-url": url}, b""

        rows, tasks = downloader.execute_workspace(
            output, http_get=challenge, allow_local_urls=True
        )
        self.assertEqual(["https://repository.example/open.pdf"], calls)
        self.assertEqual("access-challenge", rows[0]["access_status"])
        self.assertEqual("access-challenge", tasks[0]["access_route"])
        self.assertEqual([], list((output / "papers").iterdir()))

    def test_browser_import_verifies_identity_and_hash(self) -> None:
        output = self.root / "browser-import"
        self.plan_isolated(output)
        downloader.authorize_workspace(output, "oa-only")
        downloader.execute_workspace(
            output,
            http_get=lambda *_: (_ for _ in ()).throw(AssertionError("strict route requested")),
            allow_local_urls=True,
        )
        row = self.rows(output, "01-download-ledger.csv")[0]
        supplied = self.root / "browser.pdf"
        supplied.write_bytes(pdf_bytes(row["doi"], row["title"]))
        result = downloader.import_pdf(
            output,
            supplied,
            record_id=row["record_id"],
            method="browser-assisted-manual",
        )
        self.assertEqual("acquired", result["status"])
        self.assertEqual("browser-assisted-manual", result["acquisition_method"])
        self.assertEqual("verified-doi", result["identity_status"])
        self.assertEqual(64, len(result["sha256"]))
        self.assertEqual([], downloader.validate_workspace(output, completion=True))

    def test_outputs_contain_no_browser_or_auth_state(self) -> None:
        output = self.root / "privacy"
        self.plan_isolated(output)
        corpus = "\n".join(
            path.read_text(encoding="utf-8", errors="replace")
            for path in output.rglob("*")
            if path.is_file() and path.suffix.casefold() in {".csv", ".json", ".md", ".txt"}
        ).casefold()
        for token in ("cookie:", "authorization:", "localstorage", "access_token=", "session="):
            self.assertNotIn(token, corpus)
        self.assertNotIn("学校没有订阅", corpus)
        self.assertNotIn("not subscribed", corpus)


class DownloaderV032CliGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="downloader-v032-cli-")
        self.root = Path(self.temp.name)
        self.finder = self.root / "finder"
        self.finder.mkdir()
        self.ledger = self.finder / "02-paper-ledger.csv"
        self.queue = self.finder / "03-download-queue.csv"
        shutil.copyfile(LEDGER_FIXTURE, self.ledger)
        shutil.copyfile(QUEUE_FIXTURE, self.queue)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def run_cli(self, *arguments: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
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
    raise RuntimeError("network disabled by Downloader v0.3.2 CLI test")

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

    def test_cli_exposes_batch_and_browser_import_options(self) -> None:
        top = self.run_cli("--help")
        self.assertEqual(0, top.returncode, top.stderr)
        for command in ("plan", "authorize", "run", "import-pdf", "validate"):
            self.assertRegex(top.stdout, rf"\b{command}\b")
        self.assertIn("--luna-batch-size", self.run_cli("plan", "--help").stdout)
        self.assertIn("browser-assisted-manual", self.run_cli("import-pdf", "--help").stdout)

    def test_strict_routes_remain_offline_before_and_after_authorization(self) -> None:
        output = self.root / "strict"
        downloader.plan_workspace(
            self.ledger, self.queue, output, require_consent=False, allow_local_urls=True
        )
        environment, marker = self.network_guard()
        rejected = self.run_cli("run", "--output-dir", str(output), env=environment)
        self.assertNotEqual(0, rejected.returncode)
        self.assertFalse(marker.exists())
        authorized = self.run_cli(
            "authorize", "--output-dir", str(output), "--access-mode", "oa-only", env=environment
        )
        self.assertEqual(0, authorized.returncode, authorized.stderr or authorized.stdout)
        executed = self.run_cli("run", "--output-dir", str(output), env=environment)
        self.assertEqual(0, executed.returncode, executed.stderr or executed.stdout)
        self.assertFalse(marker.exists(), "strict-site CLI run contacted a network endpoint")


if __name__ == "__main__":
    unittest.main(verbosity=2)
