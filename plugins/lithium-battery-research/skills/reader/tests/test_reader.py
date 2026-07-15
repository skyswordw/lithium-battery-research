from __future__ import annotations

import csv
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PLUGIN_DIR = Path(__file__).resolve().parents[3]
SHARED_DIR = PLUGIN_DIR / "shared"
if str(SHARED_DIR) not in sys.path:
    sys.path.insert(0, str(SHARED_DIR))

import workflow_consent

FINDER_PROTOCOL_PATH = PLUGIN_DIR / "skills" / "finder" / "scripts" / "protocol.py"
FINDER_PROTOCOL_SPEC = importlib.util.spec_from_file_location(
    "finder_protocol_for_reader_tests", FINDER_PROTOCOL_PATH
)
finder_protocol = importlib.util.module_from_spec(FINDER_PROTOCOL_SPEC)
assert FINDER_PROTOCOL_SPEC and FINDER_PROTOCOL_SPEC.loader
sys.modules[FINDER_PROTOCOL_SPEC.name] = finder_protocol
FINDER_PROTOCOL_SPEC.loader.exec_module(finder_protocol)


SKILL_DIR = Path(__file__).resolve().parents[1]
SCRIPT = SKILL_DIR / "scripts" / "reader.py"
DIMENSIONS = (
    "problem",
    "representation",
    "input_output",
    "objective",
    "computation",
    "data",
    "evidence",
    "delta",
    "limitation",
)


class ReaderCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.finder = self.root / "finder"
        self.output = self.root / "reader"
        (self.finder / "papers").mkdir(parents=True)
        self.pdf = self.finder / "papers" / "paper.pdf"
        self.pdf.write_bytes(b"%PDF-1.4\nreader fixture\n")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def run_cli(self, *args: str, expected: int = 0) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(expected, result.returncode, result.stdout + result.stderr)
        return result

    def write_ledger(self, rows: list[dict[str, str]], schema_version: str = "2.0") -> None:
        fields = [
            "schema_version",
            "record_id",
            "title",
            "doi",
            "journal",
            "year",
            "decision",
            "fulltext_status",
            "fulltext_path",
        ]
        with (self.finder / "02-paper-ledger.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(
                [
                    {
                        "schema_version": schema_version,
                        "record_id": row.get("record_id", f"record-{index}"),
                        **row,
                    }
                    for index, row in enumerate(rows, start=1)
                ]
            )

    def write_download_mapping(self, rows: list[dict[str, str]]) -> Path:
        downloads = self.root / "downloads"
        downloads.mkdir(exist_ok=True)
        mapping = downloads / "download-mapping.csv"
        with mapping.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=("record_id", "doi", "file_path", "status"),
            )
            writer.writeheader()
            writer.writerows(rows)
        return mapping

    def authorize_reader(self) -> None:
        planned = finder_protocol.normalize_intake({
            "mode": "quick",
            "workflow": "quick-search",
            "research_question": "Low-temperature lithium-ion battery heating",
            "battery_chemistries": ["lithium-ion"],
            "system_levels": ["cell"],
            "operating_conditions": ["low temperature"],
            "interventions": ["internal heating"],
            "outcomes": ["heating rate"],
            "evidence_types": ["experimental validation"],
            "exclusion_criteria": ["Review", "material modification without active heating"],
            "year_range": {"from": 2020, "to": 2026},
            "concept_groups": {
                "required": [
                    {"name": "battery", "terms": ["lithium-ion battery"]},
                    {"name": "condition", "terms": ["low temperature"]},
                ],
                "optional": [
                    {"name": "heating", "terms": ["internal heating"]},
                ],
                "exclude": [],
            },
        })
        protocol = finder_protocol.confirm_protocol(planned, choice="resolved")
        finder_protocol.save_protocol(self.finder / "search-protocol.json", protocol)
        (self.finder / "run-state.json").write_text(
            json.dumps({"protocol_id": protocol["protocol_id"], "state": "complete"}) + "\n",
            encoding="utf-8",
        )
        workflow_consent.write_consent(self.finder, ["reader"])

    def prepare(self, pdf_path: str = "papers/paper.pdf") -> Path:
        self.write_ledger(
            [
                {
                    "title": "Low-temperature battery heating",
                    "doi": "10.1000/reader.1",
                    "journal": "Applied Energy",
                    "year": "2025",
                    "decision": "include",
                    "fulltext_status": "downloaded",
                    "fulltext_path": pdf_path,
                },
                {
                    "title": "Excluded review",
                    "doi": "10.1000/review.1",
                    "journal": "Applied Energy",
                    "year": "2024",
                    "decision": "exclude",
                    "fulltext_status": "downloaded",
                    "fulltext_path": pdf_path,
                },
            ]
        )
        self.authorize_reader()
        self.run_cli("prepare", "--finder-dir", str(self.finder), "--output-dir", str(self.output))
        records = list((self.output / "records").glob("*.json"))
        self.assertEqual(1, len(records))
        return records[0]

    def test_prepare_reads_only_successful_nature_downloader_mapping_rows(self) -> None:
        self.write_ledger(
            [
                {
                    "record_id": "downloaded-paper",
                    "title": "Downloaded battery paper",
                    "doi": "10.1000/downloaded",
                    "journal": "Applied Energy",
                    "year": "2025",
                    "decision": "include",
                    "fulltext_status": "not-requested",
                    "fulltext_path": "",
                },
                {
                    "record_id": "failed-paper",
                    "title": "Unavailable battery paper",
                    "doi": "10.1000/failed",
                    "journal": "Applied Energy",
                    "year": "2024",
                    "decision": "include",
                    "fulltext_status": "not-requested",
                    "fulltext_path": "",
                },
            ]
        )
        downloads = self.root / "downloads" / "PDFs"
        downloads.mkdir(parents=True)
        (downloads / "paper.pdf").write_bytes(b"%PDF-1.4\nreader mapping fixture\n")
        mapping = self.write_download_mapping(
            [
                {
                    "record_id": "downloaded-paper",
                    "doi": "10.1000/downloaded",
                    "file_path": "PDFs/paper.pdf",
                    "status": "downloaded",
                },
                {
                    "record_id": "failed-paper",
                    "doi": "10.1000/failed",
                    "file_path": "",
                    "status": "failed_after_retry",
                },
            ]
        )
        self.authorize_reader()
        self.run_cli(
            "prepare",
            "--finder-dir",
            str(self.finder),
            "--download-mapping",
            str(mapping),
            "--output-dir",
            str(self.output),
        )
        with (self.output / "01-reading-queue.csv").open(encoding="utf-8", newline="") as handle:
            queue = list(csv.DictReader(handle))
        self.assertEqual(1, len(queue))
        self.assertEqual("10.1000/downloaded", queue[0]["doi"])
        self.assertEqual("available", queue[0]["pdf_status"])

    def test_prepare_accepts_a_manually_downloaded_pdf_path(self) -> None:
        manual_pdf = self.root / "manually-downloaded.pdf"
        manual_pdf.write_bytes(b"%PDF-1.4\nmanual browser handoff fixture\n")
        self.run_cli(
            "prepare",
            "--pdf",
            str(manual_pdf),
            "--output-dir",
            str(self.output),
        )
        with (self.output / "01-reading-queue.csv").open(encoding="utf-8", newline="") as handle:
            queue = list(csv.DictReader(handle))
        self.assertEqual(1, len(queue))
        self.assertEqual("available", queue[0]["pdf_status"])
        self.assertEqual(str(manual_pdf.resolve()), queue[0]["source_pdf"])

    def complete_record(self, path: Path) -> dict:
        record = json.loads(path.read_text(encoding="utf-8"))
        record["reading_status"] = "complete"
        record["coverage"] = {"pages_read": ["1-12"], "sections_read": ["all"], "notes": ""}
        for index, dimension in enumerate(DIMENSIONS, start=1):
            record["dimensions"][dimension] = {
                "summary": f"Verified {dimension} summary.",
                "claims": [
                    {
                        "claim_id": f"{record['paper_id']}-{dimension}-01",
                        "statement": f"Verified statement for {dimension}.",
                        "evidence_scope": "full_text",
                        "support": "direct",
                        "locator": {
                            "section": dimension,
                            "page": str(index),
                            "figure": "",
                            "table": "",
                            "supplement": "",
                        },
                        "excerpt": "",
                        "confidence": "high",
                        "notes": "",
                    }
                ],
                "unknowns": [],
            }
        path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        return record

    def test_prepare_creates_contract_and_only_included_rows(self) -> None:
        record_path = self.prepare()
        expected = {
            "00-reader-intake.md",
            "01-reading-queue.csv",
            "02-evidence-ledger.csv",
            "03-cross-paper-synthesis.md",
            "04-human-check.md",
            "synthesis.json",
            "records",
            "papers",
        }
        self.assertTrue(expected.issubset({path.name for path in self.output.iterdir()}))
        record = json.loads(record_path.read_text(encoding="utf-8"))
        self.assertEqual("pending", record["reading_status"])
        self.assertEqual(list(DIMENSIONS), list(record["dimensions"]))
        self.run_cli("validate", "--output-dir", str(self.output), "--allow-incomplete")

    def test_prepare_accepts_legacy_unversioned_finder_ledger(self) -> None:
        self.write_ledger(
            [{
                "title": "Legacy included paper",
                "doi": "10.1000/legacy.1",
                "journal": "Applied Energy",
                "year": "2024",
                "decision": "included",
                "fulltext_status": "downloaded",
                "fulltext_path": "papers/paper.pdf",
            }],
            schema_version="",
        )
        self.authorize_reader()
        self.run_cli("prepare", "--finder-dir", str(self.finder), "--output-dir", str(self.output))
        self.assertEqual(1, len(list((self.output / "records").glob("*.json"))))

    def test_prepare_rejects_unknown_finder_ledger_version(self) -> None:
        self.write_ledger(
            [{
                "title": "Future paper",
                "doi": "10.1000/future.1",
                "journal": "Applied Energy",
                "year": "2027",
                "decision": "include",
                "fulltext_status": "downloaded",
                "fulltext_path": "papers/paper.pdf",
            }],
            schema_version="99.0",
        )
        self.authorize_reader()
        result = self.run_cli(
            "prepare", "--finder-dir", str(self.finder), "--output-dir", str(self.output), expected=2
        )
        self.assertIn("unsupported Finder ledger", result.stderr)

    def test_finder_directory_requires_explicit_reader_handoff(self) -> None:
        self.write_ledger(
            [{
                "title": "Consent-gated paper",
                "doi": "10.1000/consent.1",
                "journal": "Applied Energy",
                "year": "2025",
                "decision": "include",
                "fulltext_status": "downloaded",
                "fulltext_path": "papers/paper.pdf",
            }]
        )
        result = self.run_cli(
            "prepare", "--finder-dir", str(self.finder), "--output-dir", str(self.output), expected=2
        )
        self.assertIn("not authorized for Reader", result.stderr)
        self.assertFalse(self.output.exists())

    def test_missing_pdf_is_blocked_and_fails_final_validation(self) -> None:
        record_path = self.prepare("papers/missing.pdf")
        record = json.loads(record_path.read_text(encoding="utf-8"))
        self.assertEqual("blocked", record["reading_status"])
        self.assertEqual("missing", record["pdf_status"])
        self.run_cli("validate", "--output-dir", str(self.output), expected=1)
        self.assertIn("PDF is `missing`", (self.output / "04-human-check.md").read_text(encoding="utf-8"))

    def test_complete_record_renders_evidence_and_validates(self) -> None:
        record_path = self.prepare()
        record = self.complete_record(record_path)
        first_claim = record["dimensions"]["problem"]["claims"][0]["claim_id"]
        synthesis = {
            "schema_version": "1.0",
            "scope": "Cold-operation heating studies.",
            "comparisons": [
                {
                    "theme": "Heating objective",
                    "statement": "The paper evaluates a defined heating objective.",
                    "supporting_claim_ids": [first_claim],
                    "contradicting_claim_ids": [],
                    "confidence": "high",
                    "notes": "",
                }
            ],
            "gaps": ["Only one paper is available."],
        }
        (self.output / "synthesis.json").write_text(json.dumps(synthesis, indent=2) + "\n", encoding="utf-8")
        self.run_cli("render", "--output-dir", str(self.output))
        self.run_cli("validate", "--output-dir", str(self.output))
        ledger = (self.output / "02-evidence-ledger.csv").read_text(encoding="utf-8")
        self.assertIn(first_claim, ledger)
        self.assertIn("full_text", ledger)
        self.assertIn(first_claim, (self.output / "03-cross-paper-synthesis.md").read_text(encoding="utf-8"))

    def test_metadata_cannot_support_scientific_claim(self) -> None:
        record_path = self.prepare()
        record = self.complete_record(record_path)
        record["dimensions"]["problem"]["claims"][0]["evidence_scope"] = "metadata"
        record_path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        result = self.run_cli("validate", "--output-dir", str(self.output), expected=1)
        self.assertIn("must be abstract or full_text", result.stderr)

    def test_full_text_claim_requires_locator(self) -> None:
        record_path = self.prepare()
        record = self.complete_record(record_path)
        record["dimensions"]["problem"]["claims"][0]["locator"] = {
            "section": "",
            "page": "",
            "figure": "",
            "table": "",
            "supplement": "",
        }
        record_path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        result = self.run_cli("validate", "--output-dir", str(self.output), expected=1)
        self.assertIn("source locator is required", result.stderr)

    def test_validation_rechecks_available_pdf(self) -> None:
        record_path = self.prepare()
        self.complete_record(record_path)
        self.pdf.unlink()
        result = self.run_cli("validate", "--output-dir", str(self.output), expected=1)
        self.assertIn("source PDF is missing or invalid", result.stderr)

    def test_inferred_claim_cannot_have_high_confidence(self) -> None:
        record_path = self.prepare()
        record = self.complete_record(record_path)
        record["dimensions"]["problem"]["claims"][0]["support"] = "inferred"
        record_path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        result = self.run_cli("validate", "--output-dir", str(self.output), expected=1)
        self.assertIn("inferred support cannot have high confidence", result.stderr)

    def test_synthesis_rejects_unknown_claim_id(self) -> None:
        record_path = self.prepare()
        self.complete_record(record_path)
        synthesis = {
            "schema_version": "1.0",
            "scope": "",
            "comparisons": [
                {
                    "theme": "Mismatch",
                    "statement": "Unsupported comparison.",
                    "supporting_claim_ids": ["missing-claim"],
                    "contradicting_claim_ids": [],
                    "confidence": "low",
                    "notes": "",
                }
            ],
            "gaps": [],
        }
        (self.output / "synthesis.json").write_text(json.dumps(synthesis, indent=2) + "\n", encoding="utf-8")
        result = self.run_cli("validate", "--output-dir", str(self.output), expected=1)
        self.assertIn("unknown claim ID missing-claim", result.stderr)


if __name__ == "__main__":
    unittest.main()
