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


if __name__ == "__main__":
    unittest.main()
