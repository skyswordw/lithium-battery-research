from __future__ import annotations

import argparse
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

    def test_protocol_12_run_never_auto_downloads_full_text(self):
        draft = finder.search_protocol.normalize_intake(
            {
                "mode": "quick",
                "research_question": "low-temperature lithium-ion battery pack internal heating",
                "battery_chemistries": ["lithium-ion"],
                "system_levels": ["pack"],
                "operating_conditions": ["low temperature"],
                "interventions": ["internal heating"],
                "outcomes": ["heating rate"],
                "evidence_types": ["experimental validation"],
                "study_designs": ["experimental research"],
                "exclusion_criteria": ["material modification only"],
                "concept_groups": {
                    "required": [
                        {"name": "battery", "terms": ["lithium-ion battery"]},
                        {"name": "heating", "terms": ["internal heating"]},
                    ],
                    "optional": [],
                    "exclude": [],
                },
            }
        )
        confirmed = finder.search_protocol.confirm_protocol(draft, choice="resolved")
        args = argparse.Namespace(
            skip_download=False,
            journal_profile=None,
            warning_profile=None,
            offline_fixture=None,
            mailto=None,
            review_html=None,
            min_pdf_bytes=1024,
        )
        finder._configure_protocol_run(args, confirmed)
        self.assertTrue(args.skip_download)

    def test_warning_profile_overlay(self):
        pool = finder.apply_warning_profile(self.pool, FIXTURES / "warning-profile.csv")
        warning = next(row for row in pool if row["journal"] == "Former Warning Journal")
        self.assertEqual(warning["warning_list_status"], "listed")
        self.assertEqual(warning["warning_list_match_edition"], "2020")

    def test_core_top_title_issn_conflict_requires_human_review(self):
        profile = Path(__file__).resolve().parents[4] / "shared" / "journal-pool.csv"
        pool = finder.load_journal_pool(profile)
        record = finder.default_record()
        record.update(
            title="Conflicting journal identity",
            journal="Nature Energy",
            journal_issn_eissn="2542-4351",
            document_type="article",
        )

        finder.apply_pool_policy(record, pool, strict_only=True)

        self.assertEqual("human-review", record["screening_decision"])
        self.assertEqual("journal-title-issn-conflict", record["reason_code"])
        self.assertIn("journal title and ISSN", record["human_check"])

    def test_warning_match_remains_a_hard_gate_during_identity_conflict(self):
        pool = finder.apply_warning_profile(self.pool, FIXTURES / "warning-profile.csv")
        record = finder.default_record()
        record.update(
            title="Conflicting warning identity",
            journal="Former Warning Journal",
            journal_issn_eissn="1234-5678",
            document_type="article",
        )

        finder.apply_pool_policy(record, pool)

        self.assertEqual("exclude", record["screening_decision"])
        self.assertEqual("warning-list", record["reason_code"])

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

    def test_adjacent_strategy_is_excluded_only_without_active_heating(self):
        protocol = finder.search_protocol.normalize_intake(
            {
                "research_question": "low-temperature lithium-ion battery heating",
                "compatibility_mode": "legacy-low-temperature",
            }
        )
        charging = finder.default_record()
        charging.update(
            title="Low-temperature charging strategy for lithium-ion battery",
            abstract="A charging protocol is evaluated under low temperature.",
            screening_decision="include",
        )
        result = finder.apply_protocol_topic_policy(charging, protocol)
        self.assertEqual("exclude", result["screening_decision"])
        self.assertEqual("adjacent-strategy-only", result["reason_code"])

        heating = finder.default_record()
        heating.update(
            title="Internal heating for low-temperature lithium-ion battery charging",
            abstract="Internal heating supports a charging strategy under low temperature.",
            screening_decision="include",
        )
        result = finder.apply_protocol_topic_policy(heating, protocol)
        self.assertNotEqual("adjacent-strategy-only", result["reason_code"])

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

    def test_paginated_crossref_fallback_counts_unique_additions(self):
        response = {"message": {"items": [{
            "DOI": "10.1234/fallback-count", "title": ["Fallback battery heating"],
            "container-title": ["Journal of Battery Research"], "ISSN": ["1234-5678"],
            "type": "journal-article", "author": [{"given": "Alice", "family": "Smith"}],
            "published-online": {"date-parts": [[2025, 1, 1]]},
        }]}}

        def fake_get(url, headers):
            if "openalex.org" in url:
                raise RuntimeError("OpenAlex unavailable")
            return 200, {"content-type": "application/json"}, json.dumps(response).encode()

        with tempfile.TemporaryDirectory() as directory:
            report = finder.SourceRunReport()
            records, errors, _ = finder.search_records_paginated(
                ["battery heating"], limit=1, per_page=1, max_pages=1,
                pool=self.pool, strict_only=False, http_get=fake_get,
                checkpoint_root=Path(directory), source_report=report,
            )
        self.assertEqual(1, len(records))
        self.assertTrue(errors)
        crossref = next(item for item in report.records() if item["source"] == "Crossref")
        self.assertEqual(1, crossref["unique_additions"])
        self.assertTrue(crossref["fallback_used"])

    def test_crossref_metadata_verification_is_not_an_independent_discovery(self):
        openalex = {"results": [{
            "id": "https://openalex.org/W-verification",
            "title": "Verified battery heating article",
            "doi": "https://doi.org/10.1234/verification-only",
            "type": "article",
            "primary_location": {
                "source": {
                    "display_name": "Journal of Battery Research",
                    "issn": ["1234-5678"],
                }
            },
        }]}
        crossref = {"message": {
            "DOI": "10.1234/verification-only",
            "title": ["Verified battery heating article"],
            "container-title": ["Journal of Battery Research"],
            "ISSN": ["1234-5678"],
            "type": "journal-article",
        }}

        def fake_get(url, headers):
            payload = openalex if "openalex.org" in url else crossref
            return 200, {"content-type": "application/json"}, json.dumps(payload).encode()

        with tempfile.TemporaryDirectory() as directory:
            report = finder.SourceRunReport()
            records, errors, _ = finder.search_records_paginated(
                ["battery heating"],
                limit=1,
                per_page=1,
                max_pages=1,
                pool=self.pool,
                strict_only=False,
                http_get=fake_get,
                checkpoint_root=Path(directory),
                source_report=report,
            )
        self.assertEqual(1, len(records))
        self.assertFalse(errors)
        status = next(item for item in report.records() if item["source"] == "Crossref")
        self.assertEqual(1, status["hits"])
        self.assertEqual(0, status["unique_additions"])
        self.assertFalse(status["fallback_used"])

    def test_crossref_metadata_verification_respects_unique_doi_cap(self):
        openalex = {
            "results": [
                {
                    "id": f"https://openalex.org/W{index}",
                    "title": f"Battery heating article {index}",
                    "doi": f"https://doi.org/10.1234/capped-{index}",
                    "type": "article",
                    "primary_location": {
                        "source": {
                            "display_name": "Journal of Battery Research",
                            "issn": ["1234-5678"],
                        }
                    },
                }
                for index in range(4)
            ]
        }
        crossref_calls = []

        def fake_get(url, headers):
            if "openalex.org" in url:
                payload = openalex
            else:
                crossref_calls.append(url)
                doi = urllib.parse.unquote(url.rsplit("/", 1)[-1])
                payload = {
                    "message": {
                        "DOI": doi,
                        "title": [f"Verified {doi}"],
                        "container-title": ["Journal of Battery Research"],
                        "ISSN": ["1234-5678"],
                        "type": "journal-article",
                    }
                }
            return (
                200,
                {"content-type": "application/json"},
                json.dumps(payload).encode(),
            )

        with tempfile.TemporaryDirectory() as directory:
            report = finder.SourceRunReport()
            records, errors, _ = finder.search_records_paginated(
                ["battery heating"],
                limit=4,
                per_page=4,
                max_pages=1,
                pool=self.pool,
                strict_only=False,
                http_get=fake_get,
                checkpoint_root=Path(directory),
                source_report=report,
                crossref_verification_limit=2,
            )

        self.assertEqual(4, len(records))
        self.assertFalse(errors)
        self.assertEqual(2, len(crossref_calls))
        status = next(
            item for item in report.records() if item["source"] == "Crossref"
        )
        self.assertEqual(2, status["hits"])
        self.assertEqual(0, status["unique_additions"])

    def test_source_runtime_policy_limits_preflight_to_enabled_always_sources(self):
        protocol = {
            "protocol_version": finder.search_protocol.PROTOCOL_VERSION,
            "source_roles": [
                {
                    "source": "OpenAlex",
                    "role": "discovery",
                    "availability_hint": "enabled",
                    "activation": "always",
                },
                {
                    "source": "Crossref",
                    "role": "metadata-verification",
                    "availability_hint": "not-configured",
                    "activation": "always",
                },
                {
                    "source": "Crossref",
                    "role": "fallback-discovery",
                    "availability_hint": "enabled",
                    "activation": "on-discovery-failure",
                },
                {
                    "source": "Semantic Scholar",
                    "role": "discovery",
                    "availability_hint": "skipped",
                    "activation": "when-requested",
                },
            ],
        }
        policy = finder._runtime_source_policy(protocol)
        endpoints = finder._preflight_endpoints_for_policy(policy)
        calls = []

        class FakeHttp:
            def get(self, url, headers):
                calls.append(url)
                return 200, {"content-type": "application/json"}, json.dumps({"results": []}).encode()

        finder.preflight_sources(http=FakeHttp(), endpoints=endpoints)

        self.assertTrue(policy["openalex_discovery"])
        self.assertFalse(policy["crossref_verification"])
        self.assertTrue(policy["crossref_fallback"])
        self.assertFalse(policy["semantic_scholar"])
        self.assertEqual(1, len(calls))
        self.assertIn("openalex.org", calls[0])

    def test_quick_crossref_fallback_is_dormant_until_openalex_failure(self):
        draft = finder.search_protocol.normalize_intake(
            {
                "mode": "quick",
                "research_question": "lithium-ion battery thermal management",
            }
        )
        fallback = next(
            item
            for item in draft["source_roles"]
            if item["source"] == "Crossref"
            and item["role"] == "fallback-discovery"
        )
        self.assertEqual("skipped", fallback["availability_hint"])
        self.assertEqual("on-discovery-failure", fallback["activation"])

        policy = finder._runtime_source_policy(draft)

        self.assertTrue(policy["crossref_fallback"])

    def test_paginated_search_does_not_call_disabled_sources(self):
        calls = []

        def fake_get(url, headers):
            calls.append(url)
            raise AssertionError(f"disabled source was requested: {url}")

        with tempfile.TemporaryDirectory() as directory:
            report = finder.SourceRunReport()
            records, errors, _ = finder.search_records_paginated(
                ["battery heating"],
                limit=1,
                per_page=1,
                max_pages=1,
                pool=self.pool,
                strict_only=False,
                http_get=fake_get,
                checkpoint_root=Path(directory),
                source_report=report,
                use_openalex=False,
                use_crossref_verification=False,
                use_crossref_fallback=False,
                use_semantic_scholar=False,
                fallback_on_empty_discovery=False,
            )

        self.assertEqual([], records)
        self.assertEqual([], errors)
        self.assertEqual([], calls)
        crossref = next(
            item for item in report.records() if item["source"] == "Crossref"
        )
        self.assertEqual("not-configured", crossref["status"])

    def test_crossref_fallback_does_not_run_after_successful_zero_result(self):
        calls = []

        def fake_get(url, headers):
            calls.append(url)
            if "openalex.org" in url:
                return 200, {"content-type": "application/json"}, b'{"results": []}'
            raise AssertionError(f"zero results must not activate Crossref fallback: {url}")

        with tempfile.TemporaryDirectory() as directory:
            records, errors, _ = finder.search_records_paginated(
                ["battery heating"],
                limit=1,
                per_page=1,
                max_pages=1,
                pool=self.pool,
                strict_only=False,
                http_get=fake_get,
                checkpoint_root=Path(directory),
                source_report=finder.SourceRunReport(),
                use_openalex=True,
                use_crossref_verification=False,
                use_crossref_fallback=True,
                use_semantic_scholar=False,
                fallback_on_empty_discovery=False,
            )

        self.assertEqual([], records)
        self.assertEqual([], errors)
        self.assertEqual(1, len(calls))
        self.assertIn("openalex.org", calls[0])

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

    def test_target_doi_in_wrong_pdf_references_is_not_saved(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            row = finder.default_record()
            row.update(
                record_id="paper-wrong",
                title="Target battery heating experiment",
                doi="10.1234/target",
                journal="Journal of Battery Research",
                screening_decision="included",
                oa_status="open",
                pdf_url="https://example.test/wrong.pdf",
            )
            ledger = root / "input.csv"
            finder.write_csv(ledger, finder.LEDGER_FIELDS, [row])
            wrong = (
                b"%PDF-1.7\n10.9999/unrelated\nUnrelated thermal management paper\n"
                + b"x" * 2048
                + b"\nReferences\nhttps://doi.org/10.1234/target\n"
            )

            def fake_get(url, headers):
                return 200, {"content-type": "application/pdf"}, wrong

            output, queue = finder.download_records(
                ledger, root / "out", http_get=fake_get
            )
            self.assertEqual("download-failed", output[0]["full_text_status"])
            self.assertEqual("failed", queue[0]["status"])
            self.assertFalse((root / "out" / "papers" / "paper-wrong.pdf").exists())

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

    def test_completion_summary_does_not_describe_source_failure_as_limit_reached(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            finder.write_researcher_completion_summary(
                output,
                records=[],
                source_entries=[
                    {
                        "source": "OpenAlex",
                        "status": "failed",
                        "role": "discovery",
                        "hits": 0,
                        "unique_additions": 0,
                    }
                ],
                protocol_document={
                    "source_strategy": "quick",
                    "coverage_claim": "快速摸底，不代表系统查全",
                    "journal_scope": {"candidate_label": "宽范围检索"},
                },
                completion={"state": "failed"},
                errors=[{"source": "OpenAlex", "error": "temporary failure"}],
            )

            summary = (output / "05-tryout-feedback.md").read_text(encoding="utf-8")

        self.assertIn("来源失败不代表检索结果为零", summary)
        self.assertNotIn("已达到已确认的快速检索", summary)

    def test_run_offline_fixture_writes_fixed_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "result"
            status = finder.main([
                "run", "--query", "battery heating", "--confirm-scope", "--offline-fixture", str(FIXTURES / "openalex.json"),
                "--journal-profile", str(FIXTURES / "journal-pool.csv"),
                "--warning-profile", str(FIXTURES / "warning-profile.csv"),
                "--from-year", "2024", "--to-year", "2025", "--skip-download", "--output-dir", str(output),
            ])
            self.assertEqual(status, 0)
            expected = {
                "00-intake.md", "01-search-plan.md", "02-paper-ledger.csv", "03-download-queue.csv",
                "04-human-check.md", "05-tryout-feedback.md", "06-search-manifest.json",
                "07-source-status.json", "08-recall-report.md", "papers",
                "search-protocol.json", "run-state.json",
            }
            self.assertEqual({p.name for p in output.iterdir()}, expected)
            with (output / "02-paper-ledger.csv").open(newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(rows[0]["decision"], "human-review")
            protocol = json.loads((output / "search-protocol.json").read_text(encoding="utf-8"))
            state = json.loads((output / "run-state.json").read_text(encoding="utf-8"))
            self.assertEqual("confirmed", protocol["status"])
            self.assertEqual(protocol["protocol_id"], state["protocol_id"])

    def test_legacy_quick_without_confirmation_only_writes_draft(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "result"
            status = finder.main([
                "run", "--query", "low-temperature lithium-ion battery heating",
                "--output-dir", str(output),
            ])
            self.assertEqual(0, status)
            protocol = json.loads((output / "search-protocol.json").read_text(encoding="utf-8"))
            self.assertEqual("draft", protocol["status"])
            self.assertFalse((output / "02-paper-ledger.csv").exists())
            self.assertFalse((output / "checkpoints").exists())

    def test_review_decisions_are_applied_with_protocol_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            output = root / "result"
            status = finder.main([
                "run", "--query", "battery heating", "--confirm-scope",
                "--offline-fixture", str(FIXTURES / "openalex.json"),
                "--journal-profile", str(FIXTURES / "journal-pool.csv"),
                "--warning-profile", str(FIXTURES / "warning-profile.csv"),
                "--skip-download", "--output-dir", str(output),
            ])
            self.assertEqual(0, status)
            with (output / "02-paper-ledger.csv").open(encoding="utf-8", newline="") as handle:
                row = next(csv.DictReader(handle))
            decisions = root / "decisions.csv"
            with decisions.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=("record_id", "decision", "reason"))
                writer.writeheader()
                writer.writerow({"record_id": row["record_id"], "decision": "include", "reason": "Researcher confirmed topic and article type"})
            state_path = output / "run-state.json"
            state = finder.run_state.load_run_state(state_path)
            state = finder.run_state.with_run_findings(
                state,
                limitations=state.get("limitations", []),
                review_reasons=["seed not recalled: 10.1000/missing", "1 unresolved human-review record(s)"],
            )
            finder.run_state.save_run_state(state_path, state)
            applied = finder.main(["review", "--output-dir", str(output), "--apply", str(decisions)])
            self.assertEqual(0, applied)
            with (output / "02-paper-ledger.csv").open(encoding="utf-8", newline="") as handle:
                updated = next(csv.DictReader(handle))
            self.assertEqual("include", updated["decision"])
            self.assertEqual("human-adjudication", updated["reason_code"])
            with (output / "10-review-decisions.csv").open(encoding="utf-8", newline="") as handle:
                audit = next(csv.DictReader(handle))
            self.assertEqual(row["record_id"], audit["record_id"])
            self.assertTrue(audit["protocol_id"].startswith("sp1-"))
            final_state = finder.run_state.load_run_state(state_path)
            self.assertEqual("review-required", final_state["state"])
            self.assertEqual(["seed not recalled: 10.1000/missing"], final_state["review_reasons"])
            with self.assertRaisesRegex(SystemExit, "only human-review"):
                finder.main(["review", "--output-dir", str(output), "--apply", str(decisions)])

    def test_review_cannot_override_hard_policy_exclusions(self):
        warning = finder.finder_schema.empty_ledger_row(
            record_id="paper-warning",
            title="Warning-listed candidate",
            source="OpenAlex",
            warning_status="listed",
            decision="human-review",
        )
        retracted = dict(warning, record_id="paper-retracted", warning_status="clear", publication_status="retracted")
        self.assertIn("warning", finder._hard_policy_violation(warning, "include"))
        self.assertIn("retracted", finder._hard_policy_violation(retracted, "include"))
        self.assertEqual("", finder._hard_policy_violation(warning, "exclude"))

    def test_missing_required_source_is_materialized_and_systematic_is_incomplete(self):
        report = finder.SourceRunReport()
        report.record_success("OpenAlex", "T1", hits=1, unique_additions=1)
        protocol = {
            "source_roles": [
                {"source": "Publisher API", "tier": "T2", "role": "primary", "required": True}
            ]
        }
        entries = finder._source_entries_for_protocol(report, protocol)
        publisher = next(item for item in entries if item["source"] == "Publisher API")
        self.assertEqual("not-configured", publisher["status"])
        self.assertTrue(publisher["required"])
        assessment = finder.run_state.assess_completion(
            "systematic", entries, record_count=1
        )
        self.assertEqual("incomplete", assessment.state)
        self.assertIn("Publisher API: not-configured", assessment.limitations)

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
