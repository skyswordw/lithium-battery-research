from __future__ import annotations

import csv
import json
import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
PLUGIN = ROOT / "plugins" / "lithium-battery-research"
FIXTURES = PLUGIN / "tests" / "fixtures"
FINDER_PACK = ROOT / "evals" / "finder-v0.3.1" / "prompts.json"
DOWNLOADER_PACK = ROOT / "evals" / "downloader-v0.3.2" / "prompts.json"
STRICT_SITES = PLUGIN / "skills" / "downloader" / "references" / "strict-sites.json"
LEDGER = FIXTURES / "downloader-v032-ledger.csv"
QUEUE = FIXTURES / "downloader-v032-queue.csv"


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

    def test_downloader_pack_covers_oa_browser_batch_and_privacy_gates(self) -> None:
        self.assert_prompt_pack(
            DOWNLOADER_PACK,
            skill="downloader",
            prompt_ids={
                "oa-plan-consent",
                "unpaywall-openalex-oa",
                "pmc-arxiv-oa",
                "ieee-browser-handoff",
                "sciencedirect-browser-handoff",
                "browser-challenge-pause",
                "luna-batch-plan",
                "privacy-audit",
            },
        )


class V032RoutingFixtureTests(unittest.TestCase):
    def test_strict_site_fixture_is_centralized(self) -> None:
        payload = load_json(STRICT_SITES)
        self.assertEqual("1.0", payload["schema_version"])
        self.assertEqual(
            {"ieeexplore.ieee.org", "sciencedirect.com", "linkinghub.elsevier.com"},
            {item["host"] for item in payload["sites"]},
        )
        self.assertTrue(all(item["route"] == "browser" for item in payload["sites"]))

    def test_finder_fixture_has_the_two_public_acceptance_papers(self) -> None:
        with LEDGER.open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        with QUEUE.open(encoding="utf-8", newline="") as handle:
            queue = list(csv.DictReader(handle))
        dois = {row["doi"].casefold() for row in rows}
        self.assertEqual(
            {
                "10.1109/tte.2020.3028475",
                "10.1016/j.apenergy.2018.08.070",
            },
            dois,
        )
        self.assertEqual({row["record_id"] for row in rows}, {row["record_id"] for row in queue})
        self.assertTrue(all(row["decision"] == "include" for row in rows))
        self.assertTrue(all(row["oa_status"] == "closed" for row in rows))

    def test_public_v032_material_contains_no_private_environment_details(self) -> None:
        paths = [FINDER_PACK, DOWNLOADER_PACK, STRICT_SITES, LEDGER, QUEUE]
        corpus = "\n".join(path.read_text(encoding="utf-8") for path in paths)
        patterns = {
            "private IPv4": r"\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b",
            "local path": r"(?:/Users/|/Volumes/|[A-Za-z]:\\Users\\)",
            "SSH or proxy endpoint": r"(?i)(?:ssh://|frp(?:-dog)?|socks5h?://)",
            "client-specific identity": r"课题组|客户|老师|faculty\.[a-z0-9.-]+",
            "credential URL": r"https?://[^/@\s]+:[^/@\s]+@",
        }
        findings = [label for label, pattern in patterns.items() if re.search(pattern, corpus)]
        self.assertFalse(findings, findings)


if __name__ == "__main__":
    unittest.main(verbosity=2)
