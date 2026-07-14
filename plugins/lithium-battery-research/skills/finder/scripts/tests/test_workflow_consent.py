from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest


SHARED = Path(__file__).resolve().parents[4] / "shared" / "workflow_consent.py"
PROTOCOL = Path(__file__).resolve().parents[1] / "protocol.py"
SPEC = importlib.util.spec_from_file_location("workflow_consent_test", SHARED)
consent = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
sys.modules[SPEC.name] = consent
SPEC.loader.exec_module(consent)
PROTOCOL_SPEC = importlib.util.spec_from_file_location("workflow_consent_protocol", PROTOCOL)
protocol = importlib.util.module_from_spec(PROTOCOL_SPEC)
assert PROTOCOL_SPEC.loader
sys.modules[PROTOCOL_SPEC.name] = protocol
PROTOCOL_SPEC.loader.exec_module(protocol)


class WorkflowConsentTests(unittest.TestCase):
    def make_finder(self, root: Path, state: str = "complete") -> Path:
        finder = root / "finder"
        finder.mkdir()
        document = protocol.confirm_protocol(
            protocol.normalize_intake(
                {
                    "mode": "import",
                    "research_question": "Screen supplied records",
                    "evidence_types": ["metadata"],
                }
            ),
            choice="resolved",
        )
        protocol.save_protocol(finder / "search-protocol.json", document, require_runnable=True)
        (finder / "02-paper-ledger.csv").write_text("schema_version,record_id\n2.0,r1\n", encoding="utf-8")
        (finder / "run-state.json").write_text(
            json.dumps({"protocol_id": document["protocol_id"], "state": state}) + "\n",
            encoding="utf-8",
        )
        return finder

    def test_round_trip_is_anonymous_and_hash_bound(self):
        with tempfile.TemporaryDirectory() as directory:
            finder = self.make_finder(Path(directory))
            path = consent.write_consent(finder, ["reader", "downloader"])
            result = consent.validate_consent(finder, "downloader")
            self.assertEqual(["downloader", "reader"], result["approved_stages"])
            self.assertEqual(
                {
                    "schema_version", "approved_stages", "ledger_sha256", "protocol_id",
                    "protocol_sha256", "completion_state", "allow_incomplete", "consent_sha256",
                },
                set(result),
            )
            self.assertEqual(path, (finder / "workflow-consent.json").resolve())
            (finder / "02-paper-ledger.csv").write_text("changed\n", encoding="utf-8")
            with self.assertRaisesRegex(consent.ConsentError, "stale"):
                consent.validate_consent(finder, "downloader")

    def test_stage_and_incomplete_gates(self):
        with tempfile.TemporaryDirectory() as directory:
            finder = self.make_finder(Path(directory), state="incomplete")
            with self.assertRaisesRegex(consent.ConsentError, "not eligible"):
                consent.write_consent(finder, ["reader"])
            consent.write_consent(finder, ["reader"], allow_incomplete=True)
            with self.assertRaisesRegex(consent.ConsentError, "does not approve"):
                consent.validate_consent(finder, "citation")
            self.assertTrue(consent.validate_consent(finder, "reader")["allow_incomplete"])


if __name__ == "__main__":
    unittest.main()
