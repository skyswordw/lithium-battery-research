from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "journal_profile.py"
SPEC = importlib.util.spec_from_file_location("finder_journal_profile_v042", SCRIPT)
journal_profile = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
sys.modules[SPEC.name] = journal_profile
SPEC.loader.exec_module(journal_profile)


class JournalProfileV042Tests(unittest.TestCase):
    def test_new_default_is_valid_flattened_and_unreviewed(self) -> None:
        snapshot = journal_profile.load_snapshot()
        self.assertEqual([], journal_profile.validate_snapshot(snapshot))
        status = journal_profile.profile_status(snapshot)
        self.assertTrue(status["valid"])
        self.assertEqual(
            {"default": 51, "preferred": 0, "active_total": 51},
            status["active_counts"],
        )
        self.assertEqual("1.1", snapshot.metadata["schema_version"])
        self.assertEqual("unreviewed", status["review_status"])
        self.assertEqual("ranking-only", status["filter_mode"])
        self.assertEqual(snapshot.metadata["profile_hash"], snapshot.computed_hash)
        self.assertEqual("2025-12-31", status["as_of"])

    def test_legacy_snapshot_bytes_and_identity_are_registered(self) -> None:
        shared = SCRIPT.parents[3] / "shared"
        descriptor = shared / "journal-profile-2025.1.json"
        pool = shared / "journal-pool.csv"
        self.assertEqual(
            "1031c4884a0aeb7fd8996b021e7256e81485136f1421bfa610fa14ad28d6f01b",
            hashlib.sha256(descriptor.read_bytes()).hexdigest(),
        )
        self.assertEqual(
            "205ca4947f15fa36a1c309212fa98a1ab2f094dd01de587c65d95a137a53f2fc",
            hashlib.sha256(pool.read_bytes()).hexdigest(),
        )
        legacy = journal_profile.resolve_registered_snapshot(
            profile_id="lithium-battery-neutral-journals-2025",
            profile_version="2025.1",
            profile_hash="sha256:2af0a790639d2d2e56becdace5051327cc305c56116983cff2b07694899c979a",
        )
        self.assertEqual([], journal_profile.validate_snapshot(legacy))
        self.assertEqual(43, sum(row["journal_tier"] == "strict" for row in legacy.rows))
        self.assertEqual(8, sum(row["journal_tier"] == "supplement" for row in legacy.rows))

    def test_presets_have_exact_protocol_fields_and_legacy_mappings(self) -> None:
        expected_keys = {
            "preset", "profile_id", "profile_version", "as_of", "review_due",
            "profile_hash", "filter_mode", "candidate_label",
        }
        core_top = journal_profile.resolve_journal_scope("strict-only")
        engineering = journal_profile.resolve_journal_scope("strict-and-supplement")
        broad = journal_profile.resolve_journal_scope("broad-ranked")
        self.assertEqual(expected_keys, set(core_top))
        self.assertEqual("core-top", core_top["preset"])
        self.assertEqual("hard", core_top["filter_mode"])
        self.assertIn("2025", core_top["candidate_label"])
        self.assertEqual("core-engineering", engineering["preset"])
        self.assertEqual("hard", engineering["filter_mode"])
        self.assertEqual("ranking-only", broad["filter_mode"])
        self.assertEqual("2025.1", core_top["profile_version"])
        self.assertEqual("2025.2", broad["profile_version"])
        self.assertNotEqual(core_top["profile_hash"], broad["profile_hash"])

    def test_core_and_broad_scope_membership_behavior(self) -> None:
        strict = {"journal": "Applied Energy", "issn": "0306-2619"}
        supplement = {"journal": "Applied Thermal Engineering", "issn": "1359-4311"}
        outside = {"journal": "Example Battery Journal", "issn": "1234-5679"}

        top = journal_profile.resolve_journal_scope("core-top")
        self.assertTrue(journal_profile.classify_journal(top, **strict)["included_by_scope"])
        self.assertFalse(journal_profile.classify_journal(top, **supplement)["included_by_scope"])
        self.assertFalse(journal_profile.classify_journal(top, **outside)["included_by_scope"])

        engineering = journal_profile.resolve_journal_scope("core-engineering")
        self.assertTrue(
            journal_profile.classify_journal(engineering, **supplement)["included_by_scope"]
        )
        self.assertFalse(
            journal_profile.classify_journal(engineering, **outside)["included_by_scope"]
        )

        broad = journal_profile.resolve_journal_scope("broad-ranked")
        preferred_scope = dict(broad)
        preferred = journal_profile.classify_journal(
            preferred_scope, journal="Nature Energy", issn="2058-7546"
        )
        self.assertEqual("default", preferred["membership"])
        self.assertEqual(1, preferred["ranking_priority"])
        outside_result = journal_profile.classify_journal(broad, **outside)
        self.assertTrue(outside_result["included_by_scope"])
        self.assertEqual("outside-profile", outside_result["membership"])
        self.assertEqual(2, outside_result["ranking_priority"])

    def test_custom_scope_uses_canonical_path_and_content_hash(self) -> None:
        bundled = journal_profile.load_snapshot()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pool = root / "custom.csv"
            descriptor = root / "profile.json"
            with pool.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=bundled.header)
                writer.writeheader()
                writer.writerows(bundled.rows)
            metadata = dict(bundled.metadata)
            metadata.update(
                {
                    "profile_id": "custom-thermal-review",
                    "profile_version": "2026.1",
                    "as_of": "2026-07-15",
                    "review_due": "2027-07-15",
                    "supersedes": None,
                    "journal_pool_file": pool.name,
                    "candidate_label": "User-provided candidate profile",
                    "profile_hash": "",
                }
            )
            metadata["profile_hash"] = journal_profile.compute_profile_hash(
                metadata, bundled.rows
            )
            descriptor.write_text(json.dumps(metadata), encoding="utf-8")

            scope = journal_profile.resolve_journal_scope(
                "custom", custom_profile_path=descriptor, filter_mode="ranking-only"
            )
            self.assertEqual(str(descriptor.resolve()), scope["custom_profile_path"])
            self.assertEqual(scope["profile_hash"], scope["custom_profile_hash"])
            self.assertEqual("ranking-only", scope["filter_mode"])
            self.assertEqual([], journal_profile.validate_snapshot(journal_profile.load_snapshot(descriptor)))

    def test_legacy_custom_hard_profile_remains_compatible(self) -> None:
        legacy = SCRIPT.parents[3] / "shared" / "journal-profile-2025.1.json"
        scope = journal_profile.resolve_journal_scope(
            "custom", custom_profile_path=legacy, filter_mode="hard"
        )
        self.assertTrue(
            journal_profile.classify_journal(
                scope, journal="Applied Thermal Engineering", issn="1359-4311"
            )["included_by_scope"]
        )

    def test_v1_1_hard_custom_requires_reviewed_without_pending(self) -> None:
        bundled = journal_profile.load_snapshot()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pool = root / "pool.csv"
            descriptor = root / "profile.json"
            with pool.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=bundled.header)
                writer.writeheader()
                writer.writerows(bundled.rows)
            metadata = dict(bundled.metadata)
            metadata.update({
                "profile_id": "project-reviewed-journals",
                "profile_version": "2026.1",
                "journal_pool_file": pool.name,
                "profile_hash": "",
            })
            metadata["profile_hash"] = journal_profile.compute_profile_hash(metadata, bundled.rows)
            descriptor.write_text(json.dumps(metadata), encoding="utf-8")
            with self.assertRaisesRegex(journal_profile.JournalProfileError, "reviewed"):
                journal_profile.resolve_journal_scope(
                    "custom", custom_profile_path=descriptor, filter_mode="hard"
                )

            metadata["review_status"] = "reviewed"
            metadata["profile_hash"] = journal_profile.compute_profile_hash(metadata, bundled.rows)
            descriptor.write_text(json.dumps(metadata), encoding="utf-8")
            scope = journal_profile.resolve_journal_scope(
                "custom", custom_profile_path=descriptor, filter_mode="hard"
            )
            self.assertEqual("hard", scope["filter_mode"])

    def test_profile_content_change_invalidates_bound_scope(self) -> None:
        scope = journal_profile.resolve_journal_scope("core-top")
        changed = dict(scope)
        changed["profile_hash"] = "sha256:" + "0" * 64
        with self.assertRaisesRegex(
            journal_profile.JournalProfileError, "changed after protocol confirmation"
        ):
            journal_profile.profile_rows_for_scope(changed)

    def test_diff_reports_all_maintenance_change_types(self) -> None:
        fields = ["journal", "issn", "journal_tier", "active"]
        old_rows = [
            {"journal": "Alpha", "issn": "0306-2619", "journal_tier": "strict", "active": "true"},
            {"journal": "Beta", "issn": "1359-4311", "journal_tier": "strict", "active": "true"},
            {"journal": "Removed", "issn": "2332-7782", "journal_tier": "supplement", "active": "true"},
        ]
        new_rows = [
            {"journal": "Alpha Energy", "issn": "0306-2619", "journal_tier": "supplement", "active": "true"},
            {"journal": "Beta", "issn": "0017-9310", "journal_tier": "strict", "active": "true"},
            {"journal": "Added", "issn": "2352-152X", "journal_tier": "strict", "active": "true"},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            old_path, new_path = Path(tmp) / "old.csv", Path(tmp) / "new.csv"
            for path, rows in ((old_path, old_rows), (new_path, new_rows)):
                with path.open("w", encoding="utf-8", newline="") as handle:
                    writer = csv.DictWriter(handle, fieldnames=fields)
                    writer.writeheader()
                    writer.writerows(rows)
            result = journal_profile.diff_snapshots(
                journal_profile.load_snapshot(old_path), journal_profile.load_snapshot(new_path)
            )["changes"]

        self.assertEqual(["Added"], [item["journal"] for item in result["additions"]])
        self.assertEqual(["Removed"], [item["journal"] for item in result["removals"]])
        self.assertEqual("Alpha Energy", result["renames"][0]["new_journal"])
        self.assertEqual("0017-9310", result["issn_changes"][0]["new_issn"])
        self.assertEqual("supplement", result["tier_changes"][0]["new_tier"])
        self.assertEqual(
            {"confirm-journal-rename", "confirm-issn-change"},
            {item["reason_code"] for item in result["manual_review"]},
        )


if __name__ == "__main__":
    unittest.main()
