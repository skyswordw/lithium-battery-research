#!/usr/bin/env python3
"""Offline black-box acceptance tests for the Finder public CLI."""

from __future__ import annotations

import csv
import functools
import http.server
import json
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path


PLUGIN_ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
FINDER = PLUGIN_ROOT / "skills" / "finder" / "scripts" / "finder.py"
JOURNAL_PROFILE = PLUGIN_ROOT / "shared" / "journal-pool.csv"
WARNING_PROFILE = PLUGIN_ROOT / "shared" / "warning-journals.csv"

EXPECTED_OUTPUTS = {
    "00-intake.md",
    "01-search-plan.md",
    "02-paper-ledger.csv",
    "03-download-queue.csv",
    "04-human-check.md",
    "05-tryout-feedback.md",
    "06-search-manifest.json",
    "07-source-status.json",
    "08-recall-report.md",
    "search-protocol.json",
    "run-state.json",
    "papers",
}

REQUIRED_LEDGER_COLUMNS = {
    "title",
    "schema_version",
    "abstract",
    "doi",
    "issn",
    "journal",
    "year",
    "journal_tier",
    "cas_zone_candidate",
    "warning_status",
    "document_type",
    "topic_tags",
    "topic_relevance",
    "evidence_level",
    "publication_status",
    "quality_status",
    "source_tier",
    "decision",
    "decision_reason",
    "source",
    "oa_status",
    "fulltext_status",
    "fulltext_path",
}


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def normalize_doi(value: str) -> str:
    value = value.strip().lower()
    value = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", value)
    return value


def normalize_title(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.lower())


def normalized_decision(row: dict[str, str]) -> str:
    return row["decision"].strip().lower().replace("_", "-")


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, _format: str, *args: object) -> None:
        return


class SharedProfileContractTests(unittest.TestCase):
    def test_active_pool_has_43_strict_and_8_supplement_entries(self) -> None:
        if not JOURNAL_PROFILE.exists():
            self.skipTest(f"shared journal profile is not implemented: {JOURNAL_PROFILE}")

        fields, rows = read_csv(JOURNAL_PROFILE)
        required = {
            "journal",
            "issn",
            "journal_tier",
            "cas_zone_candidate",
            "warning_status",
        }
        self.assertTrue(required.issubset(fields), f"journal profile columns: {fields}")

        active = [row for row in rows if row.get("active", "true").lower() == "true"]
        strict = [row for row in active if row["journal_tier"].lower() == "strict"]
        supplement = [
            row for row in active if row["journal_tier"].lower() == "supplement"
        ]
        self.assertEqual(43, len(strict))
        self.assertEqual(8, len(supplement))
        self.assertEqual(51, len(active))
        self.assertTrue(
            all(
                row["warning_status"].lower() == "none"
                or row["warning_status"].lower().startswith("clear")
                for row in active
            )
        )

    def test_warning_profile_is_separate_and_excluded_from_active_pool(self) -> None:
        missing = [path for path in (JOURNAL_PROFILE, WARNING_PROFILE) if not path.exists()]
        if missing:
            self.skipTest("shared profiles are not implemented: " + ", ".join(map(str, missing)))

        warning_fields, warning_rows = read_csv(WARNING_PROFILE)
        self.assertTrue(
            {"journal", "warning_year", "warning_level"}.issubset(warning_fields),
            f"warning profile columns: {warning_fields}",
        )
        _, pool_rows = read_csv(JOURNAL_PROFILE)
        active_titles = {
            normalize_title(row["journal"])
            for row in pool_rows
            if row.get("active", "true").lower() == "true"
        }
        warning_titles = {normalize_title(row["journal"]) for row in warning_rows}
        self.assertFalse(active_titles & warning_titles)


class FinderBlackBoxTests(unittest.TestCase):
    output_dir: Path
    rows: list[dict[str, str]]
    fields: list[str]
    tempdir: tempfile.TemporaryDirectory[str]
    server: http.server.ThreadingHTTPServer
    validation: subprocess.CompletedProcess[str]

    @classmethod
    def setUpClass(cls) -> None:
        missing = [
            path
            for path in (FINDER, JOURNAL_PROFILE, WARNING_PROFILE)
            if not path.exists()
        ]
        if missing:
            raise unittest.SkipTest(
                "Finder public contract is not implemented; missing: "
                + ", ".join(map(str, missing))
            )

        cls.tempdir = tempfile.TemporaryDirectory(prefix="finder-blackbox-")
        temp_root = Path(cls.tempdir.name)
        cls.output_dir = temp_root / "result"

        handler = functools.partial(QuietHandler, directory=str(FIXTURES))
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        thread.start()
        base_url = f"http://127.0.0.1:{cls.server.server_port}"

        template = (FIXTURES / "source-responses.template.json").read_text(
            encoding="utf-8"
        )
        source_fixture = temp_root / "source-responses.json"
        source_fixture.write_text(template.replace("{{BASE_URL}}", base_url), encoding="utf-8")

        command = [
            sys.executable,
            str(FINDER),
            "run",
            "--query",
            "low-temperature lithium-ion battery heating",
            "--confirm-scope",
            "--input",
            str(FIXTURES / "import-primary.csv"),
            "--input",
            str(FIXTURES / "import-secondary.ris"),
            "--output-dir",
            str(cls.output_dir),
            "--journal-profile",
            str(JOURNAL_PROFILE),
            "--warning-profile",
            str(WARNING_PROFILE),
            "--from-year",
            "2020",
            "--to-year",
            "2025",
            "--offline-fixture",
            str(source_fixture),
        ]
        completed = subprocess.run(
            command,
            cwd=PLUGIN_ROOT,
            text=True,
            capture_output=True,
            timeout=60,
            check=False,
        )
        if completed.returncode != 0:
            raise AssertionError(
                "Finder CLI failed.\n"
                f"command: {' '.join(command)}\n"
                f"stdout:\n{completed.stdout}\n"
                f"stderr:\n{completed.stderr}"
            )

        cls.validation = subprocess.run(
            [
                sys.executable,
                str(FINDER),
                "validate",
                "--output-dir",
                str(cls.output_dir),
            ],
            cwd=PLUGIN_ROOT,
            text=True,
            capture_output=True,
            timeout=30,
            check=False,
        )
        cls.fields, cls.rows = read_csv(cls.output_dir / "02-paper-ledger.csv")

    @classmethod
    def tearDownClass(cls) -> None:
        if hasattr(cls, "server"):
            cls.server.shutdown()
            cls.server.server_close()
        if hasattr(cls, "tempdir"):
            cls.tempdir.cleanup()

    def row_by_doi(self, doi: str) -> dict[str, str]:
        matches = [row for row in self.rows if normalize_doi(row["doi"]) == doi]
        self.assertEqual(1, len(matches), f"expected one ledger row for DOI {doi}")
        return matches[0]

    def assert_decision(self, doi: str, decision: str, reason_fragment: str) -> dict[str, str]:
        row = self.row_by_doi(doi)
        self.assertEqual(decision, normalized_decision(row))
        self.assertIn(reason_fragment, row["decision_reason"].lower())
        return row

    def test_output_contract_and_ledger_schema(self) -> None:
        self.assertEqual(EXPECTED_OUTPUTS, {path.name for path in self.output_dir.iterdir()})
        self.assertTrue((self.output_dir / "papers").is_dir())
        self.assertTrue(REQUIRED_LEDGER_COLUMNS.issubset(self.fields), self.fields)

    def test_validate_command_accepts_the_complete_output_directory(self) -> None:
        self.assertEqual(
            0,
            self.validation.returncode,
            "Finder validate command rejected its own output.\n"
            f"stdout:\n{self.validation.stdout}\n"
            f"stderr:\n{self.validation.stderr}",
        )

    def test_search_plan_records_natural_language_query(self) -> None:
        plan = (self.output_dir / "01-search-plan.md").read_text(encoding="utf-8").lower()
        self.assertIn("low-temperature lithium-ion battery heating", plan)
        self.assertIn("openalex", plan)
        self.assertIn("crossref", plan)

    def test_cross_source_doi_duplicate_collapses_and_merges_sources(self) -> None:
        row = self.row_by_doi("10.5555/lbr.0001")
        sources = row["source"].lower()
        self.assertIn("openalex", sources)
        self.assertIn("scopus", sources)
        self.assertIn("ris", sources)

    def test_doi_less_title_and_first_author_duplicate_collapses(self) -> None:
        target = normalize_title("Pack-level electrothermal estimation for cold operation")
        matches = [
            row
            for row in self.rows
            if not normalize_doi(row["doi"]) and normalize_title(row["title"]) == target
        ]
        self.assertEqual(1, len(matches))
        sources = matches[0]["source"].lower()
        self.assertIn("openalex", sources)
        self.assertIn("wos", sources)
        self.assertIn("ris", sources)

    def test_policy_exclusions_have_machine_readable_reasons(self) -> None:
        self.assert_decision("10.5555/lbr.0002", "exclude", "review")
        self.assert_decision("10.5555/lbr.0003", "exclude", "warning")
        self.assert_decision("10.5555/lbr.0004", "exclude", "pool")
        self.assert_decision("10.5555/lbr.0005", "exclude", "date")

    def test_ambiguous_records_enter_human_review(self) -> None:
        self.assert_decision("10.5555/lbr.0006", "human-review", "document-type")
        self.assert_decision("10.5555/lbr.0007", "human-review", "doi-link-mismatch")
        human_check = (self.output_dir / "04-human-check.md").read_text(
            encoding="utf-8"
        ).lower()
        self.assertIn("10.5555/lbr.0006", human_check)
        self.assertIn("10.5555/lbr.0007", human_check)

    def test_valid_oa_pdf_is_saved_and_validated(self) -> None:
        row = self.row_by_doi("10.5555/lbr.0008")
        self.assertEqual("include", normalized_decision(row))
        self.assertEqual("downloaded-validated", row["fulltext_status"].lower())
        fulltext = self.output_dir / row["fulltext_path"]
        self.assertTrue(fulltext.is_file(), fulltext)
        self.assertTrue(fulltext.read_bytes().startswith(b"%PDF-"))

    def test_non_pdf_oa_response_is_rejected_and_queued(self) -> None:
        row = self.row_by_doi("10.5555/lbr.0009")
        self.assertNotEqual("downloaded-validated", row["fulltext_status"].lower())
        if row["fulltext_path"].strip():
            self.assertFalse((self.output_dir / row["fulltext_path"]).exists())
        _, queue = read_csv(self.output_dir / "03-download-queue.csv")
        queue_dois = {normalize_doi(item.get("doi", "")) for item in queue}
        self.assertIn("10.5555/lbr.0009", queue_dois)
        self.assertFalse(any(path.suffix.lower() == ".html" for path in (self.output_dir / "papers").iterdir()))

    def test_partial_api_failure_preserves_successful_results(self) -> None:
        self.assertEqual("include", normalized_decision(self.row_by_doi("10.5555/lbr.0008")))
        feedback = (self.output_dir / "05-tryout-feedback.md").read_text(
            encoding="utf-8"
        ).lower()
        self.assertIn("crossref", feedback)
        self.assertRegex(feedback, r"timeout|failed|unavailable|error")


class PluginPrivacyTests(unittest.TestCase):
    def test_distributable_plugin_has_no_operational_or_personal_leaks(self) -> None:
        text_suffixes = {".csv", ".json", ".md", ".py", ".toml", ".txt", ".yaml", ".yml"}
        files = [
            path
            for path in PLUGIN_ROOT.rglob("*")
            if path.is_file()
            and path.suffix.lower() in text_suffixes
            and "tests" not in path.relative_to(PLUGIN_ROOT).parts
        ]
        corpus = "\n".join(path.read_text(encoding="utf-8", errors="replace") for path in files)
        checks = {
            "private key material": r"-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----",
            "credential assignment": r"(?i)(?:api[_-]?key|password|secret|access[_-]?token)\s*[:=]\s*['\"][^'\"]+",
            "email address": r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b",
            "private IPv4 address": r"\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b",
            "local absolute path": r"(?:/Users/|/Volumes/|[A-Za-z]:\\Users\\)",
            "SSH or FRP endpoint": r"(?i)(?:ssh://|\bfrp(?:-dog)?\b)",
            "client-specific wording": r"(?i)\b(?:client|customer)\b|课题组|客户|老师",
            "faculty profile": r"(?i)faculty\.[a-z0-9.-]+|faculty[-_ ]profile",
            "internal process document": r"docs/20\d{2}-\d{2}-\d{2}-",
        }
        failures = [label for label, pattern in checks.items() if re.search(pattern, corpus)]
        self.assertFalse(failures, f"privacy scan findings: {failures}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
