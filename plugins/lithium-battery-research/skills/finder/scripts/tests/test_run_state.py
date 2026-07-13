from __future__ import annotations

import tempfile
import unittest
from pathlib import Path


SCRIPTS = Path(__file__).resolve().parents[1]
import sys

if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from run_state import (
    RUN_STATES,
    RunStateError,
    assess_completion,
    create_run_state,
    load_run_state,
    save_run_state,
    transition_run_state,
    validate_run_state,
    with_run_findings,
)


class RunStateTests(unittest.TestCase):
    def test_allowed_transitions_have_deterministic_history(self):
        state = create_run_state("sp1-0123456789abcdefabcd", "f" * 64)
        state = transition_run_state(state, "confirmed", reason="protocol confirmed")
        state = transition_run_state(state, "running", reason="search started")
        state = transition_run_state(state, "paused", reason="source unavailable")
        state = transition_run_state(state, "running", reason="resumed")
        state = transition_run_state(state, "complete", reason="gates passed")

        self.assertEqual("complete", state["state"])
        self.assertEqual(list(range(6)), [event["sequence"] for event in state["history"]])
        self.assertTrue(validate_run_state(state)["valid"])
        self.assertEqual(set(RUN_STATES), {
            "draft", "confirmed", "running", "paused", "review-required", "complete",
            "complete-with-limitations", "incomplete", "failed",
        })

    def test_invalid_transition_and_stale_protocol_are_rejected(self):
        state = create_run_state("sp1-0123456789abcdefabcd")
        with self.assertRaises(RunStateError):
            transition_run_state(state, "complete")
        report = validate_run_state(state, expected_protocol_id="sp1-aaaaaaaaaaaaaaaaaaaa")
        self.assertFalse(report["valid"])
        self.assertIn("protocol_id does not match", " ".join(report["issues"]))

    def test_same_state_transition_is_idempotent(self):
        state = create_run_state("sp1-0123456789abcdefabcd")
        repeated = transition_run_state(state, "draft", reason="ignored")
        self.assertEqual(state, repeated)

    def test_failed_run_can_be_explicitly_retried(self):
        state = create_run_state("sp1-0123456789abcdefabcd", initial_state="confirmed")
        state = transition_run_state(state, "running")
        state = transition_run_state(state, "failed", reason="all sources unavailable")
        state = transition_run_state(state, "running", reason="retry requested")
        self.assertEqual("running", state["state"])

    def test_completion_distinguishes_failure_limit_review_and_success(self):
        sources = [
            {"source": "OpenAlex", "status": "success", "required": True},
            {"source": "Crossref", "status": "failed", "required": True},
            {"source": "Semantic Scholar", "status": "not-configured"},
        ]
        self.assertEqual(
            "complete-with-limitations",
            assess_completion("quick", sources, record_count=3).state,
        )
        self.assertEqual(
            "incomplete",
            assess_completion("systematic", sources, record_count=3).state,
        )
        self.assertEqual(
            "review-required",
            assess_completion(
                "quick",
                [{"source": "OpenAlex", "status": "success"}],
                record_count=3,
                missing_seeds=["10.1000/missing"],
            ).state,
        )
        self.assertEqual(
            "complete",
            assess_completion(
                "systematic",
                [{"source": "OpenAlex", "status": "zero-results", "required": True}],
            ).state,
        )
        self.assertEqual(
            "failed",
            assess_completion(
                "quick", [{"source": "OpenAlex", "status": "failed"}], record_count=0
            ).state,
        )

    def test_required_source_not_run_makes_systematic_search_incomplete(self):
        assessment = assess_completion(
            "systematic",
            [
                {"source": "OpenAlex", "status": "success", "required": True},
                {"source": "Crossref", "status": "not-configured", "required": True},
                {"source": "Semantic Scholar", "status": "skipped", "required": False},
            ],
            record_count=5,
        )
        self.assertEqual("incomplete", assessment.state)
        self.assertEqual(("Crossref: not-configured",), assessment.limitations)

    def test_optional_skipped_source_does_not_limit_completion(self):
        assessment = assess_completion(
            "systematic",
            [
                {"source": "OpenAlex", "status": "success", "required": True},
                {"source": "Semantic Scholar", "status": "skipped", "required": False},
            ],
            record_count=5,
        )
        self.assertEqual("complete", assessment.state)

    def test_findings_and_atomic_json_are_reproducible(self):
        state = create_run_state("legacy-0123456789abcdef")
        state = with_run_findings(
            state,
            limitations=["Crossref: failed", "Crossref: failed"],
            review_reasons=["seed not recalled"],
            errors=[{"message": "source failed", "code": "source-failed"}],
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "run-state.json"
            save_run_state(path, state)
            original = path.read_bytes()
            save_run_state(path, state)
            self.assertEqual(original, path.read_bytes())
            self.assertEqual(state, load_run_state(path))


if __name__ == "__main__":
    unittest.main()
