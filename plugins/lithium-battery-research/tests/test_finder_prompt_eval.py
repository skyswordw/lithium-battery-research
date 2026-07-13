from __future__ import annotations

import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
V02_PROMPTS = ROOT / "evals" / "finder-v0.2" / "prompts.json"
V03_PROMPTS = ROOT / "evals" / "finder-v0.3" / "prompts.json"


class FinderPromptEvalTests(unittest.TestCase):
    def test_blind_prompt_pack_covers_real_research_requests(self) -> None:
        payload = json.loads(V02_PROMPTS.read_text(encoding="utf-8"))
        prompts = payload["prompts"]
        expected_ids = {
            "orientation",
            "recall-check",
            "exclude-routes",
            "experiment-only",
            "missing-seed",
            "partial-source",
            "systematic-boundary",
        }
        self.assertEqual(expected_ids, {item["id"] for item in prompts})
        self.assertTrue(all(set(item) == {"id", "prompt"} for item in prompts))
        self.assertTrue(all(item["prompt"].strip() for item in prompts))

    def test_prompt_pack_does_not_leak_expected_answers_to_evaluator(self) -> None:
        payload = json.loads(V02_PROMPTS.read_text(encoding="utf-8"))
        serialized = json.dumps(payload, ensure_ascii=False).casefold()
        for forbidden in ("expected_answer", "expected_decision", "ground_truth", "must_output"):
            self.assertNotIn(forbidden, serialized)

    def test_v03_prompt_pack_covers_protocol_first_workflows(self) -> None:
        payload = json.loads(V03_PROMPTS.read_text(encoding="utf-8"))
        prompts = payload["prompts"]
        expected_ids = {
            "quick-orientation",
            "systematic-confirm-first",
            "import-screening",
            "seed-recall",
            "citation-gap",
            "experiment-only",
            "exclude-material-only",
            "partial-source",
            "resume-interrupted",
            "review-decisions",
            "protocol-change",
            "institutional-handoff",
        }
        self.assertEqual("1.0", payload["schema_version"])
        self.assertEqual("finder", payload["skill"])
        self.assertEqual("zh-CN", payload["language"])
        self.assertEqual("2026-07-13", payload["reference_date"])
        self.assertEqual(expected_ids, {item["id"] for item in prompts})
        self.assertTrue(
            all(set(item) == {"id", "prompt", "context_files"} for item in prompts)
        )
        self.assertTrue(all(item["prompt"].strip() for item in prompts))
        self.assertTrue(
            all(
                (ROOT / context).is_file()
                for item in prompts
                for context in item["context_files"]
            )
        )

    def test_v03_prompt_pack_contains_no_answers_or_scoring_hints(self) -> None:
        payload = json.loads(V03_PROMPTS.read_text(encoding="utf-8"))
        serialized = json.dumps(payload, ensure_ascii=False).casefold()
        forbidden = {
            "answer_key",
            "expected_answer",
            "expected_decision",
            "expected_output",
            "ground_truth",
            "hidden_oracle",
            "must_output",
            "pass_threshold",
            "rubric",
        }
        self.assertFalse(
            sorted(token for token in forbidden if token in serialized),
            "public prompts must not reveal hidden evaluation material",
        )


if __name__ == "__main__":
    unittest.main()
