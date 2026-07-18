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


journal_review_html = load_module(
    "journal_review_html", SCRIPTS / "journal_review_html.py"
)


def journal_row(**overrides: str) -> dict[str, str]:
    row = {
        "journal": "Journal of Battery Research",
        "issn": "1234-5678",
        "priority": "core",
        "active": "true",
        "topic_tags": "thermal management; battery safety",
        "origin": "default",
        "decision": "pending",
    }
    row.update(overrides)
    return row


class JournalReviewHtmlTests(unittest.TestCase):
    def test_read_contract_and_reject_invalid_rows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "journals.csv"
            with path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=journal_review_html.JOURNAL_FIELDS)
                writer.writeheader()
                writer.writerow(journal_row())
            result = journal_review_html.read_journals(path)
            self.assertEqual(journal_review_html.JOURNAL_FIELDS, result.fields)
            self.assertEqual("pending", result.rows[0]["decision"])

            with path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=journal_review_html.JOURNAL_FIELDS)
                writer.writeheader()
                writer.writerow(journal_row(decision="include"))
            with self.assertRaisesRegex(ValueError, "decision"):
                journal_review_html.read_journals(path)

    def test_render_is_deterministic_offline_and_has_complete_controls(self) -> None:
        journals = journal_review_html.JournalRange(
            fields=journal_review_html.JOURNAL_FIELDS,
            rows=(journal_row(), journal_row(journal="Energy Systems", issn="1111-2222", decision="keep")),
        )
        first = journal_review_html.render_journal_review_html(journals)
        second = journal_review_html.render_journal_review_html(journals)
        self.assertEqual(first.encode("utf-8"), second.encode("utf-8"))
        lowered = first.lower()
        for forbidden in ("http://", "https://", "<script src=", "localstorage", "sessionstorage", "document.cookie", "fetch(", "xmlhttprequest"):
            self.assertNotIn(forbidden, lowered)
        for internal_field in ("record_id", "profile_hash", "protocol_id", "reviewer_id"):
            self.assertNotIn(internal_field, lowered)
        for control in (
            'id="text-filter"', 'id="topic-filter"', 'id="origin-filter"',
            'id="status-filter"', 'id="apply-bulk"', 'id="undo"',
            'id="add-journal"', 'id="import-csv"', 'id="export-progress"',
            'id="restore-progress"', 'id="preview"',
        ):
            self.assertIn(control, first)
        for action in ("保留", "优先关注", "移出范围", "待定"):
            self.assertIn(action, first)
        self.assertIn("affected.length", first)
        self.assertIn("window.confirm", first)
        self.assertIn("理由（可选）", first)
        self.assertIn("row.reason = value", first)
        for researcher_label in (
            "普通关注", "内置默认范围", "材料", "电化学",
            "热管理", "BMS 与控制", "车辆工程", "综合与前沿",
        ):
            self.assertIn(researcher_label, first)
        self.assertIn("topicGroupValues(row.topic_tags)", first)
        self.assertIn("originLabel(row.origin)", first)
        self.assertIn("priorityLabel(row.priority)", first)

    def test_first_use_copy_and_scope_caveats_are_visible(self) -> None:
        page = journal_review_html.render_journal_review_html(
            journal_review_html.JournalRange(journal_review_html.JOURNAL_FIELDS, (journal_row(),))
        )
        for text in (
            "锂电研究默认重点期刊范围包含 51 本相关期刊",
            "通用、静态的起点",
            "建议在用于项目检索前审阅",
            "按研究主题快速审阅",
            "查看完整列表",
            "暂时仅用于排序",
            "导入已有列表",
            "期刊范围不是证据强度",
            "优先关注”只影响排序",
            "移出范围”在仅排序模式下不保证",
        ):
            self.assertIn(text, page)
        self.assertIn("请至少填写期刊名或 ISSN", page)
        self.assertIn('<option value="default">普通关注</option>', page)

    def test_untrusted_text_cannot_break_out_of_html_or_json(self) -> None:
        attack = '</script><script>globalThis.pwned=true</script><img src=x onerror=alert(1)>'
        journals = journal_review_html.JournalRange(
            journal_review_html.JOURNAL_FIELDS,
            (journal_row(journal=attack, topic_tags=attack, origin=attack),),
        )
        page = journal_review_html.render_journal_review_html(journals, title=attack)
        self.assertNotIn(attack, page)
        self.assertNotIn("<img src=x", page)
        self.assertIn("&lt;/script&gt;", page)
        self.assertIn("\\u003c/script\\u003e", page)
        self.assertIn("textContent", page)
        self.assertNotIn("innerHTML", page)

    def test_csv_exports_neutralize_spreadsheet_formulas(self) -> None:
        page = journal_review_html.render_journal_review_html(
            journal_review_html.JournalRange(
                journal_review_html.JOURNAL_FIELDS,
                (journal_row(journal="=CMD()", priority="+1", origin="@import"),),
            )
        )
        self.assertIn("function spreadsheetSafe(value)", page)
        self.assertIn("/^[=+\\-@]/", page)
        self.assertIn("decisionFields = ['journal', 'issn', 'decision', 'priority', 'reason']", page)
        self.assertIn("decisionFields.map(csvCell)", page)

    def test_responsive_dense_table_contract_is_stable(self) -> None:
        page = journal_review_html.render_journal_review_html(
            journal_review_html.JournalRange(journal_review_html.JOURNAL_FIELDS, (journal_row(),))
        )
        for contract in (
            "position: sticky", "overflow-x: auto", "table-layout: fixed",
            "min-width: 1080px", "@media (max-width: 820px)",
            "@media (max-width: 520px)", "overflow-wrap: anywhere",
            "letter-spacing: 0",
        ):
            self.assertIn(contract, page)
        self.assertIn('name="viewport"', page)

    def test_generate_and_cli_write_utf8_html(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "journals.csv"
            output = root / "review.html"
            with source.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=journal_review_html.JOURNAL_FIELDS)
                writer.writeheader()
                writer.writerow(journal_row(journal="电池研究期刊"))
            result = journal_review_html.generate_journal_review_html(source, output)
            self.assertEqual(output, result)
            self.assertTrue(output.read_bytes().startswith(b"<!doctype html>"))
            cli_output = root / "cli.html"
            self.assertEqual(0, journal_review_html.main([str(source), "--output", str(cli_output)]))
            self.assertTrue(cli_output.exists())


if __name__ == "__main__":
    unittest.main()
