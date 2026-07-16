from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


SCRIPTS = Path(__file__).resolve().parents[1]
FINDER = SCRIPTS / "finder.py"
sys.path.insert(0, str(SCRIPTS))
import finder  # noqa: E402


class JournalCliV045Tests(unittest.TestCase):
    def run_cli(
        self, root: Path, *arguments: str, check: bool = True
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(FINDER), "journals", *arguments, "--project-root", str(root)],
            check=check,
            capture_output=True,
            text=True,
        )

    def test_project_lifecycle_requires_explicit_apply_confirmation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            initialized = json.loads(self.run_cli(root, "init").stdout)
            self.assertEqual((51, "unreviewed"), (
                initialized["journal_count"], initialized["review_status"]
            ))

            added = json.loads(self.run_cli(
                root, "add", "--journal", "Fixture Journal", "--issn", "1234-5679"
            ).stdout)
            self.assertEqual("resolved", added["identity_status"])
            changed = json.loads(self.run_cli(
                root, "set", "--issn", "1234-5679", "--decision", "prefer"
            ).stdout)
            self.assertEqual("preferred", changed["priority"])
            preview = json.loads(self.run_cli(root, "preview").stdout)
            self.assertEqual("partial", preview["review_status"])
            self.assertNotIn("rows", preview)

            refused = self.run_cli(
                root,
                "apply", "--profile-id", "fixture-journals",
                "--profile-version", "2026.1",
                check=False,
            )
            self.assertNotEqual(0, refused.returncode)
            self.assertIn("--confirm", refused.stderr)
            self.assertFalse((
                root / ".lithium-battery-research/journals/profiles/fixture-journals/2026.1"
            ).exists())

            applied = json.loads(self.run_cli(
                root,
                "apply", "--profile-id", "fixture-journals",
                "--profile-version", "2026.1", "--confirm",
            ).stdout)
            self.assertEqual(("partial", "ranking-only"), (
                applied["review_status"], applied["filter_mode"]
            ))

    def test_review_page_and_export_do_not_disclose_absolute_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.run_cli(root, "init")
            review = json.loads(self.run_cli(root, "review").stdout)
            self.assertEqual("journal-range-review.html", review["review_page"])
            self.assertEqual("review-session.csv", review["progress_file"])
            self.assertNotIn(str(root), json.dumps(review))
            output = root / ".lithium-battery-research/journals"
            self.assertTrue((output / review["review_page"]).is_file())
            self.assertTrue((output / review["progress_file"]).is_file())

    def test_project_profile_precedence_and_explicit_scope_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.run_cli(root, "init")
            self.run_cli(
                root,
                "apply", "--profile-id", "project-journals",
                "--profile-version", "2026.1", "--confirm",
            )
            intake = root / "intake.json"
            intake.write_text(json.dumps({
                "research_question": "lithium-ion battery thermal management",
                "mode": "quick",
                "reference_date": "2026-07-16",
            }), encoding="utf-8")
            output = root / "finder-project"
            subprocess.run(
                [
                    sys.executable, str(FINDER), "plan", "--intake", str(intake),
                    "--output-dir", str(output), "--project-root", str(root),
                ],
                check=True, capture_output=True, text=True,
            )
            protocol = json.loads((output / "search-protocol.json").read_text(encoding="utf-8"))
            self.assertEqual("custom", protocol["journal_scope"]["preset"])
            self.assertEqual("project-journals", protocol["journal_scope"]["profile_id"])

            explicit = root / "explicit.json"
            explicit.write_text(json.dumps({
                "research_question": "lithium-ion battery thermal management",
                "mode": "quick",
                "journal_scope_preset": "core-top",
                "reference_date": "2026-07-16",
            }), encoding="utf-8")
            explicit_output = root / "finder-explicit"
            subprocess.run(
                [
                    sys.executable, str(FINDER), "plan", "--intake", str(explicit),
                    "--output-dir", str(explicit_output), "--project-root", str(root),
                ],
                check=True, capture_output=True, text=True,
            )
            explicit_protocol = json.loads(
                (explicit_output / "search-protocol.json").read_text(encoding="utf-8")
            )
            self.assertEqual("core-top", explicit_protocol["journal_scope"]["preset"])

    def test_direct_user_text_rejects_spreadsheet_formula_payloads(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.run_cli(root, "init")
            result = self.run_cli(
                root, "add", "--journal", "=HYPERLINK(1)", "--issn", "1234-5679",
                check=False,
            )
            self.assertNotEqual(0, result.returncode)
            self.assertIn("unsafe spreadsheet text", result.stderr)

    def test_incomplete_identity_uses_one_bounded_public_metadata_lookup(self) -> None:
        payload = json.dumps({
            "message": {
                "items": [{"title": "Fixture Journal", "ISSN": ["1234-5679"]}]
            }
        }).encode("utf-8")

        class Response:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self, _limit: int) -> bytes:
                return payload

        with patch.object(finder.urllib.request, "urlopen", return_value=Response()) as request:
            identity = finder._crossref_journal_identity("Fixture Journal", "")
        self.assertEqual({"journal": "Fixture Journal", "issn": "1234-5679"}, identity)
        self.assertEqual(10, request.call_args.kwargs["timeout"])

        ambiguous = json.dumps({
            "message": {
                "items": [
                    {"title": "Fixture Journal", "ISSN": ["1234-5679"]},
                    {"title": "Fixture Journal", "ISSN": ["2049-3630"]},
                ]
            }
        }).encode("utf-8")
        with patch.object(Response, "read", return_value=ambiguous):
            with patch.object(finder.urllib.request, "urlopen", return_value=Response()):
                self.assertIsNone(
                    finder._crossref_journal_identity("Fixture Journal", "")
                )


if __name__ == "__main__":
    unittest.main()
