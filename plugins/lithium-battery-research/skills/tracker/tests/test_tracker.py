from __future__ import annotations

import csv
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType


TRACKER_DIR = Path(__file__).resolve().parents[1]
PLUGIN_DIR = TRACKER_DIR.parents[1]
TRACKER = TRACKER_DIR / "scripts" / "tracker.py"
FINDER = PLUGIN_DIR / "skills" / "finder" / "scripts" / "finder.py"


def load_module(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


FINDER_MODULE = load_module(FINDER, "tracker_test_finder")


class TrackerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.state = self.root / "state"
        self.profile = self.root / "journal-pool.csv"
        self.warnings = self.root / "warning-journals.csv"
        self.profile.write_text(
            "journal,issn,journal_tier,cas_zone_candidate,warning_status,active,topic_tags\n"
            "Joule,2542-4351,strict,2025-cas-major-zone-1-candidate,clear-through-2025,true,battery\n",
            encoding="utf-8",
        )
        self.warnings.write_text("journal,warning_year,warning_level\n", encoding="utf-8")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def record(self, title: str, doi: str, first_author: str = "A. Author", oa_status: str = "closed") -> dict[str, str]:
        record = FINDER_MODULE.default_record()
        record.update(
            title=title,
            doi=doi,
            authors=f"{first_author}; B. Author",
            first_author=first_author,
            journal="Joule",
            journal_issn_eissn="2542-4351",
            publication_date="2026-06-30",
            document_type="article",
            pool_tier="strict",
            candidate_zone="2025-cas-major-zone-1-candidate",
            warning_list_status="clear-through-2025",
            topic_tags="battery",
            screening_decision="included",
            metadata_source="OpenAlex; Crossref",
            oa_status=oa_status,
            full_text_status="not-requested",
        )
        record["record_id"] = FINDER_MODULE.stable_id(record)
        return record

    def ledger(self, name: str, records: list[dict[str, str]]) -> Path:
        path = self.root / name
        FINDER_MODULE.write_ledger(path, records)
        return path

    def run_tracker(
        self,
        ledger: Path,
        output: str,
        as_of: str,
        expect: int = 0,
        extra: list[str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        completed = subprocess.run(
            [
                sys.executable,
                str(TRACKER),
                "run",
                "--current-ledger",
                str(ledger),
                "--state-dir",
                str(self.state),
                "--output-dir",
                str(self.root / output),
                "--journal-profile",
                str(self.profile),
                "--warning-profile",
                str(self.warnings),
                "--as-of",
                as_of,
                *(extra or []),
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(expect, completed.returncode, completed.stderr or completed.stdout)
        return completed

    @staticmethod
    def csv_rows(path: Path) -> list[dict[str, str]]:
        with path.open(encoding="utf-8", newline="") as handle:
            return list(csv.DictReader(handle))

    def test_first_run_and_same_day_rerun_keep_deterministic_state(self) -> None:
        ledger = self.ledger(
            "initial.csv",
            [
                self.record("DOI paper", "10.1000/doi-paper"),
                self.record("No DOI battery paper", "", "C. Author"),
            ],
        )
        self.run_tracker(ledger, "run-1", "2026-07-01")
        self.assertEqual(2, len(self.csv_rows(self.root / "run-1" / "01-new-papers.csv")))
        first_state = (self.state / "tracker-state.json").read_bytes()
        first_ledger = (self.state / "paper-ledger.csv").read_bytes()

        self.run_tracker(ledger, "run-1-repeat", "2026-07-01")
        self.assertEqual(0, len(self.csv_rows(self.root / "run-1-repeat" / "01-new-papers.csv")))
        self.assertEqual(first_state, (self.state / "tracker-state.json").read_bytes())
        self.assertEqual(first_ledger, (self.state / "paper-ledger.csv").read_bytes())

    def test_run_identity_includes_finder_options(self) -> None:
        ledger = self.ledger("initial.csv", [self.record("Tracked paper", "10.1000/tracked")])
        self.run_tracker(ledger, "run-1", "2026-07-01")
        self.run_tracker(ledger, "run-2", "2026-07-01", extra=["--strict-only"])
        state = json.loads((self.state / "tracker-state.json").read_text(encoding="utf-8"))
        self.assertEqual(2, len(state["runs"]))
        self.assertEqual(
            [False, True],
            [run["finder_options"]["strict_only"] for run in state["runs"]],
        )

    def test_deduplicates_against_prior_by_doi_then_title_and_author(self) -> None:
        first = self.ledger(
            "first.csv",
            [
                self.record("Existing DOI paper", "10.1000/existing"),
                self.record("A Battery Paper Without DOI", "", "C. Author"),
            ],
        )
        self.run_tracker(first, "run-1", "2026-07-01")
        second = self.ledger(
            "second.csv",
            [
                self.record("Existing DOI paper", "https://doi.org/10.1000/existing"),
                self.record("A battery paper without DOI!", "", "C Author"),
                self.record("Brand new paper", "10.1000/new"),
            ],
        )
        self.run_tracker(second, "run-2", "2026-07-08")
        self.assertEqual(3, len(self.csv_rows(self.state / "paper-ledger.csv")))
        new_rows = self.csv_rows(self.root / "run-2" / "01-new-papers.csv")
        self.assertEqual(["10.1000/new"], [row["doi"] for row in new_rows])

    def test_reports_material_metadata_update(self) -> None:
        first = self.ledger("first.csv", [self.record("Original battery title", "10.1000/change")])
        self.run_tracker(first, "run-1", "2026-07-01")
        changed = self.record("Revised battery title", "10.1000/change", oa_status="open-no-pdf")
        second = self.ledger("second.csv", [changed])
        self.run_tracker(second, "run-2", "2026-07-08")
        updated = self.csv_rows(self.root / "run-2" / "02-updated-papers.csv")
        self.assertEqual(1, len(updated))
        self.assertEqual("Revised battery title", updated[0]["title"])
        weekly = (self.root / "run-2" / "03-weekly-report.md").read_text(encoding="utf-8")
        self.assertIn("Updated papers: 1", weekly)

    def test_delta_outputs_omit_excluded_records_but_state_keeps_them(self) -> None:
        included = self.record("Included paper", "10.1000/included")
        excluded = self.record("Excluded review", "10.1000/excluded")
        excluded.update(
            screening_decision="excluded",
            reason_code="non-research-article",
            screening_reason="Excluded document type: review",
            document_type="review",
        )
        ledger = self.ledger("screened.csv", [included, excluded])
        self.run_tracker(ledger, "run", "2026-07-01")
        self.assertEqual(2, len(self.csv_rows(self.state / "paper-ledger.csv")))
        new_rows = self.csv_rows(self.root / "run" / "01-new-papers.csv")
        self.assertEqual(["10.1000/included"], [row["doi"] for row in new_rows])
        weekly = (self.root / "run" / "03-weekly-report.md").read_text(encoding="utf-8")
        self.assertNotIn("Excluded review", weekly)

    def test_partial_finder_failure_keeps_records_and_status(self) -> None:
        fixture = self.root / "fixture.json"
        fixture.write_text(
            json.dumps(
                {
                    "openalex": {
                        "records": [
                            {
                                "id": "https://openalex.org/W1",
                                "title": "Tracked public paper",
                                "doi": "https://doi.org/10.1000/public",
                                "type": "article",
                                "publication_date": "2026-07-01",
                                "authorships": [{"author": {"display_name": "A. Author"}}],
                                "primary_location": {"source": {"display_name": "Joule", "issn": ["2542-4351"]}},
                            }
                        ]
                    },
                    "crossref": {"error": {"message": "rate limited"}},
                }
            ),
            encoding="utf-8",
        )
        output = self.root / "public-run"
        completed = subprocess.run(
            [
                sys.executable,
                str(TRACKER),
                "run",
                "--offline-fixture",
                str(fixture),
                "--state-dir",
                str(self.state),
                "--output-dir",
                str(output),
                "--journal-profile",
                str(self.profile),
                "--warning-profile",
                str(self.warnings),
                "--as-of",
                "2026-07-08",
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(0, completed.returncode, completed.stderr or completed.stdout)
        status = json.loads((output / "05-source-status.json").read_text(encoding="utf-8"))
        self.assertEqual("partial", status["overall_status"])
        self.assertEqual(1, len(self.csv_rows(self.state / "paper-ledger.csv")))
        self.assertIn("rate limited", (output / "03-weekly-report.md").read_text(encoding="utf-8"))

    def test_total_finder_failure_preserves_prior_ledger(self) -> None:
        first = self.ledger("first.csv", [self.record("Prior paper", "10.1000/prior")])
        self.run_tracker(first, "run-1", "2026-07-01")
        malformed = self.root / "malformed.json"
        malformed.write_text("{not json", encoding="utf-8")
        output = self.root / "failed-run"
        completed = subprocess.run(
            [
                sys.executable,
                str(TRACKER),
                "run",
                "--offline-fixture",
                str(malformed),
                "--state-dir",
                str(self.state),
                "--output-dir",
                str(output),
                "--journal-profile",
                str(self.profile),
                "--warning-profile",
                str(self.warnings),
                "--as-of",
                "2026-07-08",
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(1, completed.returncode)
        self.assertEqual(1, len(self.csv_rows(self.state / "paper-ledger.csv")))
        status = json.loads((output / "05-source-status.json").read_text(encoding="utf-8"))
        self.assertEqual("failed", status["overall_status"])

    def test_validate_accepts_complete_state_and_outputs(self) -> None:
        ledger = self.ledger("initial.csv", [self.record("Validation paper", "10.1000/valid")])
        self.run_tracker(ledger, "run", "2026-07-01")
        completed = subprocess.run(
            [
                sys.executable,
                str(TRACKER),
                "validate",
                "--state-dir",
                str(self.state),
                "--output-dir",
                str(self.root / "run"),
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
        self.assertTrue(json.loads(completed.stdout)["valid"])


if __name__ == "__main__":
    unittest.main()
