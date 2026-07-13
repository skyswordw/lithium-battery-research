from __future__ import annotations

import csv
import importlib.util
import json
import tempfile
import unittest
import urllib.parse
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "finder.py"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
SPEC = importlib.util.spec_from_file_location("finder", SCRIPT)
finder = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
SPEC.loader.exec_module(finder)


class FinderTests(unittest.TestCase):
    def setUp(self):
        self.pool = finder.load_journal_pool(FIXTURES / "journal-pool.csv")

    def test_release_profile_fields_are_preserved(self):
        profile = Path(__file__).resolve().parents[4] / "shared" / "journal-pool.csv"
        pool = finder.load_journal_pool(profile)
        nature_energy = next(row for row in pool if row["journal"] == "Nature Energy")
        self.assertEqual(nature_energy["pool_tier"], "strict")
        self.assertEqual(
            nature_energy["candidate_zone"],
            "2025-cas-major-zone-1-candidate",
        )
        self.assertEqual(nature_energy["warning_list_status"], "clear-through-2025")

    def test_warning_profile_overlay(self):
        pool = finder.apply_warning_profile(self.pool, FIXTURES / "warning-profile.csv")
        warning = next(row for row in pool if row["journal"] == "Former Warning Journal")
        self.assertEqual(warning["warning_list_status"], "listed")
        self.assertEqual(warning["warning_list_match_edition"], "2020")

    def test_year_filter_does_not_override_warning_exclusion(self):
        pool = finder.apply_warning_profile(self.pool, FIXTURES / "warning-profile.csv")
        record = finder.default_record()
        record.update(
            title="Historical warning paper",
            journal="Former Warning Journal",
            publication_date="2019",
            document_type="article",
        )
        finder.apply_pool_policy(record, pool)
        finder.apply_year_range(record, 2024, 2025)
        self.assertEqual(record["reason_code"], "warning-list")

    def test_import_formats_dedupe_and_policy(self):
        records = []
        for name in ("records.csv", "records.ris", "records.bib"):
            records.extend(finder.import_path(FIXTURES / name))
        records = finder.deduplicate(records)
        for record in records:
            finder.apply_pool_policy(record, self.pool)

        self.assertEqual(len(records), 4)
        heating = next(r for r in records if r["doi"] == "10.1234/example.1")
        self.assertEqual(heating["screening_decision"], "include")
        self.assertEqual(heating["pool_tier"], "strict")
        self.assertIn("import:tabular", heating["metadata_source"])
        self.assertIn("import:ris", heating["metadata_source"])
        review = next(r for r in records if r["doi"] == "10.1234/example.2")
        self.assertEqual(review["reason_code"], "non-research-article")
        warning = next(r for r in records if r["doi"] == "10.1234/example.3")
        self.assertEqual(warning["reason_code"], "warning-list")
        no_doi = next(r for r in records if r["title"] == "Cell model without DOI")
        self.assertIn("DOI missing", no_doi["human_check"])

    def test_openalex_search_keeps_result_when_crossref_fails(self):
        openalex = {
            "results": [{
                "id": "https://openalex.org/W1",
                "title": "Low-temperature battery heating",
                "doi": "https://doi.org/10.1234/example.1",
                "type": "article",
                "publication_date": "2025-01-02",
                "authorships": [{"author": {"display_name": "Alice Smith"}}],
                "primary_location": {
                    "source": {"display_name": "Journal of Battery Research", "issn": ["1234-5678"]},
                    "pdf_url": "https://example.test/paper.pdf",
                },
                "best_oa_location": {"pdf_url": "https://example.test/paper.pdf"},
                "open_access": {"is_oa": True},
            }]
        }

        def fake_get(url, headers):
            if "openalex.org" in url:
                return 200, {"content-type": "application/json"}, json.dumps(openalex).encode()
            raise RuntimeError("Crossref unavailable")

        records, errors = finder.search_records("battery heating", 10, self.pool, http_get=fake_get)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["screening_decision"], "include")
        self.assertIn("Crossref check failed", records[0]["source_errors"])
        self.assertEqual(errors[0]["source"], "Crossref")

    def test_crossref_mismatch_is_human_check(self):
        work = {
            "id": "W1", "title": "Original title", "doi": "10.1234/example.1", "type": "article",
            "authorships": [{"author": {"display_name": "Alice Smith"}}],
            "primary_location": {"source": {"display_name": "Journal of Battery Research", "issn": ["1234-5678"]}},
            "open_access": {"is_oa": False},
        }
        record = finder.openalex_record(work)
        finder.merge_crossref(record, {"title": ["Different title"], "container-title": ["Different journal"]})
        self.assertIn("Crossref title differs", record["human_check"])
        self.assertIn("Crossref journal differs", record["human_check"])

    def test_openalex_record_decodes_abstract_keywords_and_concepts(self):
        record = finder.openalex_record({
            "id": "W2",
            "title": "Battery heating",
            "abstract_inverted_index": {"Battery": [0], "heating": [1], "experiment": [2]},
            "keywords": [{"display_name": "Low temperature"}],
            "concepts": [{"display_name": "Lithium-ion battery"}],
            "primary_location": {"source": {"display_name": "Journal of Battery Research"}},
        })
        self.assertEqual("Battery heating experiment", record["abstract"])
        self.assertEqual("Low temperature", record["author_keywords"])
        self.assertEqual("Lithium-ion battery", record["concepts"])

    def test_crossref_correction_status_is_preserved_for_quality_gate(self):
        record = finder.crossref_record({
            "DOI": "10.1234/correction",
            "title": ["Correction: Battery heating experiment"],
            "container-title": ["Journal of Battery Research"],
            "type": "journal-article",
        })
        self.assertEqual("correction", record["publication_status"])
        self.assertIn("Correction", record["quality_alert"])

    def test_crossref_search_fallback_after_openalex_failure(self):
        response = {"message": {"items": [{
            "DOI": "10.1234/fallback", "title": ["Fallback battery paper"],
            "container-title": ["Journal of Battery Research"], "ISSN": ["1234-5678"],
            "type": "journal-article", "author": [{"given": "Alice", "family": "Smith"}],
            "published-online": {"date-parts": [[2025, 2, 3]]},
        }]}}

        def fake_get(url, headers):
            if "openalex.org" in url:
                raise RuntimeError("OpenAlex unavailable")
            return 200, {"content-type": "application/json"}, json.dumps(response).encode()

        records, errors = finder.search_records("battery", 10, self.pool, http_get=fake_get)
        self.assertEqual(records[0]["doi"], "10.1234/fallback")
        self.assertEqual(records[0]["metadata_source"], "Crossref")
        self.assertEqual(errors[0]["source"], "OpenAlex")

    def test_paginated_search_resumes_completed_pages_after_partial_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            checkpoint_root = Path(directory) / "checkpoints"
            first_calls = []

            def first_get(url, headers):
                first_calls.append(url)
                if "openalex.org" in url:
                    page = int(urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["page"][0])
                    if page == 2:
                        raise TimeoutError("page two timeout")
                    payload = {"results": [{
                        "id": "W1", "title": "Battery heating page one", "type": "article",
                        "primary_location": {"source": {"display_name": "Journal of Battery Research", "issn": ["1234-5678"]}},
                    }]}
                else:
                    payload = {"message": {"items": []}}
                return 200, {"content-type": "application/json"}, json.dumps(payload).encode()

            report = finder.SourceRunReport()
            records, errors, _ = finder.search_records_paginated(
                ["battery heating"], limit=2, per_page=1, max_pages=2,
                pool=self.pool, strict_only=False, http_get=first_get,
                checkpoint_root=checkpoint_root, source_report=report,
                from_year=2023, to_year=2026,
            )
            self.assertEqual(1, len(records))
            self.assertTrue(errors)
            self.assertTrue(any(item["availability"] == "partial" for item in report.records() if item["source"] == "OpenAlex"))
            openalex_url = next(url for url in first_calls if "openalex.org" in url)
            self.assertIn("from_publication_date%3A2023-01-01", openalex_url)
            self.assertIn("to_publication_date%3A2026-12-31", openalex_url)

            second_calls = []

            def second_get(url, headers):
                second_calls.append(url)
                if "openalex.org" in url:
                    page = int(urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["page"][0])
                    self.assertEqual(2, page, "page one should have resumed from its checkpoint")
                    payload = {"results": [{
                        "id": "W2", "title": "Battery heating page two", "type": "article",
                        "primary_location": {"source": {"display_name": "Journal of Battery Research", "issn": ["1234-5678"]}},
                    }]}
                else:
                    payload = {"message": {"items": []}}
                return 200, {"content-type": "application/json"}, json.dumps(payload).encode()

            resumed, errors, _ = finder.search_records_paginated(
                ["battery heating"], limit=2, per_page=1, max_pages=2,
                pool=self.pool, strict_only=False, http_get=second_get,
                checkpoint_root=checkpoint_root, source_report=finder.SourceRunReport(),
                from_year=2023, to_year=2026,
            )
            self.assertEqual(2, len(resumed))
            self.assertFalse(errors)
            self.assertEqual(1, sum("openalex.org" in url for url in second_calls))

    def test_download_url_rejects_credentials_and_private_hosts(self):
        with self.assertRaises(ValueError):
            finder.validate_download_url("https://user:secret@example.test/paper.pdf")
        with self.assertRaises(ValueError):
            finder.validate_download_url("http://127.0.0.1/paper.pdf")
        finder.validate_download_url("http://127.0.0.1/paper.pdf", allow_local=True)

    def test_download_valid_pdf_and_queue_closed_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rows = []
            for name, oa, url in (("open", "open", "https://example.test/paper.pdf"), ("closed", "closed", "")):
                row = finder.default_record()
                row.update(record_id=f"paper-{name}", title=f"{name} paper", doi=f"10.1234/{name}", journal="Journal of Battery Research", screening_decision="included", oa_status=oa, pdf_url=url)
                rows.append(row)
            ledger = root / "input.csv"
            finder.write_csv(ledger, finder.LEDGER_FIELDS, rows)
            pdf = b"%PDF-1.7\n10.1234/open\n" + b"x" * 2048

            def fake_get(url, headers):
                return 200, {"content-type": "application/pdf"}, pdf

            output, queue = finder.download_records(ledger, root / "out", http_get=fake_get)
            self.assertEqual(output[0]["full_text_status"], "downloaded-validated")
            self.assertTrue((root / "out" / "papers" / "paper-open.pdf").exists())
            self.assertEqual(output[1]["full_text_status"], "queued-institutional-or-manual")
            self.assertEqual(len(queue), 1)

    def test_invalid_pdf_is_not_saved(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            row = finder.default_record()
            row.update(record_id="paper-bad", title="Bad response", doi="10.1234/bad", journal="Journal of Battery Research", screening_decision="included", oa_status="open", pdf_url="https://example.test/not-pdf")
            ledger = root / "input.csv"
            finder.write_csv(ledger, finder.LEDGER_FIELDS, [row])

            def fake_get(url, headers):
                return 200, {"content-type": "text/html"}, b"x" * 2048

            output, queue = finder.download_records(ledger, root / "out", http_get=fake_get)
            self.assertEqual(output[0]["full_text_status"], "download-failed")
            self.assertEqual(queue[0]["status"], "failed")
            self.assertFalse((root / "out" / "papers" / "paper-bad.pdf").exists())

    def test_validate_detects_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "ledger.csv"
            rows = []
            for record_id in ("one", "two"):
                row = finder.default_record()
                row.update(record_id=record_id, title="Same", doi="10.1234/same", authors="Alice", first_author="Alice", journal="Journal of Battery Research", screening_decision="included")
                rows.append(row)
            finder.write_csv(ledger, finder.LEDGER_FIELDS, rows)
            report = finder.validate_ledger(ledger, self.pool)
            self.assertFalse(report["valid"])
            self.assertTrue(any("duplicate" in issue["issue"] for issue in report["issues"]))

    def test_run_offline_fixture_writes_fixed_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "result"
            status = finder.main([
                "run", "--query", "battery heating", "--offline-fixture", str(FIXTURES / "openalex.json"),
                "--journal-profile", str(FIXTURES / "journal-pool.csv"),
                "--warning-profile", str(FIXTURES / "warning-profile.csv"),
                "--from-year", "2024", "--to-year", "2025", "--skip-download", "--output-dir", str(output),
            ])
            self.assertEqual(status, 0)
            expected = {
                "00-intake.md", "01-search-plan.md", "02-paper-ledger.csv", "03-download-queue.csv",
                "04-human-check.md", "05-tryout-feedback.md", "06-search-manifest.json",
                "07-source-status.json", "08-recall-report.md", "papers",
            }
            self.assertEqual({p.name for p in output.iterdir()}, expected)
            with (output / "02-paper-ledger.csv").open(newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(rows[0]["decision"], "human-review")

    def test_skip_download_queue_omits_excluded_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            included = finder.default_record()
            included.update(
                record_id="paper-included",
                title="Included",
                screening_decision="included",
                oa_status="closed",
            )
            excluded = finder.default_record()
            excluded.update(
                record_id="paper-excluded",
                title="Excluded",
                screening_decision="excluded",
                oa_status="closed",
            )
            finder.write_outputs(output, [included, excluded])
            with (output / "03-download-queue.csv").open(newline="") as handle:
                queue = list(csv.DictReader(handle))
            self.assertEqual([row["record_id"] for row in queue], ["paper-included"])


if __name__ == "__main__":
    unittest.main()
