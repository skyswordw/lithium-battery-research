from __future__ import annotations

import copy
import unittest

import validate_profile


class JournalProfileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.schema = validate_profile.load_json(validate_profile.DEFAULT_SCHEMA)
        cls.policy = validate_profile.load_json(validate_profile.DEFAULT_WARNING_POLICY)
        cls.header, cls.rows = validate_profile.load_profile(validate_profile.DEFAULT_PROFILE)
        cls.warning_header, cls.warning_rows = validate_profile.load_profile(
            validate_profile.DEFAULT_WARNING_PROFILE
        )

    def validate(self, rows: list[dict[str, str]]) -> list[str]:
        return validate_profile.validate_rows(self.header, rows, self.schema, self.policy)

    def test_bundled_profile_is_valid_and_has_expected_tiers(self) -> None:
        self.assertEqual([], self.validate(copy.deepcopy(self.rows)))
        self.assertEqual(51, len(self.rows))
        self.assertEqual(43, sum(row["journal_tier"] == "strict" for row in self.rows))
        self.assertEqual(8, sum(row["journal_tier"] == "supplement" for row in self.rows))

    def test_duplicate_title_is_rejected(self) -> None:
        rows = copy.deepcopy(self.rows)
        rows[1]["journal"] = rows[0]["journal"].upper()
        errors = self.validate(rows)
        self.assertTrue(any("duplicate journal title" in error for error in errors))

    def test_bad_issn_is_rejected(self) -> None:
        rows = copy.deepcopy(self.rows)
        rows[0]["issn"] = "1234-5678"
        errors = self.validate(rows)
        self.assertTrue(any("invalid ISSN checksum" in error for error in errors))

    def test_tier_ranking_mismatch_is_rejected(self) -> None:
        rows = copy.deepcopy(self.rows)
        rows[0]["cas_zone_candidate"] = "2025-cas-major-zone-2-candidate"
        errors = self.validate(rows)
        self.assertTrue(any("requires" in error for error in errors))

    def test_active_warning_hit_is_rejected(self) -> None:
        rows = copy.deepcopy(self.rows)
        rows[0]["warning_status"] = "historical-warning-hit"
        errors = self.validate(rows)
        self.assertTrue(any("active journal must have warning_status" in error for error in errors))

    def test_bundled_warning_profile_is_valid_and_has_no_active_hits(self) -> None:
        self.assertEqual(
            [], validate_profile.validate_warning_rows(self.warning_header, self.warning_rows)
        )
        self.assertTrue(
            any(
                row["journal"] == "International Journal of Energy Research"
                and row["warning_year"] == "2020"
                for row in self.warning_rows
            )
        )
        hits = validate_profile.find_warning_hits(
            self.rows, validate_profile.warning_profile_records(self.warning_rows)
        )
        self.assertEqual([], hits)

    def test_parse_old_and_new_official_table_shapes(self) -> None:
        old_page = """
        <table><thead><tr><th>学科</th><th>刊名</th><th>预警</th></tr></thead>
        <tbody><tr><td rowspan='2'>工程技术</td><td>Example One</td><td>中</td></tr>
        <tr><td>Example Two</td><td>低</td></tr></tbody></table>
        """
        new_page = """
        <table><thead><tr><th>期刊</th><th>ISSN/EISSN</th><th>预警原因</th></tr></thead>
        <tbody><tr><td>Example Three</td><td>1359-4311</td><td>示例</td></tr></tbody></table>
        """
        old_records = validate_profile.parse_warning_page(old_page, 2021)
        new_records = validate_profile.parse_warning_page(new_page, 2025)
        self.assertEqual(["Example One", "Example Two"], [r["journal"] for r in old_records])
        self.assertEqual({"1359-4311"}, new_records[0]["issns"])

    def test_warning_hits_match_title_or_issn(self) -> None:
        warning_records = [
            {"year": 2020, "journal": self.rows[0]["journal"].upper(), "issns": set()},
            {"year": 2025, "journal": "Different title", "issns": {self.rows[1]["issn"]}},
        ]
        hits = validate_profile.find_warning_hits(self.rows, warning_records)
        self.assertCountEqual(
            [(self.rows[0]["journal"], 2020), (self.rows[1]["journal"], 2025)], hits
        )


if __name__ == "__main__":
    unittest.main()
