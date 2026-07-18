from __future__ import annotations

import csv
import json
from pathlib import Path
import sys
import tempfile
import unittest


SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import journal_profile  # noqa: E402
import journal_workspace  # noqa: E402


class JournalWorkspaceV045Tests(unittest.TestCase):
    def _complete_review(self, root: Path) -> None:
        rows = journal_workspace.review_rows(root)
        for index, row in enumerate(rows):
            decision = "prefer" if index == 0 else "remove" if index == 1 else "keep"
            journal_workspace.set_decision(
                root, issn=row["issn"], decision=decision, reason="reviewed"
            )

    def test_init_status_and_export_use_neutral_review_contract(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = journal_workspace.init_workspace(root)
            self.assertEqual(51, result["journal_count"])
            self.assertEqual(51, result["decision_counts"]["pending"])
            self.assertEqual("unreviewed", result["review_status"])
            self.assertFalse(result["hard_mode_available"])
            self.assertNotIn("base", result)
            self.assertNotIn("workspace", result)

            destination = root / "review.csv"
            exported = journal_workspace.export_review(root, destination)
            self.assertEqual({"row_count": 51, "review_status": "unreviewed"}, exported)
            with destination.open(encoding="utf-8", newline="") as handle:
                reader = csv.DictReader(handle)
                rows = list(reader)
            self.assertEqual(journal_workspace.REVIEW_SOURCE_FIELDS, tuple(reader.fieldnames or ()))
            self.assertEqual(51, len(rows))
            self.assertEqual("pending", rows[0]["decision"])
            self.assertEqual("default", rows[0]["priority"])

    def test_quick_changes_are_partial_and_pending_preserves_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            journal_workspace.init_workspace(root)
            changed = journal_workspace.set_decision(
                root, issn="2058-7546", decision="prefer", reason="project focus"
            )
            self.assertEqual("preferred", changed["priority"])
            self.assertEqual(50, journal_workspace.status(root)["decision_counts"]["pending"])
            pending = journal_workspace.set_decision(
                root, issn="2058-7546", decision="pending"
            )
            self.assertEqual("preferred", pending["priority"])
            self.assertEqual("true", pending["active"])
            with self.assertRaisesRegex(journal_workspace.JournalWorkspaceError, "hard mode"):
                journal_workspace.preview(root, filter_mode="hard")

    def test_complete_decisions_enable_hard_mode_and_classify_v1_1(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            journal_workspace.init_workspace(root)
            self._complete_review(root)
            status = journal_workspace.status(root)
            self.assertEqual("reviewed", status["review_status"])
            self.assertTrue(status["hard_mode_available"])
            preview = journal_workspace.preview(root, filter_mode="hard")
            self.assertEqual(
                {"default": 49, "preferred": 1, "active_total": 50},
                preview["expected_counts"],
            )
            journal_workspace.apply(
                root,
                profile_id="project-battery-journals",
                profile_version="2026.1",
                filter_mode="hard",
                as_of="2026-07-16",
                review_due="2027-07-16",
            )
            descriptor = (
                journal_workspace.workspace_dir(root)
                / "profiles/project-battery-journals/2026.1/journal-profile.json"
            )
            snapshot = journal_profile.load_snapshot(descriptor)
            self.assertEqual([], journal_profile.validate_snapshot(snapshot))
            self.assertEqual("reviewed", snapshot.metadata["review_status"])
            self.assertEqual(snapshot.computed_hash, snapshot.metadata["profile_hash"])
            self.assertEqual(
                journal_profile.compute_rows_hash(snapshot.rows),
                snapshot.metadata["provenance"]["result_hash"],
            )
            scope = journal_profile.resolve_journal_scope(
                "custom", custom_profile_path=descriptor, filter_mode="hard"
            )
            preferred = journal_profile.classify_journal(
                scope, journal="Nature Energy", issn="2058-7546"
            )
            removed = journal_profile.classify_journal(
                scope, journal="Joule", issn="2542-4351"
            )
            self.assertEqual(("preferred", 0, True), (
                preferred["membership"], preferred["ranking_priority"],
                preferred["included_by_scope"],
            ))
            self.assertFalse(removed["included_by_scope"])

    def test_apply_is_immutable_and_binds_all_provenance_hashes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            journal_workspace.init_workspace(root)
            result = journal_workspace.apply(
                root,
                profile_id="project-ranking-journals",
                profile_version="2026.1",
            )
            self.assertEqual("unreviewed", result["review_status"])
            descriptor = (
                journal_workspace.workspace_dir(root)
                / "profiles/project-ranking-journals/2026.1/journal-profile.json"
            )
            metadata = json.loads(descriptor.read_text(encoding="utf-8"))
            self.assertEqual("2025-12-31", metadata["as_of"])
            self.assertEqual("2026-12-31", metadata["review_due"])
            self.assertRegex(metadata["provenance"]["base_profile_hash"], r"^sha256:[0-9a-f]{64}$")
            self.assertRegex(metadata["provenance"]["decisions_hash"], r"^sha256:[0-9a-f]{64}$")
            self.assertRegex(metadata["provenance"]["result_hash"], r"^sha256:[0-9a-f]{64}$")
            with self.assertRaisesRegex(journal_workspace.JournalWorkspaceError, "immutable"):
                journal_workspace.apply(
                    root,
                    profile_id="project-ranking-journals",
                    profile_version="2026.1",
                )

    def test_active_pointer_tracks_application_order_without_absolute_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            journal_workspace.init_workspace(root)
            journal_workspace.apply(
                root, profile_id="first-profile", profile_version="2026.2"
            )
            journal_workspace.apply(
                root, profile_id="later-profile", profile_version="2025.1"
            )
            descriptor = journal_workspace.latest_profile_descriptor(root)
            self.assertIsNotNone(descriptor)
            self.assertEqual("later-profile", descriptor.parents[1].name)
            pointer = json.loads((
                journal_workspace.workspace_dir(root)
                / journal_workspace.ACTIVE_PROFILE_FILENAME
            ).read_text(encoding="utf-8"))
            self.assertEqual("later-profile", pointer["profile_id"])
            self.assertNotIn(str(root), json.dumps(pointer))

    def test_add_uses_only_injected_resolver_and_conflicts_remain_pending(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            journal_workspace.init_workspace(root)
            calls: list[tuple[str, str]] = []

            def resolver(journal: str, issn: str) -> dict[str, str]:
                calls.append((journal, issn))
                return {"journal": "Fixture Journal", "issn": "1234-5679"}

            resolved = journal_workspace.add(
                root, journal="Fixture Journal", resolver=resolver
            )
            self.assertEqual("resolved", resolved["identity_status"])
            self.assertEqual([("Fixture Journal", "")], calls)
            conflict = journal_workspace.add(
                root, journal="Applied Energy", issn="1359-4311"
            )
            self.assertEqual("pending", conflict["identity_status"])
            self.assertGreaterEqual(journal_workspace.status(root)["unresolved_count"], 1)
            decisions = root / "resolve-conflict.csv"
            with decisions.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(
                    handle, fieldnames=journal_workspace.DECISION_IMPORT_FIELDS
                )
                writer.writeheader()
                writer.writerow({
                    "journal": "Applied Energy",
                    "issn": "1359-4311",
                    "decision": "keep",
                    "priority": "default",
                    "reason": "fixture resolution",
                })
            repaired = journal_workspace.import_decisions(
                root,
                decisions,
                resolver=lambda _journal, _issn: {
                    "journal": "Resolved Fixture Journal",
                    "issn": "2049-3630",
                },
            )
            self.assertEqual(1, repaired["imported_count"])
            unresolved = journal_workspace.add(
                root, journal="Unresolved Journal", issn="not-an-issn"
            )
            self.assertEqual("pending", unresolved["identity_status"])
            with self.assertRaisesRegex(journal_workspace.JournalWorkspaceError, "unresolved"):
                journal_workspace.set_decision(
                    root, journal="Unresolved Journal", decision="keep"
                )

    def test_bounded_csv_import_applies_explicit_decisions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            journal_workspace.init_workspace(root)
            decision_file = root / "decisions.csv"
            fields = journal_workspace.DECISION_IMPORT_FIELDS
            with decision_file.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=fields)
                writer.writeheader()
                writer.writerow({
                    "journal": "Nature Energy",
                    "issn": "2058-7546",
                    "decision": "prefer",
                    "priority": "preferred",
                    "reason": "project focus",
                })
                writer.writerow({
                    "journal": "Joule",
                    "issn": "2542-4351",
                    "decision": "remove",
                    "priority": "",
                    "reason": "out of scope",
                })
            result = journal_workspace.import_csv(root, decision_file)
            self.assertEqual({"imported_count": 2, "pending_count": 0}, result)
            rows = {row["issn"]: row for row in journal_workspace.review_rows(root)}
            self.assertEqual(("prefer", "preferred", "true"), (
                rows["2058-7546"]["decision"], rows["2058-7546"]["priority"],
                rows["2058-7546"]["active"],
            ))
            self.assertEqual(("remove", "false"), (
                rows["2542-4351"]["decision"], rows["2542-4351"]["active"],
            ))

            unsafe = root / "unsafe.csv"
            unsafe.write_text(
                "journal,issn,decision,priority,reason\n"
                "=HYPERLINK(1),1234-5679,keep,default,unsafe\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(journal_workspace.JournalWorkspaceError, "unsafe"):
                journal_workspace.import_csv(root, unsafe)

            oversized = root / "oversized.csv"
            oversized.write_bytes(b"x" * (journal_workspace.MAX_CSV_BYTES + 1))
            with self.assertRaisesRegex(journal_workspace.JournalWorkspaceError, "size limit"):
                journal_workspace.import_csv(root, oversized)


if __name__ == "__main__":
    unittest.main()
