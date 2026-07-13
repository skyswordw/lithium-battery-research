from __future__ import annotations

import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
PROMPTS = ROOT / "evals" / "finder-v0.2" / "prompts.json"


class FinderPromptEvalTests(unittest.TestCase):
    def test_blind_prompt_pack_covers_real_research_requests(self) -> None:
        payload = json.loads(PROMPTS.read_text(encoding="utf-8"))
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
        payload = json.loads(PROMPTS.read_text(encoding="utf-8"))
        serialized = json.dumps(payload, ensure_ascii=False).casefold()
        for forbidden in ("expected_answer", "expected_decision", "ground_truth", "must_output"):
            self.assertNotIn(forbidden, serialized)


if __name__ == "__main__":
    unittest.main()
