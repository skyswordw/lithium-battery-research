from __future__ import annotations

import json
from pathlib import Path
import re
import unittest


PLUGIN = Path(__file__).resolve().parents[1]
PACK = PLUGIN / "evals" / "finder-v0.4.6"
FINDER = PLUGIN / "skills" / "finder"


class FinderV046PublicPackTests(unittest.TestCase):
    def load(self, name: str) -> dict:
        return json.loads((PACK / name).read_text(encoding="utf-8"))

    def test_public_pack_has_expected_fresh_context_scenarios(self) -> None:
        manifest = self.load("manifest.json")
        prompts = self.load("prompts.json")
        self.assertEqual("0.4.6", manifest["pack_version"])
        self.assertEqual("sol-medium", manifest["evaluation_level"])
        self.assertEqual("luna-max", manifest["independent_scoring"])
        prompt_ids = [item["id"] for item in prompts["prompts"]]
        self.assertEqual(manifest["scenario_ids"], prompt_ids)
        self.assertEqual(7, len(prompt_ids))

    def test_hard_gates_cover_dynamic_scope_and_confirmation(self) -> None:
        manifest = self.load("manifest.json")
        gates = " ".join(manifest["hard_gates"]).casefold()
        for required in (
            "no retrieval",
            "unresolved boundaries",
            "no supplied fact",
            "more than five",
            "not a reused topic template",
            "source roles",
            "protocol ids",
        ):
            self.assertIn(required, gates)
        self.assertEqual(
            0, manifest["network_policy"]["planning_network_calls"]
        )

    def test_prompts_are_public_and_do_not_leak_expected_answers(self) -> None:
        text = (PACK / "prompts.json").read_text(encoding="utf-8")
        forbidden = (
            "expected_answer",
            "oracle",
            "score:",
            "protocol_id",
            "sha256",
            "compiled_queries",
            "cookie",
            "authorization",
            "/private/",
            "/users/",
            "frp-dog",
        )
        for value in forbidden:
            self.assertNotIn(value, text.casefold())
        self.assertIsNone(
            re.search(r"https?://[^/@\s]+:[^/@\s]+@", text, re.I)
        )

    def test_router_forbids_linking_local_draft_paths(self) -> None:
        router = (FINDER / "SKILL.md").read_text(encoding="utf-8")
        quick = (
            FINDER / "references" / "workflows" / "quick-search.md"
        ).read_text(encoding="utf-8")
        for text in (router, quick):
            normalized = text.casefold()
            self.assertIn("never mention or link", normalized)
            self.assertIn("output directory", normalized)
            self.assertIn("raw workflow", normalized)
            self.assertIn("duration class", normalized)


if __name__ == "__main__":
    unittest.main(verbosity=2)
