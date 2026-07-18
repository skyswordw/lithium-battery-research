from __future__ import annotations

import csv
import hashlib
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

    def test_task_and_source_format_route_into_new_workspace(self) -> None:
        self.run_cli(
            "prepare",
            "--pdf",
            str(self.pdf),
            "--task",
            "combined",
            "--source-format",
            "scanned-pdf",
            "--output-dir",
            str(self.output),
        )
        record_path = next((self.output / "records").glob("*.json"))
        record = json.loads(record_path.read_text(encoding="utf-8"))
        self.assertEqual("1.1", record["schema_version"])
        self.assertEqual("combined", record["reading_task"])
        self.assertEqual("scanned-pdf", record["source_format"])
        manifest = (SKILL_DIR / "manifest.yaml").read_text(encoding="utf-8")
        for value in ("structured", "bilingual", "combined", "comparison"):
            self.assertIn(f"{value}:", manifest)
        for value in ("pdf-text", "scanned-pdf", "html", "doi-arxiv", "pasted-text"):
            self.assertIn(f"{value}:", manifest)

    def test_pinned_upstream_hash_manifest(self) -> None:
        root = (
            SKILL_DIR
            / "references"
            / "upstream"
            / "nature-skills-3f03388dc4c183ec0acc92176fcbf3f9b504041e"
        )
        entries = []
        for line in (root / "HASHES.sha256").read_text(encoding="utf-8").splitlines():
            expected, relative = line.split("  ", 1)
            entries.append((expected, relative))
        self.assertEqual(15, len(entries))
        for expected, relative in entries:
            actual = hashlib.sha256((root / relative).read_bytes()).hexdigest()
            self.assertEqual(expected, actual, relative)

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

    def add_source_map(self, record: dict) -> None:
        record["source_map"] = {
            "blocks": [
                {
                    "id": "S001",
                    "page": 1,
                    "type": "paragraph",
                    "order": 1,
                    "original_text": "Heating reached the target in 120 s.",
                    "translation": "加热在 120 s 内达到目标。",
                    "confidence": "high",
                    "refs": ["F001"],
                    "insert_after": "",
                },
                {
                    "id": "C001",
                    "page": 1,
                    "type": "caption",
                    "order": 2,
                    "original_text": "Temperature response.",
                    "translation": "温度响应。",
                    "confidence": "high",
                    "refs": ["F001"],
                    "insert_after": "S001",
                },
            ],
            "pages": [{"page": 1, "block_ids": ["S001", "C001", "F001"]}],
            "figures": [
                {
                    "id": "F001",
                    "page": 1,
                    "caption_id": "C001",
                    "image_path": "../assets/figure-1.png",
                    "placed_after": "S001",
                    "alt_text": "Temperature response",
                }
            ],
            "tables": [],
            "glossary": [
                {"term": "heating rate", "translation": "加热速率", "note": "canonical"}
            ],
        }

    def test_v1_1_domain_values_and_source_map_anchors_validate(self) -> None:
        record_path = self.prepare()
        record = json.loads(record_path.read_text(encoding="utf-8"))
        self.add_source_map(record)
        record["test_conditions"] = [
            {"value": "-20", "unit": "degC", "status": "reported", "source_ids": ["S001"]}
        ]
        record_path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        self.run_cli("validate", "--output-dir", str(self.output), "--allow-incomplete")

        record["test_conditions"][0]["source_ids"] = ["S999"]
        record_path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        result = self.run_cli(
            "validate", "--output-dir", str(self.output), "--allow-incomplete", expected=1
        )
        self.assertIn("unknown source ID S999", result.stderr)
        record["test_conditions"][0]["source_ids"] = ["S001"]
        record["test_conditions"][0]["status"] = "estimated"
        record_path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        result = self.run_cli(
            "validate", "--output-dir", str(self.output), "--allow-incomplete", expected=1
        )
        self.assertIn("invalid status 'estimated'", result.stderr)

    def test_source_map_rejects_duplicate_and_malformed_anchors(self) -> None:
        record_path = self.prepare()
        record = json.loads(record_path.read_text(encoding="utf-8"))
        self.add_source_map(record)
        duplicate = dict(record["source_map"]["blocks"][0])
        duplicate["id"] = "S001"
        duplicate["order"] = 3
        record["source_map"]["blocks"].append(duplicate)
        record["source_map"]["figures"][0]["placed_after"] = "bad-anchor"
        record_path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        result = self.run_cli(
            "validate", "--output-dir", str(self.output), "--allow-incomplete", expected=1
        )
        self.assertIn("block IDs must be unique", result.stderr)
        self.assertIn("placed_after must be an S/C/F/T block ID", result.stderr)

    def test_derived_domain_value_requires_formula(self) -> None:
        record_path = self.prepare()
        record = json.loads(record_path.read_text(encoding="utf-8"))
        self.add_source_map(record)
        record["outcomes"] = [
            {"value": "0.5", "unit": "degC/s", "status": "derived", "source_ids": ["S001"]}
        ]
        record_path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        result = self.run_cli(
            "validate", "--output-dir", str(self.output), "--allow-incomplete", expected=1
        )
        self.assertIn("derived values require formula", result.stderr)
        record["outcomes"][0]["formula"] = "60 degC / 120 s"
        record_path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        self.run_cli("validate", "--output-dir", str(self.output), "--allow-incomplete")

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
        self.assertEqual("1.1", record["schema_version"])
        self.assertTrue((self.output / "index.md").is_file())
        self.assertEqual(list(DIMENSIONS), list(record["dimensions"]))
        self.run_cli("validate", "--output-dir", str(self.output), "--allow-incomplete")

    def test_schema_1_0_record_and_synthesis_remain_readable(self) -> None:
        record_path = self.prepare()
        record = json.loads(record_path.read_text(encoding="utf-8"))
        record["schema_version"] = "1.0"
        for field in (
            "reading_task",
            "source_format",
            "source_map",
            "battery_context",
            "system_context",
            "test_conditions",
            "intervention",
            "model_validation",
            "outcomes",
            "evidence_maturity",
        ):
            record.pop(field)
        record_path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        (self.output / "synthesis.json").write_text(
            json.dumps({"schema_version": "1.0", "scope": "", "comparisons": [], "gaps": []}) + "\n",
            encoding="utf-8",
        )
        self.run_cli("render", "--output-dir", str(self.output))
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
        synthesis_md = (self.output / "03-cross-paper-synthesis.md").read_text(encoding="utf-8")
        self.assertNotIn(first_claim, synthesis_md)
        self.assertIn("Low-temperature battery heating（section=problem; page=1）", synthesis_md)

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

    def test_incompatible_comparison_cannot_be_ranked(self) -> None:
        record_path = self.prepare()
        record = self.complete_record(record_path)
        first_claim = record["dimensions"]["problem"]["claims"][0]["claim_id"]
        synthesis = {
            "schema_version": "1.1",
            "scope": "Heating studies under different ambient conditions.",
            "comparisons": [
                {
                    "theme": "Heating rate",
                    "statement": "The reported rates use incompatible temperature protocols.",
                    "supporting_claim_ids": [first_claim],
                    "contradicting_claim_ids": [],
                    "confidence": "high",
                    "comparability": "not-comparable",
                    "incompatible_conditions": ["ambient temperature"],
                    "ranking": ["Paper A", "Paper B"],
                }
            ],
            "gaps": [],
        }
        (self.output / "synthesis.json").write_text(
            json.dumps(synthesis, indent=2) + "\n", encoding="utf-8"
        )
        result = self.run_cli("validate", "--output-dir", str(self.output), expected=1)
        self.assertIn("must not be ranked", result.stderr)
        synthesis["comparisons"][0]["ranking"] = []
        (self.output / "synthesis.json").write_text(
            json.dumps(synthesis, indent=2) + "\n", encoding="utf-8"
        )
        self.run_cli("render", "--output-dir", str(self.output))
        self.run_cli("validate", "--output-dir", str(self.output))
        rendered = (self.output / "03-cross-paper-synthesis.md").read_text(encoding="utf-8")
        self.assertIn("排序：因条件不完全可比而不作排序", rendered)

    def test_combined_display_is_researcher_facing_and_bilingual(self) -> None:
        self.run_cli(
            "prepare",
            "--pdf",
            str(self.pdf),
            "--task",
            "combined",
            "--output-dir",
            str(self.output),
        )
        record_path = next((self.output / "records").glob("*.json"))
        record = json.loads(record_path.read_text(encoding="utf-8"))
        self.add_source_map(record)
        for name in DIMENSIONS:
            record["dimensions"][name]["summary"] = f"Summary for {name}."
        record["dimensions"]["delta"]["claims"] = [
            {
                "claim_id": f"{record['paper_id']}-delta-01",
                "statement": "Heating reached the target in 120 s.",
                "evidence_scope": "full_text",
                "support": "direct",
                "locator": {},
                "source_ids": ["S001"],
                "excerpt": "",
                "confidence": "high",
                "notes": "",
            }
        ]
        record["outcomes"] = [
            {"value": "120", "unit": "s", "status": "reported", "source_ids": ["S001"]}
        ]
        record_path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        self.run_cli("render", "--output-dir", str(self.output))

        index = (self.output / "index.md").read_text(encoding="utf-8")
        paper = (self.output / "papers" / f"{record['paper_id']}.md").read_text(encoding="utf-8")
        self.assertNotIn("02-evidence-ledger.csv", index)
        self.assertNotIn("Paper ID", index)
        self.assertNotIn(record["dimensions"]["delta"]["claims"][0]["claim_id"], index)
        headings = [
            "## 结论",
            "## 适用边界",
            "## 研究对象与工况",
            "## 方法或模型",
            "## 定量结果",
            "## 证据强度",
            "## 研究意义",
            "## 原文定位",
            "## 未报告与待确认项",
        ]
        self.assertEqual(sorted(paper.index(value) for value in headings), [paper.index(value) for value in headings])
        self.assertIn("**Original:** Heating reached the target in 120 s.", paper)
        self.assertIn("**中文:** 加热在 120 s 内达到目标。", paper)
        self.assertIn("**Original caption:** Temperature response.", paper)
        self.assertIn("**中文图注:** 温度响应。", paper)
        self.assertLess(paper.index('**Source:** p.1 S001'), paper.index("### 图: Temperature response"))


if __name__ == "__main__":
    unittest.main()
