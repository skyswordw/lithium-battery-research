from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[3]
PLUGIN = ROOT / "plugins" / "lithium-battery-research"
FINDER_ROOT = PLUGIN / "skills" / "finder"
FINDER = FINDER_ROOT / "scripts" / "finder.py"
PROFILE_TOOL = FINDER_ROOT / "scripts" / "journal_profile.py"
FIXTURES = PLUGIN / "tests" / "fixtures"
VAGUE_INTAKE = FIXTURES / "finder-v042-vague-intake.json"
DOCTORAL_INTAKE = FIXTURES / "finder-v042-doctoral-intake.json"
ENHANCED_INTAKE = FIXTURES / "finder-v042-enhanced-intake.json"
SYSTEMATIC_INTAKE = FIXTURES / "finder-v042-systematic-intake.json"
POLICY_CORPUS = FIXTURES / "finder-v042-policy-corpus.json"
SEMANTIC_CORPUS = FIXTURES / "finder-v042-semantic-corpus.json"
JOURNAL_PROFILE = PLUGIN / "shared" / "journal-profile.json"
SOURCE_POLICIES = PLUGIN / "shared" / "source-policies.json"
PROTOCOL_SCHEMA = PLUGIN / "shared" / "search-protocol.schema.json"
PLUGIN_MANIFEST = PLUGIN / ".codex-plugin" / "plugin.json"
FINDER_MANIFEST = FINDER_ROOT / "manifest.yaml"


def run_cli(
    *arguments: str,
    timeout: int = 60,
) -> subprocess.CompletedProcess[str]:
    environment = dict(os.environ)
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run(
        [sys.executable, str(FINDER), *arguments],
        cwd=PLUGIN,
        text=True,
        capture_output=True,
        timeout=timeout,
        check=False,
        env=environment,
    )


def run_profile_tool(*arguments: str) -> subprocess.CompletedProcess[str]:
    environment = dict(os.environ)
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run(
        [sys.executable, str(PROFILE_TOOL), *arguments],
        cwd=PLUGIN,
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
        env=environment,
    )


def load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise AssertionError(f"expected a JSON object: {path}")
    return value


def write_json(path: Path, value: dict[str, Any]) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def normalize_doi(value: str) -> str:
    return re.sub(
        r"^https?://(?:dx\.)?doi\.org/",
        "",
        str(value or "").strip().casefold(),
    ).rstrip(".,;)")


def row_by_doi(rows: list[dict[str, str]], doi: str) -> dict[str, str]:
    matches = [row for row in rows if normalize_doi(row.get("doi", "")) == doi]
    if len(matches) != 1:
        raise AssertionError(f"expected one row for {doi}, found {len(matches)}")
    return matches[0]


def normalized_decision(row: dict[str, str]) -> str:
    return row.get("decision", "").strip().casefold().replace("_", "-")


def strategy_name(protocol: dict[str, Any]) -> str:
    strategy = protocol.get("source_strategy")
    if isinstance(strategy, str):
        return strategy
    if isinstance(strategy, dict):
        return str(strategy.get("name") or strategy.get("strategy") or "")
    return ""


def coverage_claim(protocol: dict[str, Any]) -> str:
    strategy = protocol.get("source_strategy")
    if isinstance(strategy, dict):
        return str(strategy.get("coverage_claim") or "")
    return str(protocol.get("coverage_claim") or "")


def plan(intake: Path, output: Path) -> dict[str, Any]:
    completed = run_cli("plan", "--intake", str(intake), "--output-dir", str(output))
    if completed.returncode != 0:
        raise AssertionError(
            f"Finder plan failed for {intake.name}.\n"
            f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
        )
    return load_json(output / "search-protocol.json")


def confirm_resolved(output: Path) -> dict[str, Any]:
    completed = run_cli(
        "confirm", "--output-dir", str(output), "--choice", "resolved"
    )
    if completed.returncode != 0:
        raise AssertionError(
            f"Finder confirmation failed.\nstdout:\n{completed.stdout}\n"
            f"stderr:\n{completed.stderr}"
        )
    return load_json(output / "search-protocol.json")


def execute_frozen(intake: Path, corpus: Path, output: Path) -> dict[str, Any]:
    protocol = plan(intake, output)
    open_questions = [
        item
        for item in protocol.get("scope_review", {}).get("questions", [])
        if item.get("status") == "open"
    ]
    if open_questions:
        raise AssertionError(
            "fully specified evaluator intake unexpectedly requires answers: "
            + ", ".join(str(item.get("id")) for item in open_questions)
        )
    confirm_resolved(output)
    completed = run_cli(
        "run",
        "--output-dir",
        str(output),
        "--offline-fixture",
        str(corpus),
        "--skip-download",
        timeout=90,
    )
    if completed.returncode != 0:
        raise AssertionError(
            f"Finder frozen run failed.\nstdout:\n{completed.stdout}\n"
            f"stderr:\n{completed.stderr}"
        )
    return load_json(output / "search-protocol.json")


def policy_intake() -> dict[str, Any]:
    payload = load_json(DOCTORAL_INTAKE)
    payload.update(
        {
            "research_question": (
                "Which experimentally validated thermal-management controls improve "
                "lithium-ion battery pack temperature uniformity?"
            ),
            "research_purpose": "engineering-review",
            "battery_chemistries": ["lithium-ion"],
            "system_levels": ["pack"],
            "operating_conditions": ["thermal management"],
            "interventions": ["thermal management control"],
            "outcomes": ["temperature uniformity"],
            "evidence_types": ["experimental validation"],
            "study_designs": ["bench experiment"],
            "inclusion_criteria": ["Research Article", "pack experiment"],
            "exclusion_criteria": ["Review", "Conference Paper"],
            "year_range": {"from": 2020, "to": 2026},
            "concept_groups": {
                "required": [
                    {
                        "name": "battery",
                        "terms": ["lithium-ion battery", "battery pack"],
                    },
                    {
                        "name": "thermal-management",
                        "terms": ["thermal management"],
                    },
                ],
                "optional": [
                    {
                        "name": "outcome",
                        "terms": ["temperature uniformity"],
                    }
                ],
                "exclude": [],
            },
            "ranking": "composite",
            "pagination": {"limit": 100, "per_page": 100, "max_pages": 1},
            "assumptions": [],
            "unresolved_questions": [],
        }
    )
    return payload


class FinderV042PromptAndPresentationTests(unittest.TestCase):
    def test_vague_doctoral_request_produces_a_real_scope_draft(self) -> None:
        with tempfile.TemporaryDirectory(prefix="finder-v042-vague-") as directory:
            output = Path(directory) / "output"
            protocol = plan(VAGUE_INTAKE, output)

            self.assertEqual("1.2", protocol.get("protocol_version"))
            self.assertEqual("draft", protocol.get("status"))
            self.assertEqual("orientation", protocol.get("research_purpose"))
            questions = protocol["scope_review"]["questions"]
            self.assertGreaterEqual(len(questions), 3)
            self.assertLessEqual(len(questions), 5)
            self.assertTrue(all(item.get("status") == "open" for item in questions))
            self.assertTrue(protocol.get("compiled_queries"))
            compiled = " ".join(protocol["compiled_queries"]).casefold()
            self.assertNotRegex(compiled, r"low[- ]temperature|heating|preheating")
            self.assertEqual("broad-ranked", protocol["journal_scope"]["preset"])
            self.assertEqual("ranking-only", protocol["journal_scope"]["filter_mode"])

            visible = "\n".join(
                (output / name).read_text(encoding="utf-8")
                for name in ("00-intake.md", "01-search-plan.md")
            )
            self.assertIn("我的博士研究想做锂离子电池方向", visible)
            self.assertNotIn("台账", visible)

    def test_real_doctoral_boundary_is_preserved_without_generic_question_quota(self) -> None:
        with tempfile.TemporaryDirectory(prefix="finder-v042-doctoral-") as directory:
            output = Path(directory) / "output"
            protocol = plan(DOCTORAL_INTAKE, output)

            self.assertEqual("core-evidence", protocol.get("research_purpose"))
            self.assertEqual({"from": 2020, "to": 2026}, protocol["year_range"])
            self.assertEqual(["pack"], protocol["system_levels"])
            self.assertEqual(["AC internal heating"], protocol["interventions"])
            self.assertEqual(
                ["energy consumption", "heating rate", "temperature uniformity"],
                protocol["outcomes"],
            )
            self.assertEqual([], protocol["scope_review"]["questions"])
            self.assertEqual("core-engineering", protocol["journal_scope"]["preset"])
            self.assertEqual("enhanced", strategy_name(protocol))

            visible = "\n".join(
                (output / name).read_text(encoding="utf-8")
                for name in ("00-intake.md", "01-search-plan.md")
            )
            for term in ("聚焦核心证据", "核心与工程重点期刊范围", "增强检索"):
                self.assertIn(term, visible)
            for internal_term in ("core-evidence", "core-engineering"):
                self.assertNotIn(internal_term, visible)
            self.assertNotIn("台账", visible)

    def test_quick_plan_displays_source_roles_and_non_systematic_coverage(self) -> None:
        with tempfile.TemporaryDirectory(prefix="finder-v042-quick-role-") as directory:
            output = Path(directory) / "output"
            protocol = plan(VAGUE_INTAKE, output)

            self.assertEqual("quick", strategy_name(protocol))
            claim = coverage_claim(protocol)
            self.assertRegex(
                claim.casefold(),
                r"不代表系统查全|非系统|not (?:a )?systematic|non-systematic",
            )
            roles = protocol.get("source_roles", [])
            openalex = [item for item in roles if item.get("source") == "OpenAlex"]
            crossref = [item for item in roles if item.get("source") == "Crossref"]
            self.assertTrue(openalex)
            self.assertTrue(crossref)
            self.assertTrue(any("discovery" in str(item.get("role")) for item in openalex))
            self.assertTrue(
                any("verification" in str(item.get("role")) for item in crossref)
            )

            visible = "\n".join(
                (output / name).read_text(encoding="utf-8")
                for name in ("00-intake.md", "01-search-plan.md")
            )
            self.assertIn("OpenAlex", visible)
            self.assertIn("Crossref", visible)
            self.assertRegex(
                visible.casefold(),
                r"不代表系统查全|非系统|not (?:a )?systematic|non-systematic",
            )
            self.assertNotIn("协议", visible)
            self.assertNotIn("protocol", visible.casefold())

    def test_finder_user_facing_material_never_calls_the_paper_list_a_taizhang(self) -> None:
        paths = [FINDER_ROOT / "SKILL.md", *sorted((FINDER_ROOT / "references").rglob("*.md"))]
        offenders = [
            str(path.relative_to(ROOT))
            for path in paths
            if "台账" in path.read_text(encoding="utf-8")
        ]
        self.assertFalse(offenders, f"user-visible Finder wording contains 台账: {offenders}")


class FinderV042JournalPolicyTests(unittest.TestCase):
    def run_policy_case(
        self,
        root: Path,
        *,
        name: str,
        payload: dict[str, Any],
    ) -> tuple[dict[str, Any], list[dict[str, str]]]:
        intake = root / f"{name}.json"
        output = root / name
        write_json(intake, payload)
        protocol = execute_frozen(intake, POLICY_CORPUS, output)
        return protocol, read_csv(output / "02-paper-ledger.csv")

    def test_legacy_journal_modes_map_to_presets_and_keep_filtering_behavior(self) -> None:
        with tempfile.TemporaryDirectory(prefix="finder-v042-legacy-pool-") as directory:
            root = Path(directory)
            results: dict[str, tuple[dict[str, Any], list[dict[str, str]]]] = {}
            for mode in ("strict-only", "strict-and-supplement"):
                payload = policy_intake()
                payload.pop("journal_scope_preset", None)
                payload.pop("source_strategy", None)
                payload["journal_pool_mode"] = mode
                payload["source_roles"] = [
                    {
                        "source": "OpenAlex",
                        "tier": "T1",
                        "role": "primary",
                        "required": True,
                    },
                    {
                        "source": "Crossref",
                        "tier": "T1",
                        "role": "verification",
                        "required": False,
                    },
                ]
                results[mode] = self.run_policy_case(
                    root, name=mode.replace("-", "_"), payload=payload
                )

            strict_protocol, strict_rows = results["strict-only"]
            engineering_protocol, engineering_rows = results["strict-and-supplement"]
            self.assertEqual("core-top", strict_protocol["journal_scope"]["preset"])
            self.assertEqual(
                "core-engineering", engineering_protocol["journal_scope"]["preset"]
            )
            self.assertEqual(
                "include",
                normalized_decision(row_by_doi(strict_rows, "10.4242/finder.v042.strict")),
            )
            supplement_strict = row_by_doi(
                strict_rows, "10.4242/finder.v042.supplement"
            )
            self.assertEqual("exclude", normalized_decision(supplement_strict))
            self.assertRegex(
                (supplement_strict.get("reason_code", "") + supplement_strict.get("decision_reason", "")).casefold(),
                r"strict|journal|profile|pool",
            )
            self.assertEqual(
                "include",
                normalized_decision(
                    row_by_doi(engineering_rows, "10.4242/finder.v042.supplement")
                ),
            )

    def test_broad_ranked_keeps_outside_profile_research_but_not_hard_gate_failures(self) -> None:
        with tempfile.TemporaryDirectory(prefix="finder-v042-broad-") as directory:
            root = Path(directory)
            payload = policy_intake()
            payload["journal_scope_preset"] = "broad-ranked"
            payload["source_strategy"] = "quick"
            payload.pop("journal_pool_mode", None)
            payload.pop("source_roles", None)
            protocol, rows = self.run_policy_case(root, name="broad", payload=payload)

            self.assertEqual("broad-ranked", protocol["journal_scope"]["preset"])
            self.assertEqual("ranking-only", protocol["journal_scope"]["filter_mode"])
            outside = row_by_doi(rows, "10.4242/finder.v042.outside")
            warning = row_by_doi(rows, "10.4242/finder.v042.warning")
            retracted = row_by_doi(rows, "10.4242/finder.v042.retracted")

            self.assertEqual("include", normalized_decision(outside))
            self.assertIn(
                outside.get("journal_tier", ""),
                {"outside-profile", "outside-pool"},
            )
            self.assertGreaterEqual(float(outside.get("rank_score") or 0), 0.0)
            self.assertEqual("exclude", normalized_decision(warning))
            self.assertRegex(
                (warning.get("reason_code", "") + warning.get("decision_reason", "")).casefold(),
                r"warning",
            )
            self.assertEqual("exclude", normalized_decision(retracted))
            self.assertRegex(
                (retracted.get("publication_status", "") + retracted.get("decision_reason", "")).casefold(),
                r"retract",
            )


class FinderV042SourceCoverageTests(unittest.TestCase):
    def test_enhanced_semantic_scholar_reports_independent_discovery_additions(self) -> None:
        with tempfile.TemporaryDirectory(prefix="finder-v042-semantic-") as directory:
            output = Path(directory) / "output"
            protocol = execute_frozen(ENHANCED_INTAKE, SEMANTIC_CORPUS, output)
            self.assertEqual("enhanced", strategy_name(protocol))

            status = load_json(output / "07-source-status.json")
            semantic_entries = [
                item
                for item in status.get("sources", [])
                if item.get("source") == "Semantic Scholar"
            ]
            self.assertEqual(1, len(semantic_entries), semantic_entries)
            semantic = semantic_entries[0]
            self.assertEqual("success", semantic.get("status"))
            self.assertEqual(2, int(semantic.get("hits", -1)))
            self.assertEqual(1, int(semantic.get("unique_additions", -1)))

            verification = [
                item
                for item in status.get("sources", [])
                if item.get("source") == "Crossref"
                and "verification" in str(item.get("role", ""))
            ]
            self.assertTrue(verification)
            self.assertTrue(
                all(int(item.get("unique_additions", -1)) == 0 for item in verification)
            )

            rows = read_csv(output / "02-paper-ledger.csv")
            shared = row_by_doi(rows, "10.4242/finder.v042.shared")
            independent = row_by_doi(rows, "10.4242/finder.v042.semantic-only")
            self.assertIn("OpenAlex", shared.get("source", ""))
            self.assertIn("Semantic Scholar", shared.get("source", ""))
            self.assertIn("Semantic Scholar", independent.get("source", ""))
            self.assertEqual(3, len({normalize_doi(row.get("doi", "")) for row in rows}))

    def test_systematic_public_sources_without_wos_or_scopus_are_limited(self) -> None:
        with tempfile.TemporaryDirectory(prefix="finder-v042-systematic-") as directory:
            output = Path(directory) / "output"
            protocol = execute_frozen(SYSTEMATIC_INTAKE, SEMANTIC_CORPUS, output)
            self.assertEqual("systematic", strategy_name(protocol))

            state = load_json(output / "run-state.json")
            self.assertEqual("complete-with-limitations", state.get("state"))
            limitations = " ".join(str(item) for item in state.get("limitations", []))
            self.assertRegex(limitations, r"(?i)WoS|Scopus|professional database")

            source_status = load_json(output / "07-source-status.json")
            sources = source_status.get("sources", [])
            wos = [item for item in sources if "wos" in str(item.get("source", "")).casefold()]
            scopus = [
                item for item in sources if "scopus" in str(item.get("source", "")).casefold()
            ]
            self.assertTrue(wos, sources)
            self.assertTrue(scopus, sources)
            allowed_absent = {"not-configured", "not-provided", "skipped"}
            self.assertTrue(all(item.get("status") in allowed_absent for item in wos + scopus))

            manifest = load_json(output / "06-search-manifest.json")
            completion = manifest.get("completion", {})
            self.assertEqual("complete-with-limitations", completion.get("state"))
            visible = "\n".join(
                (output / name).read_text(encoding="utf-8")
                for name in ("00-intake.md", "01-search-plan.md", "05-tryout-feedback.md")
            )
            self.assertRegex(
                visible.casefold(),
                r"带限制|limited systematic|不得声称系统查全|not complete database recall",
            )
            self.assertNotIn("台账", visible)


class FinderV042DeterminismAndPublicationTests(unittest.TestCase):
    def test_search_protocol_12_is_byte_deterministic(self) -> None:
        with tempfile.TemporaryDirectory(prefix="finder-v042-determinism-") as directory:
            root = Path(directory)
            outputs = [root / "first", root / "second"]
            documents = [plan(DOCTORAL_INTAKE, output) for output in outputs]
            self.assertEqual("1.2", documents[0].get("protocol_version"))
            self.assertEqual(documents[0].get("protocol_id"), documents[1].get("protocol_id"))
            self.assertEqual(
                (outputs[0] / "search-protocol.json").read_bytes(),
                (outputs[1] / "search-protocol.json").read_bytes(),
            )
            self.assertEqual(
                (outputs[0] / "00-intake.md").read_bytes(),
                (outputs[1] / "00-intake.md").read_bytes(),
            )
            self.assertEqual(
                (outputs[0] / "01-search-plan.md").read_bytes(),
                (outputs[1] / "01-search-plan.md").read_bytes(),
            )

            for output in outputs:
                confirm_resolved(output)
            confirmed = [
                (output / "search-protocol.json").read_bytes() for output in outputs
            ]
            self.assertEqual(confirmed[0], confirmed[1])
            self.assertEqual(
                hashlib.sha256(confirmed[0]).hexdigest(),
                hashlib.sha256(confirmed[1]).hexdigest(),
            )

    def test_release_profiles_and_source_strategies_are_publishable(self) -> None:
        validated = run_profile_tool("validate", "--profile", str(JOURNAL_PROFILE))
        self.assertEqual(0, validated.returncode, validated.stderr or validated.stdout)
        profile_report = json.loads(validated.stdout)
        self.assertTrue(profile_report.get("valid"), profile_report)
        self.assertEqual(
            profile_report.get("profile_hash"), profile_report.get("stored_profile_hash")
        )
        self.assertNotRegex(str(profile_report.get("profile_hash")), r"0{64}$")

        policies = load_json(SOURCE_POLICIES)["strategies"]
        self.assertEqual({"quick", "enhanced", "systematic"}, set(policies))
        self.assertRegex(policies["quick"]["coverage_claim"], r"不代表系统查全|非系统")
        enhanced_semantic = [
            item
            for item in policies["enhanced"]["sources"]
            if item["source"] == "Semantic Scholar" and item["role"] == "discovery"
        ]
        self.assertEqual(1, len(enhanced_semantic))
        self.assertTrue(enhanced_semantic[0]["counts_discovery_contribution"])
        verification = [
            item
            for item in policies["enhanced"]["sources"]
            if item["source"] == "Crossref" and item["role"] == "metadata-verification"
        ]
        self.assertEqual(1, len(verification))
        self.assertFalse(verification[0]["counts_discovery_contribution"])
        self.assertRegex(
            policies["systematic"]["coverage_claim"], r"WoS|Scopus"
        )

        protocol_schema = load_json(PROTOCOL_SCHEMA)
        preset_enum = set(
            protocol_schema["$defs"]["journalScope"]["properties"]["preset"]["enum"]
        )
        self.assertEqual(
            {"core-top", "core-engineering", "broad-ranked", "custom"},
            preset_enum,
        )

        plugin = load_json(PLUGIN_MANIFEST)
        self.assertEqual("0.4.6", plugin.get("version"))
        finder_manifest = FINDER_MANIFEST.read_text(encoding="utf-8")
        self.assertRegex(finder_manifest, r"(?m)^version:\s*0\.4\.6\s*$")

    def test_public_finder_files_have_no_client_or_secret_leaks(self) -> None:
        paths = [
            FINDER_ROOT / "SKILL.md",
            FINDER_ROOT / "manifest.yaml",
            FINDER_ROOT / "agents" / "openai.yaml",
            *sorted((FINDER_ROOT / "references").rglob("*.md")),
            JOURNAL_PROFILE,
            PLUGIN / "shared" / "journal-profile.schema.json",
            SOURCE_POLICIES,
            PLUGIN / "shared" / "source-policies.schema.json",
            PROTOCOL_SCHEMA,
        ]
        corpus = "\n".join(path.read_text(encoding="utf-8") for path in paths)
        checks = {
            "private key material": r"-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----",
            "credential assignment": r"(?i)(?:api[_-]?key|password|secret|access[_-]?token)\s*[:=]\s*['\"][^'\"]+",
            "email address": r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b",
            "local absolute path": r"(?:/Users/|/Volumes/|[A-Za-z]:\\Users\\)",
            "private workspace": r"(?i)ai-fuse-solutions|cqulab(?:\.top)?|server_ops",
            "client-specific wording": r"(?i)\b(?:client|customer)\b|课题组|客户|老师",
            "faculty profile": r"(?i)faculty\.[a-z0-9.-]+|faculty[-_ ]profile",
            "dated internal note": r"docs/20\d{2}-\d{2}-\d{2}-",
        }
        failures = [label for label, pattern in checks.items() if re.search(pattern, corpus)]
        self.assertFalse(failures, f"publication privacy findings: {failures}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
