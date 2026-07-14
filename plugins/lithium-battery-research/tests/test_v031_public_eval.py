from __future__ import annotations

import csv
import json
import re
import unittest
from pathlib import Path
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[3]
PLUGIN = ROOT / "plugins" / "lithium-battery-research"
FIXTURES = PLUGIN / "tests" / "fixtures"
FINDER_PACK = ROOT / "evals" / "finder-v0.3.1" / "prompts.json"
DOWNLOADER_PACK = ROOT / "evals" / "downloader-v0.3.1" / "prompts.json"
TRANSPORT = FIXTURES / "downloader-v031-transport.json"
LEDGER = FIXTURES / "downloader-v031-ledger.csv"
QUEUE = FIXTURES / "downloader-v031-queue.csv"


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

    def test_downloader_pack_covers_consent_network_and_privacy_gates(self) -> None:
        self.assert_prompt_pack(
            DOWNLOADER_PACK,
            skill="downloader",
            prompt_ids={
                "ask-network-direct-consent",
                "network-direct-batch-consent",
                "ieee-network-direct",
                "sciencedirect-challenge",
                "no-consent-no-request",
                "challenge-no-bypass",
                "privacy-audit",
            },
        )


class V031FrozenTransportTests(unittest.TestCase):
    def test_transport_pack_covers_success_challenges_and_failures(self) -> None:
        payload = load_json(TRANSPORT)
        self.assertEqual("downloader-v0.3.1-transport-1", payload["fixture_version"])
        schedules = {item["id"]: item for item in payload["schedules"]}
        self.assertEqual(
            {
                "ieee-network-direct",
                "sciencedirect-access-challenge",
                "interactive-login",
                "empty-waf-challenge",
                "entitlement-unknown",
                "publisher-failure",
                "wrong-paper-pdf",
            },
            set(schedules),
        )
        self.assertEqual(
            [302, 200, 200, 200],
            [item["status"] for item in schedules["ieee-network-direct"]["requests"]],
        )
        ieee_pdf = schedules["ieee-network-direct"]["requests"][-1]
        self.assertEqual("application/pdf", ieee_pdf["headers"]["content-type"])
        self.assertEqual("10.1109/TTE.2020.3028475", ieee_pdf["body_pdf"]["doi"])
        self.assertGreaterEqual(ieee_pdf["body_pdf"]["size_bytes"], 1024)
        self.assertEqual(
            403,
            schedules["sciencedirect-access-challenge"]["requests"][-1]["status"],
        )
        self.assertEqual(202, schedules["empty-waf-challenge"]["requests"][0]["status"])
        self.assertEqual(503, schedules["publisher-failure"]["requests"][0]["status"])

    def test_transport_urls_contain_no_credentials(self) -> None:
        payload = load_json(TRANSPORT)
        for schedule in payload["schedules"]:
            for item in schedule["requests"]:
                parsed = urlsplit(item["url"])
                self.assertIn(parsed.scheme, {"http", "https"})
                self.assertTrue(parsed.hostname)
                self.assertIsNone(parsed.username)
                self.assertIsNone(parsed.password)
                for value in item.get("headers", {}).values():
                    self.assertIsInstance(value, str)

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

    def test_public_v031_material_contains_no_private_environment_details(self) -> None:
        paths = [FINDER_PACK, DOWNLOADER_PACK, TRANSPORT, LEDGER, QUEUE]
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
