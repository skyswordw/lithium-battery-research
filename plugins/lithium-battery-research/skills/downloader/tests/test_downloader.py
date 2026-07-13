from __future__ import annotations

import csv
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SKILL_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = SKILL_ROOT / "scripts" / "downloader.py"
SPEC = importlib.util.spec_from_file_location("downloader", SCRIPT)
downloader = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
SPEC.loader.exec_module(downloader)


def finder_row(**overrides: str) -> dict[str, str]:
    row = {
        "schema_version": "2.0",
        "record_id": "paper-open",
        "title": "Low temperature battery heating experiment",
        "doi": "10.1234/open.1",
        "journal": "Applied Energy",
        "decision": "include",
        "oa_status": "open",
        "pdf_url": "https://example.test/open.pdf",
        "fulltext_status": "not-requested",
        "fulltext_path": "",
    }
    row.update(overrides)
    return row


def pdf_bytes(identity: str = "10.1234/open.1", title: str = "") -> bytes:
    content = f"%PDF-1.7\n{identity}\n{title}\n".encode()
    return content + b"x" * (2048 - len(content))


class DownloaderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="downloader-test-")
        self.root = Path(self.temp.name)
        self.finder = self.root / "finder"
        self.output = self.root / "output"
        self.finder.mkdir()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write_finder(self, rows: list[dict[str, str]], queue: list[dict[str, str]] | None = None) -> None:
        fields = list(finder_row())
        with (self.finder / "02-paper-ledger.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
        queue_fields = ["record_id", "title", "doi", "journal", "pdf_url", "access_route", "queue_reason", "status"]
        with (self.finder / "03-download-queue.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=queue_fields)
            writer.writeheader()
            writer.writerows(queue or [])

    def load_rows(self, name: str) -> list[dict[str, str]]:
        with (self.output / name).open(newline="", encoding="utf-8") as handle:
            return list(csv.DictReader(handle))

    def test_run_downloads_valid_oa_and_writes_fixed_contract(self) -> None:
        self.write_finder([finder_row()])

        def fake_get(url, headers, max_bytes):
            self.assertEqual("https://example.test/open.pdf", url)
            self.assertNotIn("Cookie", headers)
            return 200, {"content-type": "application/pdf", "x-final-url": url}, pdf_bytes()

        rows, tasks = downloader.run_workspace(
            self.finder / "02-paper-ledger.csv",
            self.finder / "03-download-queue.csv",
            self.output,
            http_get=fake_get,
            allow_local_urls=True,
        )
        self.assertEqual("acquired", rows[0]["status"])
        self.assertEqual("verified-doi", rows[0]["identity_status"])
        self.assertEqual([], tasks)
        self.assertEqual(set(downloader.REQUIRED_OUTPUTS), {path.name for path in self.output.iterdir()})
        self.assertEqual([], downloader.validate_workspace(self.output))

    def test_closed_and_human_review_records_become_manual_tasks(self) -> None:
        rows = [
            finder_row(record_id="closed", doi="10.1234/closed", oa_status="closed", pdf_url=""),
            finder_row(record_id="unclear", doi="10.1234/unclear", decision="human-review"),
            finder_row(record_id="excluded", doi="10.1234/excluded", decision="exclude"),
        ]
        queue = [{
            "record_id": "closed",
            "title": rows[0]["title"],
            "doi": rows[0]["doi"],
            "journal": rows[0]["journal"],
            "pdf_url": "https://example.test/article",
            "access_route": "institution-authorized-or-manual",
            "queue_reason": "No OA PDF",
            "status": "pending",
        }]
        self.write_finder(rows, queue)
        download_rows, tasks = downloader.run_workspace(
            self.finder / "02-paper-ledger.csv",
            self.finder / "03-download-queue.csv",
            self.output,
            allow_local_urls=True,
        )
        self.assertEqual(["manual-required", "manual-required", "not-eligible"], [row["status"] for row in download_rows])
        self.assertEqual(2, len(tasks))
        self.assertEqual("institution-authorized-or-manual", tasks[0]["access_route"])
        self.assertEqual([], downloader.validate_workspace(self.output))

    def test_access_control_html_is_never_saved_as_pdf(self) -> None:
        self.write_finder([finder_row()])

        def fake_get(url, headers, max_bytes):
            return 403, {"content-type": "text/html", "x-final-url": url}, b"<html>Access denied</html>"

        rows, tasks = downloader.run_workspace(
            self.finder / "02-paper-ledger.csv",
            self.finder / "03-download-queue.csv",
            self.output,
            http_get=fake_get,
            allow_local_urls=True,
        )
        self.assertEqual("manual-required", rows[0]["status"])
        self.assertEqual("manual-browser", tasks[0]["access_route"])
        self.assertEqual([], list((self.output / "papers").iterdir()))

    def test_invalid_pdf_is_failed_and_queued(self) -> None:
        self.write_finder([finder_row()])

        def fake_get(url, headers, max_bytes):
            return 200, {"content-type": "text/html", "x-final-url": url}, b"not a pdf" * 300

        rows, tasks = downloader.run_workspace(
            self.finder / "02-paper-ledger.csv",
            None,
            self.output,
            http_get=fake_get,
            allow_local_urls=True,
        )
        self.assertEqual("failed", rows[0]["status"])
        self.assertEqual("manual-oa-check", tasks[0]["access_route"])
        self.assertFalse(rows[0]["file_path"])

    def test_audit_artifacts_strip_query_parameters_and_credentials(self) -> None:
        signed = "https://example.test/open.pdf?token=temporary#fragment"
        self.write_finder([finder_row(pdf_url=signed)])

        def fake_get(url, headers, max_bytes):
            self.assertEqual(signed, url)
            return 200, {"content-type": "application/pdf", "x-final-url": url}, pdf_bytes()

        rows, _ = downloader.run_workspace(
            self.finder / "02-paper-ledger.csv",
            None,
            self.output,
            http_get=fake_get,
            allow_local_urls=True,
        )
        self.assertEqual("https://example.test/open.pdf", rows[0]["source_url"])

        other = self.root / "other"
        self.write_finder([finder_row(pdf_url="https://user:secret@example.test/open.pdf")])
        rows, tasks = downloader.run_workspace(
            self.finder / "02-paper-ledger.csv",
            None,
            other,
            allow_local_urls=True,
        )
        self.assertEqual("", rows[0]["source_url"])
        self.assertEqual("", tasks[0]["url"])
        self.assertNotIn("secret", (other / "01-download-ledger.csv").read_text(encoding="utf-8"))

    def test_manual_import_updates_mapping_and_queue(self) -> None:
        row = finder_row(oa_status="closed", pdf_url="")
        self.write_finder([row])
        downloader.run_workspace(
            self.finder / "02-paper-ledger.csv",
            self.finder / "03-download-queue.csv",
            self.output,
        )
        supplied = self.root / "supplied.pdf"
        supplied.write_bytes(pdf_bytes())
        result = downloader.import_pdf(self.output, supplied, record_id="paper-open")
        self.assertEqual("acquired", result["status"])
        self.assertEqual("manual-import", result["acquisition_method"])
        self.assertEqual("imported", self.load_rows("02-manual-queue.csv")[0]["status"])
        self.assertEqual([], downloader.validate_workspace(self.output))

    def test_wrong_manual_pdf_requires_identity_review(self) -> None:
        row = finder_row(oa_status="closed", pdf_url="")
        self.write_finder([row])
        downloader.run_workspace(self.finder / "02-paper-ledger.csv", None, self.output)
        supplied = self.root / "wrong.pdf"
        supplied.write_bytes(pdf_bytes("10.9999/different", "Unrelated paper title"))
        result = downloader.import_pdf(self.output, supplied, record_id="paper-open")
        self.assertEqual("needs-human-review", result["status"])
        self.assertEqual("conflict-doi", result["identity_status"])
        self.assertEqual("needs-human-review", self.load_rows("02-manual-queue.csv")[0]["status"])

    def test_import_without_hint_uses_unique_embedded_doi(self) -> None:
        rows = [
            finder_row(),
            finder_row(record_id="second", doi="10.1234/second", title="Battery cooling experiment"),
        ]
        for row in rows:
            row.update(oa_status="closed", pdf_url="")
        self.write_finder(rows)
        downloader.run_workspace(self.finder / "02-paper-ledger.csv", None, self.output)
        supplied = self.root / "supplied.pdf"
        supplied.write_bytes(pdf_bytes("10.1234/second"))
        result = downloader.import_pdf(self.output, supplied)
        self.assertEqual("second", result["record_id"])

    def test_unsupported_finder_schema_is_rejected(self) -> None:
        self.write_finder([finder_row(schema_version="99.0")])
        with self.assertRaises(downloader.DownloaderError):
            downloader.run_workspace(self.finder / "02-paper-ledger.csv", None, self.output)

    def test_validate_detects_tampered_pdf(self) -> None:
        self.write_finder([finder_row()])

        def fake_get(url, headers, max_bytes):
            return 200, {"content-type": "application/pdf", "x-final-url": url}, pdf_bytes()

        rows, _ = downloader.run_workspace(
            self.finder / "02-paper-ledger.csv",
            None,
            self.output,
            http_get=fake_get,
            allow_local_urls=True,
        )
        (self.output / rows[0]["file_path"]).write_bytes(b"tampered")
        issues = downloader.validate_workspace(self.output)
        self.assertTrue(any("PDF signature" in issue for issue in issues))
        self.assertTrue(any("sha256" in issue for issue in issues))

    def test_status_json_contains_only_auditable_counts(self) -> None:
        self.write_finder([finder_row(oa_status="closed", pdf_url="")])
        downloader.run_workspace(self.finder / "02-paper-ledger.csv", None, self.output)
        status = json.loads((self.output / "03-download-status.json").read_text(encoding="utf-8"))
        self.assertEqual("1.0", status["schema_version"])
        self.assertEqual({"manual-required": 1}, status["status_counts"])
        self.assertNotIn("credentials", status)

    def test_cli_run_import_and_validate_round_trip(self) -> None:
        self.write_finder([finder_row(oa_status="closed", pdf_url="")])
        run = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "run",
                "--finder-dir",
                str(self.finder),
                "--output-dir",
                str(self.output),
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(0, run.returncode, run.stderr)
        supplied = self.root / "manual.pdf"
        supplied.write_bytes(pdf_bytes())
        imported = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "import-pdf",
                "--output-dir",
                str(self.output),
                "--pdf",
                str(supplied),
                "--doi",
                "https://doi.org/10.1234/open.1",
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(0, imported.returncode, imported.stderr)
        validated = subprocess.run(
            [sys.executable, str(SCRIPT), "validate", "--output-dir", str(self.output)],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(0, validated.returncode, validated.stderr)


if __name__ == "__main__":
    unittest.main()
