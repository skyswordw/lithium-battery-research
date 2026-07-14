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
PLUGIN_ROOT = SKILL_ROOT.parents[1]
SCRIPT = SKILL_ROOT / "scripts" / "downloader.py"
SPEC = importlib.util.spec_from_file_location("downloader", SCRIPT)
downloader = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
SPEC.loader.exec_module(downloader)

FINDER_PROTOCOL_SCRIPT = PLUGIN_ROOT / "skills" / "finder" / "scripts" / "protocol.py"
FINDER_PROTOCOL_SPEC = importlib.util.spec_from_file_location(
    "finder_protocol_for_downloader_tests", FINDER_PROTOCOL_SCRIPT
)
finder_protocol = importlib.util.module_from_spec(FINDER_PROTOCOL_SPEC)
assert FINDER_PROTOCOL_SPEC and FINDER_PROTOCOL_SPEC.loader
sys.modules[FINDER_PROTOCOL_SPEC.name] = finder_protocol
FINDER_PROTOCOL_SPEC.loader.exec_module(finder_protocol)

from shared import workflow_consent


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

    def write_consent(self) -> Path:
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
        protocol_path = self.finder / "search-protocol.json"
        finder_protocol.save_protocol(protocol_path, protocol)
        (self.finder / "run-state.json").write_text(
            json.dumps({"protocol_id": protocol["protocol_id"], "state": "complete"}) + "\n",
            encoding="utf-8",
        )
        return workflow_consent.write_consent(self.finder, ["downloader"])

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
            "pdf_url": "https://www.sciencedirect.com/science/article/pii/test",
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
        self.assertEqual(
            {"browser-required", "screening-review"},
            {task["access_route"] for task in tasks},
        )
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
        self.assertEqual("access-challenge", tasks[0]["access_route"])
        self.assertEqual("access-challenge", rows[0]["access_status"])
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
        self.assertEqual("manual-required", rows[0]["status"])
        self.assertEqual("not-entitled-or-unknown", tasks[0]["access_route"])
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
        row = finder_row(oa_status="closed", pdf_url="https://ieeexplore.ieee.org/document/1234567")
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
        row = finder_row(oa_status="closed", pdf_url="https://ieeexplore.ieee.org/document/1234567")
        self.write_finder([row])
        downloader.run_workspace(self.finder / "02-paper-ledger.csv", None, self.output)
        supplied = self.root / "wrong.pdf"
        supplied.write_bytes(pdf_bytes("10.9999/different", "Unrelated paper title"))
        result = downloader.import_pdf(self.output, supplied, record_id="paper-open")
        self.assertEqual("needs-human-review", result["status"])
        self.assertEqual("conflict-doi", result["identity_status"])
        self.assertEqual("needs-human-review", self.load_rows("02-manual-queue.csv")[0]["status"])

    def test_target_doi_in_wrong_paper_references_does_not_verify_identity(self) -> None:
        record = finder_row(
            doi="10.1234/target",
            title="Target battery heating experiment",
        )
        wrong = pdf_bytes("10.9999/unrelated", "Unrelated thermal management paper")
        wrong += b"\nReferences\nhttps://doi.org/10.1234/target\n"
        self.assertEqual("conflict-doi", downloader.identity_status(wrong, record))

    def test_import_without_hint_uses_unique_embedded_doi(self) -> None:
        rows = [
            finder_row(),
            finder_row(record_id="second", doi="10.1234/second", title="Battery cooling experiment"),
        ]
        for row in rows:
            row.update(oa_status="closed", pdf_url="https://ieeexplore.ieee.org/document/1234567")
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
        self.write_finder([finder_row(oa_status="closed", pdf_url="https://ieeexplore.ieee.org/document/1234567")])
        downloader.run_workspace(self.finder / "02-paper-ledger.csv", None, self.output)
        status = json.loads((self.output / "03-download-status.json").read_text(encoding="utf-8"))
        self.assertEqual("1.1", status["schema_version"])
        self.assertEqual({"manual-required": 1}, status["status_counts"])
        self.assertNotIn("credentials", status)

    def test_plan_requires_finder_consent_and_performs_no_network(self) -> None:
        self.write_finder([finder_row()])
        with self.assertRaises(downloader.DownloaderError):
            downloader.plan_workspace(
                self.finder / "02-paper-ledger.csv", None, self.output
            )
        self.assertFalse(self.output.exists())

        downloader.plan_workspace(
            self.finder / "02-paper-ledger.csv",
            self.finder / "03-download-queue.csv",
            self.output,
            workflow_consent_path=self.write_consent(),
            allow_local_urls=True,
        )
        status = json.loads((self.output / "03-download-status.json").read_text(encoding="utf-8"))
        self.assertEqual("planned", status["lifecycle_state"])
        self.assertIsNone(status["authorization"])
        self.assertTrue(downloader.validate_workspace(self.output, completion=True))

    def test_execute_requires_authorization_before_any_request(self) -> None:
        self.write_finder([finder_row()])
        downloader.plan_workspace(
            self.finder / "02-paper-ledger.csv",
            None,
            self.output,
            workflow_consent_path=self.write_consent(),
            allow_local_urls=True,
        )
        calls = []

        def fake_get(url, headers, max_bytes):
            calls.append(url)
            return 200, {"content-type": "application/pdf", "x-final-url": url}, pdf_bytes()

        with self.assertRaises(downloader.DownloaderError):
            downloader.execute_workspace(
                self.output, http_get=fake_get, allow_local_urls=True
            )
        self.assertEqual([], calls)

    def test_changed_finder_ledger_invalidates_authorization_before_request(self) -> None:
        self.write_finder([finder_row()])
        downloader.plan_workspace(
            self.finder / "02-paper-ledger.csv",
            None,
            self.output,
            workflow_consent_path=self.write_consent(),
            allow_local_urls=True,
        )
        downloader.authorize_workspace(self.output, "oa-only")
        with (self.finder / "02-paper-ledger.csv").open("a", encoding="utf-8") as handle:
            handle.write("\n")
        calls = []

        def fake_get(url, headers, max_bytes):
            calls.append(url)
            return 200, {}, b""

        with self.assertRaises(downloader.DownloaderError):
            downloader.execute_workspace(
                self.output, http_get=fake_get, allow_local_urls=True
            )
        self.assertEqual([], calls)

    def test_ieee_is_routed_to_browser_without_cli_request(self) -> None:
        doi = "10.1109/tte.2020.3028475"
        title = "Low-Temperature Separating Lithium-Ion Battery Interfacial Polarization"
        row = finder_row(doi=doi, title=title, oa_status="closed", pdf_url="")
        article = "https://ieeexplore.ieee.org/document/1234567"
        self.write_finder([row], [{
            "record_id": row["record_id"], "title": title, "doi": doi,
            "journal": "IEEE Transactions on Transportation Electrification",
            "pdf_url": article, "access_route": "institution-authorized-or-manual",
            "queue_reason": "No OA PDF", "status": "pending",
        }])
        downloader.plan_workspace(
            self.finder / "02-paper-ledger.csv",
            self.finder / "03-download-queue.csv",
            self.output,
            workflow_consent_path=self.write_consent(),
            allow_local_urls=True,
        )
        downloader.authorize_workspace(self.output, "oa-only")
        calls: list[str] = []

        def forbidden_get(url, headers, max_bytes):
            calls.append(url)
            raise AssertionError("strict publisher must not be requested by CLI")

        rows, tasks = downloader.execute_workspace(
            self.output, http_get=forbidden_get, allow_local_urls=True
        )
        self.assertEqual([], calls)
        self.assertEqual("manual-required", rows[0]["status"])
        self.assertEqual("interactive-login-required", rows[0]["access_status"])
        self.assertEqual("browser-handoff-required", rows[0]["reason_code"])
        self.assertEqual("browser-required", tasks[0]["access_route"])
        self.assertEqual([], downloader.validate_workspace(self.output, completion=True))

    def test_sciencedirect_is_routed_to_browser_without_cli_request(self) -> None:
        article = "https://www.sciencedirect.com/science/article/pii/S0306261918312345"
        row = finder_row(doi="10.1016/j.apenergy.2018.08.070", oa_status="closed", pdf_url="")
        self.write_finder([row], [{
            "record_id": row["record_id"], "title": row["title"], "doi": row["doi"],
            "journal": row["journal"], "pdf_url": article,
            "access_route": "institution-authorized-or-manual",
            "queue_reason": "No OA PDF", "status": "pending",
        }])
        downloader.plan_workspace(
            self.finder / "02-paper-ledger.csv",
            self.finder / "03-download-queue.csv",
            self.output,
            workflow_consent_path=self.write_consent(),
            allow_local_urls=True,
        )
        downloader.authorize_workspace(self.output, "institution-network-direct")
        calls = []

        def forbidden_get(url, headers, max_bytes):
            calls.append(url)
            raise AssertionError("strict publisher must not be requested by CLI")

        rows, tasks = downloader.execute_workspace(
            self.output, http_get=forbidden_get, allow_local_urls=True
        )
        self.assertEqual([], calls)
        self.assertEqual("interactive-login-required", rows[0]["access_status"])
        self.assertEqual("manual-required", rows[0]["status"])
        self.assertNotIn("not subscribed", rows[0]["status_reason"].casefold())
        self.assertEqual("browser-required", tasks[0]["access_route"])
        self.assertEqual([], list((self.output / "papers").iterdir()))

    def test_browser_metadata_is_normalized_without_session_state(self) -> None:
        body = b'''<html><head>
          <meta name="citation_title" content="Low-temperature battery heating">
          <meta content="https://doi.org/10.1234/OPEN.1" name="citation_doi">
          <meta name="citation_pdf_url" content="https://publisher.test/paper.pdf?session=secret">
        </head></html>'''
        metadata = downloader.extract_citation_metadata(body)
        self.assertEqual("Low-temperature battery heating", metadata["citation_title"])
        self.assertEqual("10.1234/open.1", metadata["citation_doi"])
        self.assertEqual("https://publisher.test/paper.pdf", metadata["citation_pdf_url"])
        self.assertNotIn("secret", json.dumps(metadata))

    def test_browser_download_import_records_assisted_method(self) -> None:
        row = finder_row(oa_status="closed", pdf_url="https://ieeexplore.ieee.org/document/1234567")
        self.write_finder([row])
        downloader.run_workspace(
            self.finder / "02-paper-ledger.csv", None, self.output,
            http_get=lambda *_: (_ for _ in ()).throw(AssertionError("no strict-site request")),
            allow_local_urls=True,
        )
        supplied = self.root / "browser.pdf"
        supplied.write_bytes(pdf_bytes())
        result = downloader.import_pdf(
            self.output, supplied, record_id="paper-open", method="browser-assisted-manual"
        )
        self.assertEqual("acquired", result["status"])
        self.assertEqual("browser-assisted-manual", result["acquisition_method"])

    def test_openalex_oa_candidate_is_downloaded_and_source_state_recorded(self) -> None:
        row = finder_row(oa_status="closed", pdf_url="")
        self.write_finder([row])
        downloader.plan_workspace(
            self.finder / "02-paper-ledger.csv", None, self.output,
            workflow_consent_path=self.write_consent(), allow_local_urls=True,
        )
        downloader.authorize_workspace(self.output, "oa-only")
        calls: list[str] = []

        def transport(url, _headers, _max_bytes):
            calls.append(url)
            if "api.openalex.org/works/" in url:
                payload = {
                    "best_oa_location": {
                        "is_oa": True,
                        "pdf_url": "https://repository.test/open.pdf",
                    },
                    "locations": [],
                }
                return 200, {"content-type": "application/json", "x-final-url": url}, json.dumps(payload).encode()
            if "europepmc" in url:
                payload = {"resultList": {"result": []}}
                return 200, {"content-type": "application/json", "x-final-url": url}, json.dumps(payload).encode()
            if "export.arxiv.org" in url:
                return 200, {"content-type": "application/atom+xml", "x-final-url": url}, b'<feed xmlns="http://www.w3.org/2005/Atom"></feed>'
            if url == "https://repository.test/open.pdf":
                return 200, {"content-type": "application/pdf", "x-final-url": url}, pdf_bytes()
            self.fail(f"unexpected request: {url}")

        rows, _ = downloader.execute_workspace(
            self.output, http_get=transport, allow_local_urls=True
        )
        self.assertEqual("acquired", rows[0]["status"])
        status = json.loads((self.output / "03-download-status.json").read_text(encoding="utf-8"))
        self.assertEqual("success", status["oa_source_status"]["paper-open"]["openalex"]["status"])
        self.assertIn("https://repository.test/open.pdf", calls)

    def test_finder_confirmed_oa_page_can_declare_pdf_metadata(self) -> None:
        article = "https://publisher.test/article"
        pdf = "https://publisher.test/article.pdf"
        self.write_finder([finder_row(pdf_url=article, oa_status="open")])

        def transport(url, _headers, _max_bytes):
            if url == article:
                body = f'<meta name="citation_pdf_url" content="{pdf}">'.encode()
                return 200, {"content-type": "text/html", "x-final-url": url}, body
            if url == pdf:
                return 200, {"content-type": "application/pdf", "x-final-url": url}, pdf_bytes()
            self.fail(f"unexpected request: {url}")

        rows, _ = downloader.run_workspace(
            self.finder / "02-paper-ledger.csv",
            None,
            self.output,
            http_get=transport,
            allow_local_urls=True,
        )
        self.assertEqual("acquired", rows[0]["status"])
        self.assertEqual("https://publisher.test/article.pdf", rows[0]["source_url"])

    def test_luna_batch_plan_uses_batches_only_for_ten_or_more_papers(self) -> None:
        records = [finder_row(record_id=f"paper-{index:02d}") for index in range(25)]
        plan = downloader.build_delegation_plan(records, batch_size=10)
        self.assertEqual("gpt-5.6-luna", plan["delegate_model"])
        self.assertEqual([13, 12], [batch["record_count"] for batch in plan["batches"]])
        self.assertEqual(2, plan["max_concurrency"])
        self.assertFalse(plan["single_paper_delegation"])
        small = downloader.build_delegation_plan(records[:9])
        self.assertEqual("main-agent", small["delegate_model"])
        self.assertEqual([], small["batches"])

    def test_pmc_and_arxiv_resolvers_return_public_pdf_candidates(self) -> None:
        record = finder_row()

        def pmc_transport(url, _headers, _max_bytes):
            if "api.openalex.org" in url:
                return 200, {"content-type": "application/json"}, b'{}'
            if "europepmc" in url:
                payload = {"resultList": {"result": [{"doi": record["doi"], "pmcid": "PMC12345"}]}}
                return 200, {"content-type": "application/json"}, json.dumps(payload).encode()
            if "oa.fcgi" in url:
                body = b'<OA><records><record><link format="pdf" href="ftp://ftp.ncbi.nlm.nih.gov/pub/pmc/test.pdf"/></record></records></OA>'
                return 200, {"content-type": "application/xml"}, body
            if "export.arxiv.org" in url:
                return 200, {"content-type": "application/atom+xml"}, b'<feed xmlns="http://www.w3.org/2005/Atom"></feed>'
            self.fail(f"unexpected request: {url}")

        candidates, states = downloader.resolve_oa_candidates(
            record, pmc_transport, allow_local_urls=True
        )
        self.assertEqual("https://ftp.ncbi.nlm.nih.gov/pub/pmc/test.pdf", candidates[0]["url"])
        self.assertEqual("success", states["pmc"]["status"])

        def arxiv_transport(url, _headers, _max_bytes):
            if "api.openalex.org" in url:
                return 200, {"content-type": "application/json"}, b'{}'
            if "europepmc" in url:
                return 200, {"content-type": "application/json"}, b'{"resultList":{"result":[]}}'
            if "export.arxiv.org" in url:
                body = b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/abs/2401.01234v2</id></entry></feed>'
                return 200, {"content-type": "application/atom+xml"}, body
            self.fail(f"unexpected request: {url}")

        candidates, states = downloader.resolve_oa_candidates(
            record, arxiv_transport, allow_local_urls=True
        )
        self.assertEqual("https://arxiv.org/pdf/2401.01234v2", candidates[0]["url"])
        self.assertEqual("success", states["arxiv"]["status"])

    def test_unpaywall_resolver_requires_configuration_and_accepts_oa_pdf(self) -> None:
        record = finder_row()

        def transport(url, _headers, _max_bytes):
            if "api.unpaywall.org" in url:
                payload = {
                    "is_oa": True,
                    "best_oa_location": {"url_for_pdf": "https://repository.test/unpaywall.pdf"},
                    "oa_locations": [],
                }
                return 200, {"content-type": "application/json"}, json.dumps(payload).encode()
            if "api.openalex.org" in url:
                return 200, {"content-type": "application/json"}, b'{}'
            if "europepmc" in url:
                return 200, {"content-type": "application/json"}, b'{"resultList":{"result":[]}}'
            if "export.arxiv.org" in url:
                return 200, {"content-type": "application/atom+xml"}, b'<feed xmlns="http://www.w3.org/2005/Atom"></feed>'
            self.fail(f"unexpected request: {url}")

        candidates, states = downloader.resolve_oa_candidates(
            record,
            transport,
            unpaywall_email="researcher@example.org",
            allow_local_urls=True,
        )
        self.assertEqual("https://repository.test/unpaywall.pdf", candidates[0]["url"])
        self.assertEqual("success", states["unpaywall"]["status"])

    def test_sensitive_url_is_rejected_and_not_requested(self) -> None:
        self.write_finder([finder_row(pdf_url="https://example.test/open.pdf?token=secret")])
        downloader.plan_workspace(
            self.finder / "02-paper-ledger.csv", None, self.output,
            workflow_consent_path=self.write_consent(), allow_local_urls=True,
        )
        downloader.authorize_workspace(self.output, "oa-only")
        calls = []

        def fake_get(url, headers, max_bytes):
            calls.append(url)
            return 200, {}, b""

        rows, _ = downloader.execute_workspace(
            self.output, http_get=fake_get, allow_local_urls=True
        )
        self.assertEqual([], calls)
        self.assertEqual("interactive-login-required", rows[0]["access_status"])
        self.assertEqual("browser-handoff-required", rows[0]["reason_code"])
        artifacts = "".join(
            path.read_text(encoding="utf-8", errors="ignore")
            for path in self.output.iterdir() if path.is_file()
        )
        self.assertNotIn("secret", artifacts)

    def test_authorization_tampering_is_rejected_before_request(self) -> None:
        self.write_finder([finder_row()])
        downloader.plan_workspace(
            self.finder / "02-paper-ledger.csv", None, self.output,
            workflow_consent_path=self.write_consent(), allow_local_urls=True,
        )
        downloader.authorize_workspace(self.output, "oa-only")
        status_path = self.output / "03-download-status.json"
        status = json.loads(status_path.read_text(encoding="utf-8"))
        status["authorization"]["access_mode"] = "institution-network-direct"
        status_path.write_text(json.dumps(status), encoding="utf-8")
        calls = []

        def fake_get(url, headers, max_bytes):
            calls.append(url)
            return 200, {}, b""

        with self.assertRaises(downloader.DownloaderError):
            downloader.execute_workspace(
                self.output, http_get=fake_get, allow_local_urls=True
            )
        self.assertEqual([], calls)

    def test_pdf_signature_without_pdf_content_type_is_not_saved(self) -> None:
        self.write_finder([finder_row()])
        downloader.plan_workspace(
            self.finder / "02-paper-ledger.csv", None, self.output,
            workflow_consent_path=self.write_consent(), allow_local_urls=True,
        )
        downloader.authorize_workspace(self.output, "oa-only")

        def fake_get(url, headers, max_bytes):
            return 200, {"content-type": "text/html", "x-final-url": url}, pdf_bytes()

        rows, _ = downloader.execute_workspace(
            self.output, http_get=fake_get, allow_local_urls=True
        )
        self.assertEqual("failed", rows[0]["access_status"])
        self.assertEqual([], list((self.output / "papers").iterdir()))

    def test_legacy_1_0_workspace_validates_and_imports_without_migration(self) -> None:
        self.write_finder([finder_row(oa_status="closed", pdf_url="https://ieeexplore.ieee.org/document/1234567")])
        downloader.run_workspace(
            self.finder / "02-paper-ledger.csv", None, self.output
        )
        fields, rows = downloader.read_csv(self.output / "01-download-ledger.csv")
        for row in rows:
            row["schema_version"] = "1.0"
        downloader.write_csv(
            self.output / "01-download-ledger.csv", downloader.LEGACY_DOWNLOAD_FIELDS, rows
        )
        manual_fields, tasks = downloader.read_csv(self.output / "02-manual-queue.csv")
        for task in tasks:
            task["schema_version"] = "1.0"
        downloader.write_csv(self.output / "02-manual-queue.csv", manual_fields, tasks)
        status_path = self.output / "03-download-status.json"
        status = json.loads(status_path.read_text(encoding="utf-8"))
        status["schema_version"] = "1.0"
        status_path.write_text(json.dumps(status, indent=2) + "\n", encoding="utf-8")

        self.assertEqual([], downloader.validate_workspace(self.output))
        supplied = self.root / "legacy.pdf"
        supplied.write_bytes(pdf_bytes())
        result = downloader.import_pdf(self.output, supplied, record_id="paper-open")
        self.assertEqual("acquired", result["status"])
        fields_after, _ = downloader.read_csv(self.output / "01-download-ledger.csv")
        self.assertEqual(list(downloader.LEGACY_DOWNLOAD_FIELDS), fields_after)
        status_after = json.loads(status_path.read_text(encoding="utf-8"))
        self.assertEqual("1.0", status_after["schema_version"])
        self.assertEqual([], downloader.validate_workspace(self.output))

    def test_deprecated_cli_run_with_finder_inputs_is_blocked(self) -> None:
        self.write_finder([finder_row()])
        run = subprocess.run(
            [
                sys.executable, str(SCRIPT), "run", "--finder-dir", str(self.finder),
                "--output-dir", str(self.output),
            ],
            text=True, capture_output=True, check=False,
        )
        self.assertEqual(2, run.returncode)
        self.assertIn("plan, authorize, then run", run.stderr)

    def test_cli_run_import_and_validate_round_trip(self) -> None:
        self.write_finder([finder_row(oa_status="closed", pdf_url="https://ieeexplore.ieee.org/document/1234567")])
        self.write_consent()
        planned = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "plan",
                "--finder-dir",
                str(self.finder),
                "--output-dir",
                str(self.output),
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(0, planned.returncode, planned.stderr)
        authorized = subprocess.run(
            [
                sys.executable, str(SCRIPT), "authorize", "--output-dir", str(self.output),
                "--access-mode", "oa-only",
            ],
            text=True, capture_output=True, check=False,
        )
        self.assertEqual(0, authorized.returncode, authorized.stderr)
        run = subprocess.run(
            [sys.executable, str(SCRIPT), "run", "--output-dir", str(self.output)],
            text=True, capture_output=True, check=False,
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
