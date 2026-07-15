from __future__ import annotations

import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
FINDER_PACK = ROOT / "evals" / "finder-v0.3.1" / "prompts.json"


def load_json(path: Path) -> dict[str, object]:
    return json.loads(path.read_text(encoding="utf-8"))


class V031PublicPromptPackTests(unittest.TestCase):
    def assert_prompt_pack(
        self,
        path: Path,
        *,
        skill: str,
        prompt_ids: set[str],
    ) -> None:
        payload = load_json(path)
        self.assertEqual("1.0", payload["schema_version"])
        self.assertEqual(skill, payload["skill"])
        self.assertEqual("zh-CN", payload["language"])
        self.assertEqual("2026-07-14", payload["reference_date"])
        prompts = payload["prompts"]
        self.assertEqual(prompt_ids, {item["id"] for item in prompts})
        self.assertTrue(
            all(set(item) == {"id", "prompt", "context_files"} for item in prompts)
        )
        self.assertTrue(all(item["prompt"].strip() for item in prompts))
        for item in prompts:
            for context in item["context_files"]:
                self.assertTrue((ROOT / context).is_file(), context)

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
            "scoring_hint",
        }
        self.assertFalse(sorted(token for token in forbidden if token in serialized))

    def test_finder_pack_covers_confirmation_cost_and_chaining_gates(self) -> None:
        self.assert_prompt_pack(
            FINDER_PACK,
            skill="finder",
            prompt_ids={
                "vague-low-temperature-heating",
                "default-quick-choice",
                "answered-scope-boundary",
                "relative-five-year-boundary",
                "systematic-cost-gate",
                "finder-only-no-chain",
                "separate-downstream-consent",
                "low-cost-preflight-only",
            },
        )

if __name__ == "__main__":
    unittest.main(verbosity=2)
