from __future__ import annotations

import csv
import importlib.util
import json
import subprocess
import tempfile
import unittest
from pathlib import Path


SKILL = Path(__file__).resolve().parents[2]
SCRIPT = SKILL / "scripts" / "finder_adapter.py"
SPEC = importlib.util.spec_from_file_location("finder_adapter", SCRIPT)
adapter = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
SPEC.loader.exec_module(adapter)


class FinderAdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.ledger = self.root / "02-paper-ledger.csv"
        self.out = self.root / "downloads"

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write_ledger(self) -> None:
        with self.ledger.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=("record_id", "doi", "title", "decision"),
            )
            writer.writeheader()
            writer.writerows(
                [
                    {
                        "record_id": "ieee-paper",
                        "doi": "10.1109/TTE.2020.3028475",
                        "title": "Low-Temperature Separating Lithium-Ion Battery Interfacial Polarization",
                        "decision": "include",
                    },
                    {
                        "record_id": "title-only",
                        "doi": "",
                        "title": "A title-only battery paper",
                        "decision": "include",
                    },
                    {
                        "record_id": "excluded",
                        "doi": "10.1000/excluded",
                        "title": "Excluded review",
                        "decision": "exclude",
                    },
                ]
            )

    def test_reads_only_finder_includes(self) -> None:
        self.write_ledger()
        rows = adapter.read_finder_includes(self.ledger)
        self.assertEqual(["ieee-paper", "title-only"], [row["record_id"] for row in rows])

    def test_maps_upstream_doi_and_title_results_without_pdf_revalidation(self) -> None:
        self.write_ledger()
        records = adapter.read_finder_includes(self.ledger)
        calls = []

        def runner(command, **_kwargs):
            calls.append(command)
            if "--dois" in command:
                payload = {
                    "results": [{
                        "doi": "10.1109/TTE.2020.3028475",
                        "status": "downloaded",
                        "file": str(self.out / "PDFs" / "ieee.pdf"),
                    }]
                }
            else:
                payload = {"results": [{"title": records[1]["title"], "status": "no_authorized_pdf_found"}]}
            return subprocess.CompletedProcess(command, 0, json.dumps(payload), "")

        rows = adapter.run_downloads(
            records,
            output_dir=self.out,
            node="node",
            downloader_script=SKILL / "scripts" / "batch_download.mjs",
            proxy="http://127.0.0.1:3456",
            open_access=True,
            include_si=False,
            batch_size=20,
            experimental_cdp=True,
            runner=runner,
        )
        self.assertEqual(
            [
                {
                    "record_id": "ieee-paper",
                    "doi": "10.1109/tte.2020.3028475",
                    "file_path": "PDFs/ieee.pdf",
                    "status": "downloaded",
                },
                {
                    "record_id": "title-only",
                    "doi": "",
                    "file_path": "",
                    "status": "no_authorized_pdf_found",
                },
            ],
            rows,
        )
        self.assertEqual(2, len(calls))
        self.assertTrue(all("--experimental-cdp" in command for command in calls))

    def test_missing_browser_is_written_as_normal_upstream_failure(self) -> None:
        self.write_ledger()
        records = adapter.read_finder_includes(self.ledger)[:1]

        def missing(_command, **_kwargs):
            return subprocess.CompletedProcess([], 1, "", "CDP proxy not reachable")

        rows = adapter.run_downloads(
            records,
            output_dir=self.out,
            node="node",
            downloader_script=SKILL / "scripts" / "batch_download.mjs",
            proxy="http://127.0.0.1:3456",
            open_access=False,
            include_si=False,
            batch_size=20,
            runner=missing,
        )
        self.assertEqual("failed_after_retry", rows[0]["status"])
        self.assertEqual("", rows[0]["file_path"])

    def test_default_batch_size_and_derived_process_budget_are_bounded(self) -> None:
        parser = adapter.build_parser()
        args = parser.parse_args(["--ledger", str(self.ledger), "--out", str(self.out)])
        self.assertEqual(5, args.batch_size)
        self.assertIsNone(args.batch_timeout_seconds)
        self.assertEqual(180, adapter.invocation_timeout(1))
        self.assertEqual(780, adapter.invocation_timeout(5))
        self.assertEqual(90, adapter.invocation_timeout(5, configured_seconds=90))

    def test_cli_requires_explicit_experimental_cdp_gate(self) -> None:
        self.assertEqual(
            2,
            adapter.main(["--ledger", str(self.ledger), "--out", str(self.out)]),
        )
        self.assertFalse(self.out.exists())

    def test_manual_handoff_statuses_are_reportable_by_record_id(self) -> None:
        rows = [
            {"record_id": "ieee-paper", "status": "available_not_downloaded"},
            {"record_id": "elsevier-paper", "status": "sciencedirect_robot_check"},
            {"record_id": "oa-paper", "status": "downloaded"},
        ]
        self.assertEqual(
            ["ieee-paper", "elsevier-paper"],
            adapter.manual_handoff_record_ids(rows),
        )


if __name__ == "__main__":
    unittest.main()
