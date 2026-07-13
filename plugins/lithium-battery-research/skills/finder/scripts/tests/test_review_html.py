from __future__ import annotations

import csv
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest


SCRIPTS = Path(__file__).resolve().parents[1]


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


finder_schema = load_module("finder_schema", SCRIPTS / "finder_schema.py")
review_html = load_module("review_html", SCRIPTS / "review_html.py")


def ledger_row(**overrides: str) -> dict[str, str]:
    defaults = {
        "record_id": "paper-1",
        "title": "Low-temperature lithium-ion battery heating",
        "abstract": "An experiment evaluates battery-pack heating below zero.",
        "doi": "10.1234/example.1",
        "authors": "Alice Smith; Bo Li",
        "journal": "Journal of Battery Research",
        "year": "2025",
        "topic_tags": "thermal management; low temperature",
        "matched_topic_groups": "battery system; cold condition; heating method",
        "matched_keywords": "battery heating; low temperature",
        "topic_relevance": "high",
        "evidence_level": "abstract",
        "relevance_score": "0.91",
        "publication_status": "normal",
        "quality_status": "clear",
        "decision": "include",
        "source": "OpenAlex; Crossref",
        "source_count": "2",
    }
    defaults.update(overrides)
    return finder_schema.empty_ledger_row(**defaults)


def write_ledger(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=finder_schema.LEDGER_FIELDS)
        writer.writeheader()
        writer.writerows(rows)


class ReviewHtmlTests(unittest.TestCase):
    def test_read_ledger_requires_complete_schema_v2_contract(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.csv"
            write_ledger(path, [ledger_row()])
            ledger = review_html.read_ledger(path)
            self.assertEqual(tuple(finder_schema.LEDGER_FIELDS), ledger.fields)
            self.assertEqual("paper-1", ledger.rows[0]["record_id"])

            rows = [ledger_row(schema_version="1.0")]
            write_ledger(path, rows)
            with self.assertRaisesRegex(ValueError, "schema_version"):
                review_html.read_ledger(path)

            with path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=("schema_version", "title"))
                writer.writeheader()
                writer.writerow({"schema_version": "2.0", "title": "Incomplete"})
            with self.assertRaisesRegex(ValueError, "header"):
                review_html.read_ledger(path)

    def test_read_ledger_rejects_duplicate_record_ids(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.csv"
            write_ledger(path, [ledger_row(), ledger_row(title="Duplicate")])
            with self.assertRaisesRegex(ValueError, "duplicate record_id"):
                review_html.read_ledger(path)

    def test_render_is_single_file_stable_and_contains_review_controls(self) -> None:
        ledger = review_html.Ledger(
            fields=tuple(finder_schema.LEDGER_FIELDS),
            rows=(
                ledger_row(),
                ledger_row(
                    record_id="paper-2",
                    title="Battery state estimation",
                    year="2024",
                    journal="Energy Systems",
                    topic_tags="state estimation",
                    topic_relevance="medium",
                    decision="exclude",
                    decision_reason="Outside the confirmed experimental scope",
                    reason_code="topic-outside-scope",
                ),
            ),
        )
        first = review_html.render_review_html(ledger, title="Candidate paper review")
        second = review_html.render_review_html(ledger, title="Candidate paper review")
        self.assertEqual(first, second)
        self.assertNotIn('rel="stylesheet"', first)
        self.assertNotIn('href="http', first)
        self.assertNotIn("<script src=", first)
        for control in (
            'id="year-filter"',
            'id="journal-filter"',
            'id="topic-filter"',
            'id="relevance-filter"',
            'id="decision-filter"',
            'id="export-scope"',
            'data-format="csv"',
            'data-format="ris"',
            'data-format="bibtex"',
            'data-format="decisions"',
        ):
            self.assertIn(control, first)
        self.assertIn("function applyFilters()", first)
        self.assertIn("function exportCsv(rows)", first)
        self.assertIn("function exportRis(rows)", first)
        self.assertIn("function exportBibtex(rows)", first)
        self.assertIn("function exportDecisions()", first)
        self.assertIn("decisionEdits", first)
        self.assertIn("Review decision", first)
        self.assertIn("if (row.decision === 'human-review')", first)
        self.assertIn("decision_reason", first)
        self.assertIn("abstract", first)

    def test_untrusted_ledger_text_cannot_break_out_of_data_script(self) -> None:
        attack = '</script><script>globalThis.pwned = true</script><img src=x onerror=alert(1)>'
        ledger = review_html.Ledger(
            fields=tuple(finder_schema.LEDGER_FIELDS),
            rows=(ledger_row(title=attack, abstract=attack, decision_reason=attack),),
        )
        page = review_html.render_review_html(ledger, title=attack)
        self.assertNotIn(attack, page)
        self.assertNotIn("<img src=x", page)
        self.assertIn("&lt;/script&gt;", page)
        self.assertIn("\\u003c/script\\u003e", page)
        self.assertIn("textContent", page)

    def test_user_text_matching_template_markers_is_not_reprocessed(self) -> None:
        ledger = review_html.Ledger(
            fields=tuple(finder_schema.LEDGER_FIELDS),
            rows=(ledger_row(title="Literal __PAGE_TITLE__ marker"),),
        )
        page = review_html.render_review_html(ledger, title="Literal __LEDGER_DATA__ title")
        self.assertEqual(2, page.count("Literal __LEDGER_DATA__ title"))
        self.assertIn("Literal __PAGE_TITLE__ marker", page)

    def test_generate_and_cli_write_utf8_html(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ledger_path = root / "ledger.csv"
            output_path = root / "review.html"
            write_ledger(ledger_path, [ledger_row(title="Battery heating 电池加热")])

            result = review_html.generate_review_html(
                ledger_path, output_path, title="Literature review"
            )
            self.assertEqual(output_path, result)
            self.assertTrue(output_path.read_bytes().startswith(b"<!doctype html>"))

            cli_output = root / "cli-review.html"
            status = review_html.main(
                [str(ledger_path), "--output", str(cli_output), "--title", "Review"]
            )
            self.assertEqual(0, status)
            self.assertTrue(cli_output.exists())


if __name__ == "__main__":
    unittest.main()
