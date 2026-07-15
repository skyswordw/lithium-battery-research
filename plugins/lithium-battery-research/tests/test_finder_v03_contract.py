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


ROOT = Path(__file__).resolve().parents[3]
PLUGIN = ROOT / "plugins" / "lithium-battery-research"
FINDER_ROOT = PLUGIN / "skills" / "finder"
FINDER = FINDER_ROOT / "scripts" / "finder.py"
PROTOCOL_SCHEMA = PLUGIN / "shared" / "search-protocol.schema.json"
MANIFEST = FINDER_ROOT / "manifest.yaml"
FIXTURES = PLUGIN / "tests" / "fixtures"
PROFILE = PLUGIN / "shared" / "journal-pool.csv"
WARNINGS = PLUGIN / "shared" / "warning-journals.csv"


def run_cli(
    *arguments: str,
    timeout: int = 60,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(FINDER), *arguments],
        cwd=PLUGIN,
        text=True,
        capture_output=True,
        timeout=timeout,
        check=False,
        env=env,
    )


def top_level_help() -> str:
    completed = run_cli("--help")
    if completed.returncode != 0:
        raise AssertionError(completed.stderr or completed.stdout)
    return completed.stdout


class FinderV03RouterContractTests(unittest.TestCase):
    def test_manifest_declares_core_and_on_demand_workflows(self) -> None:
        text = MANIFEST.read_text(encoding="utf-8")
        plugin_version = json.loads(
            (PLUGIN / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8")
        )["version"]
        self.assertRegex(text, rf"(?m)^version:\s*{re.escape(plugin_version)}\s*$")
        for path in (
            "references/core/protocol-and-gates.md",
            "references/core/tools-and-operations.md",
            "references/workflows/quick-search.md",
            "references/workflows/systematic-search.md",
            "references/workflows/import-and-screen.md",
            "references/workflows/recall-and-gap-check.md",
        ):
            self.assertIn(path, text)
            self.assertTrue((FINDER_ROOT / path).is_file(), path)

    def test_protocol_schema_exposes_search_protocol_1_contract(self) -> None:
        if not PROTOCOL_SCHEMA.exists():
            self.skipTest("Search Protocol 1 schema implementation has not been merged")
        schema = json.loads(PROTOCOL_SCHEMA.read_text(encoding="utf-8"))
        properties = schema["properties"]
        required = set(schema["required"])
        expected = {
            "protocol_version",
            "protocol_id",
            "status",
            "mode",
            "workflow",
            "research_question",
            "battery_chemistries",
            "materials",
            "system_levels",
            "operating_conditions",
            "interventions",
            "outcomes",
            "evidence_types",
            "study_designs",
            "inclusion_criteria",
            "exclusion_criteria",
            "year_range",
            "journal_pool_mode",
            "concept_groups",
            "compiled_queries",
            "source_roles",
            "seed_papers",
            "ranking",
            "pagination",
            "stopping",
            "input_files",
            "policy_versions",
            "assumptions",
            "unresolved_questions",
            "scope_review",
            "execution_plan",
            "date_range",
            "requested_downstream_stages",
            "confirmation",
        }
        self.assertTrue(expected.issubset(properties), sorted(expected - set(properties)))
        self.assertTrue(
            {
                "protocol_version",
                "protocol_id",
                "status",
                "mode",
                "workflow",
                "research_question",
                "concept_groups",
                "compiled_queries",
                "source_roles",
                "policy_versions",
                "confirmation",
            }.issubset(required)
        )
        self.assertEqual({"draft", "confirmed"}, set(properties["status"]["enum"]))
        self.assertEqual({"quick", "systematic", "import"}, set(properties["mode"]["enum"]))
        self.assertEqual("^sp1-[0-9a-f]{20}$", properties["protocol_id"]["pattern"])

    def test_cli_exposes_the_complete_protocol_lifecycle(self) -> None:
        help_text = top_level_help()
        if not re.search(r"\bplan\b", help_text):
            self.skipTest("Finder v0.3 CLI integration has not been merged")
        for command in (
            "plan",
            "revise",
            "confirm",
            "run",
            "resume",
            "review",
            "handoff",
            "validate",
        ):
            self.assertRegex(help_text, rf"\b{command}\b")
        option_contract = {
            "plan": ("--intake", "--output-dir"),
            "revise": ("--output-dir", "--answers"),
            "confirm": ("--output-dir", "--choice"),
            "run": ("--output-dir",),
            "resume": ("--output-dir",),
            "review": ("--output-dir", "--apply"),
            "handoff": ("--output-dir", "--stages"),
            "validate": ("--output-dir", "--completion"),
        }
        for command, options in option_contract.items():
            completed = run_cli(command, "--help")
            self.assertEqual(0, completed.returncode, completed.stderr)
            for option in options:
                self.assertIn(option, completed.stdout, f"{command} is missing {option}")


class FinderV03ProtocolLifecycleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not re.search(r"\bplan\b", top_level_help()):
            raise unittest.SkipTest("Finder v0.3 CLI integration has not been merged")

    def guarded_environment(self, root: Path) -> tuple[dict[str, str], Path]:
        guard = root / "network-guard"
        guard.mkdir()
        marker = guard / "network-attempted.txt"
        (guard / "sitecustomize.py").write_text(
            """import os
import pathlib
import socket

def blocked(address, *args, **kwargs):
    pathlib.Path(os.environ[\"FINDER_NETWORK_MARKER\"]).write_text(str(address), encoding=\"utf-8\")
    raise RuntimeError(\"network disabled by Finder v0.3 contract test\")

socket.create_connection = blocked
""",
            encoding="utf-8",
        )
        environment = dict(os.environ)
        environment["FINDER_NETWORK_MARKER"] = str(marker)
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        environment["PYTHONPATH"] = os.pathsep.join(
            item for item in (str(guard), environment.get("PYTHONPATH", "")) if item
        )
        return environment, marker

    def test_quick_plan_is_draft_then_explicitly_confirmed_and_byte_stable(self) -> None:
        intake = FIXTURES / "finder-v03-quick-intake.json"
        with tempfile.TemporaryDirectory(prefix="finder-v03-quick-plan-") as directory:
            root = Path(directory)
            protocols = []
            for name in ("first", "second"):
                output = root / name
                completed = run_cli("plan", "--intake", str(intake), "--output-dir", str(output))
                self.assertEqual(0, completed.returncode, completed.stderr or completed.stdout)
                path = output / "search-protocol.json"
                self.assertTrue(path.is_file())
                protocols.append(path)
            first = json.loads(protocols[0].read_text(encoding="utf-8"))
            self.assertEqual("1.2", first["protocol_version"])
            self.assertRegex(first["protocol_id"], r"^sp1-[0-9a-f]{20}$")
            self.assertEqual("draft", first["status"])
            self.assertIsNone(first["confirmation"])
            self.assertTrue(first["assumptions"])
            self.assertTrue(first["unresolved_questions"])
            self.assertEqual(
                [
                    '("Li-ion battery" OR "lithium-ion battery") AND ("cold start" OR "low temperature")',
                    '("Li-ion battery" OR "lithium-ion battery") AND ("cold start" OR "low temperature") AND ("internal heating" OR "pulse heating")',
                ],
                first["compiled_queries"],
            )
            self.assertNotIn("review", " ".join(first["compiled_queries"]).casefold())
            self.assertEqual(protocols[0].read_bytes(), protocols[1].read_bytes())

            for output in (root / "first", root / "second"):
                confirmed = run_cli(
                    "confirm",
                    "--output-dir",
                    str(output),
                    "--choice",
                    "defaults",
                )
                self.assertEqual(0, confirmed.returncode, confirmed.stderr or confirmed.stdout)
            first_confirmed = json.loads(protocols[0].read_text(encoding="utf-8"))
            self.assertEqual("confirmed", first_confirmed["status"])
            self.assertEqual("explicit", first_confirmed["confirmation"]["kind"])
            self.assertEqual("defaults", first_confirmed["confirmation"]["choice"])
            self.assertEqual(protocols[0].read_bytes(), protocols[1].read_bytes())

    def test_unresolved_systematic_protocol_cannot_confirm_or_search(self) -> None:
        intake = FIXTURES / "finder-v03-systematic-unresolved-intake.json"
        with tempfile.TemporaryDirectory(prefix="finder-v03-unresolved-") as directory:
            root = Path(directory)
            output = root / "output"
            planned = run_cli("plan", "--intake", str(intake), "--output-dir", str(output))
            self.assertEqual(0, planned.returncode, planned.stderr or planned.stdout)
            protocol_path = output / "search-protocol.json"
            protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
            self.assertEqual("draft", protocol["status"])
            self.assertIsNone(protocol["confirmation"])
            self.assertTrue(protocol["unresolved_questions"])

            confirmed = run_cli(
                "confirm", "--output-dir", str(output), "--choice", "resolved"
            )
            self.assertNotEqual(0, confirmed.returncode)
            self.assertRegex((confirmed.stderr + confirmed.stdout).casefold(), r"unresolved|confirm")

            environment, marker = self.guarded_environment(root)
            executed = run_cli(
                "run",
                "--output-dir",
                str(output),
                timeout=15,
                env=environment,
            )
            self.assertNotEqual(0, executed.returncode)
            self.assertFalse(marker.exists(), "systematic gate contacted a network endpoint")
            unchanged = json.loads(protocol_path.read_text(encoding="utf-8"))
            self.assertEqual("draft", unchanged["status"])

    def test_systematic_confirmation_is_invalidated_by_protocol_mutation(self) -> None:
        intake = FIXTURES / "finder-v03-systematic-intake.json"
        with tempfile.TemporaryDirectory(prefix="finder-v03-mutation-") as directory:
            root = Path(directory)
            output = root / "output"
            planned = run_cli("plan", "--intake", str(intake), "--output-dir", str(output))
            self.assertEqual(0, planned.returncode, planned.stderr or planned.stdout)
            confirmed = run_cli(
                "confirm", "--output-dir", str(output), "--choice", "resolved"
            )
            self.assertEqual(0, confirmed.returncode, confirmed.stderr or confirmed.stdout)
            protocol_path = output / "search-protocol.json"
            protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
            self.assertEqual("confirmed", protocol["status"])
            self.assertEqual("explicit", protocol["confirmation"]["kind"])
            original_id = protocol["protocol_id"]

            protocol["year_range"]["from"] = 2019
            protocol_path.write_text(
                json.dumps(protocol, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            environment, marker = self.guarded_environment(root)
            executed = run_cli(
                "run",
                "--output-dir",
                str(output),
                timeout=15,
                env=environment,
            )
            self.assertNotEqual(0, executed.returncode)
            self.assertFalse(marker.exists(), "mutated protocol contacted a network endpoint")
            self.assertIn(original_id, protocol_path.read_text(encoding="utf-8"))

    def test_import_protocol_runs_offline_and_completion_validation_is_read_only(self) -> None:
        with tempfile.TemporaryDirectory(prefix="finder-v03-import-life-") as directory:
            root = Path(directory)
            output = root / "output"
            intake_path = root / "intake.json"
            intake = {
                "mode": "import",
                "workflow": "import-and-screen",
                "research_question": "Which low-temperature battery heating records are Research Articles?",
                "battery_chemistries": ["lithium-ion"],
                "system_levels": ["cell", "pack"],
                "operating_conditions": ["low temperature"],
                "interventions": ["battery heating"],
                "outcomes": ["heating rate", "temperature uniformity"],
                "evidence_types": ["experimental validation"],
                "study_designs": ["experimental research"],
                "inclusion_criteria": ["Research Article"],
                "exclusion_criteria": ["Review"],
                "year_range": {"from": 2020, "to": 2025},
                "concept_groups": {
                    "required": [
                        {"name": "battery", "terms": ["lithium-ion battery", "battery"]},
                        {"name": "condition", "terms": ["low temperature", "subzero"]},
                    ],
                    "optional": [
                        {"name": "heating", "terms": ["battery heating", "pulse heating"]}
                    ],
                    "exclude": [{"name": "review", "terms": ["review"]}],
                },
                "source_roles": [
                    {"source": "User import", "tier": "T3", "role": "import", "required": True}
                ],
                "input_files": [str(FIXTURES / "finder-v03-scopus-import.csv")],
                "journal_profile": str(PROFILE),
                "warning_profile": str(WARNINGS),
                "unresolved_questions": [],
            }
            intake_path.write_text(
                json.dumps(intake, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            planned = run_cli("plan", "--intake", str(intake_path), "--output-dir", str(output))
            self.assertEqual(0, planned.returncode, planned.stderr or planned.stdout)
            confirmed = run_cli(
                "confirm", "--output-dir", str(output), "--choice", "resolved"
            )
            self.assertEqual(0, confirmed.returncode, confirmed.stderr or confirmed.stdout)

            environment, marker = self.guarded_environment(root)
            executed = run_cli(
                "run",
                "--output-dir",
                str(output),
                "--skip-download",
                timeout=30,
                env=environment,
            )
            self.assertEqual(0, executed.returncode, executed.stderr or executed.stdout)
            self.assertFalse(marker.exists(), "import-only protocol contacted a network endpoint")

            state_path = output / "run-state.json"
            state_bytes = state_path.read_bytes()
            state = json.loads(state_bytes)
            self.assertEqual("1.0", state["schema_version"])
            self.assertRegex(state["protocol_id"], r"^sp1-[0-9a-f]{20}$")
            self.assertRegex(state["protocol_hash"], r"^[0-9a-f]{64}$")
            self.assertIn(
                state["state"],
                {
                    "review-required",
                    "complete",
                    "complete-with-limitations",
                    "incomplete",
                },
            )
            self.assertTrue(
                {"limitations", "review_reasons", "errors", "history"}.issubset(state)
            )
            source_status = json.loads((output / "07-source-status.json").read_text(encoding="utf-8"))
            allowed = {
                "success",
                "zero-results",
                "partial",
                "failed",
                "skipped",
                "not-configured",
            }
            self.assertTrue(source_status["sources"])
            self.assertTrue(all(item["status"] in allowed for item in source_status["sources"]))
            self.assertTrue(all(isinstance(item["errors"], list) for item in source_status["sources"]))

            validated = run_cli("validate", "--output-dir", str(output), "--completion")
            self.assertIn(validated.returncode, {0, 2}, validated.stderr or validated.stdout)
            report = json.loads(validated.stdout)
            self.assertTrue(report["valid"])
            self.assertEqual(state["state"], report["completion"])
            self.assertEqual(state_bytes, state_path.read_bytes())


class FinderV03FrozenCorpusExecutionTests(unittest.TestCase):
    def execute(self, output_dir: Path) -> None:
        completed = run_cli(
            "run",
            "--mode",
            "quick",
            "--query",
            "low-temperature lithium-ion battery heating",
            "--confirm-scope",
            "--input",
            str(FIXTURES / "finder-v03-import.csv"),
            "--offline-fixture",
            str(FIXTURES / "finder-v03-openalex.json"),
            "--journal-profile",
            str(PROFILE),
            "--warning-profile",
            str(WARNINGS),
            "--from-year",
            "2020",
            "--to-year",
            "2025",
            "--skip-download",
            "--output-dir",
            str(output_dir),
        )
        self.assertEqual(
            0,
            completed.returncode,
            f"stdout:\n{completed.stdout}\nstderr:\n{completed.stderr}",
        )

    def test_frozen_corpus_is_executable_and_validates_offline(self) -> None:
        with tempfile.TemporaryDirectory(prefix="finder-v03-corpus-") as directory:
            output = Path(directory) / "output"
            self.execute(output)
            validation = run_cli("validate", "--output-dir", str(output))
            self.assertEqual(0, validation.returncode, validation.stderr or validation.stdout)
            result = json.loads(validation.stdout)
            self.assertTrue(result["valid"])
            with (output / "02-paper-ledger.csv").open(encoding="utf-8", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertGreaterEqual(len(rows), 9)
            self.assertTrue(all(row["schema_version"] == "2.0" for row in rows))

    def test_frozen_corpus_produces_a_stable_ledger(self) -> None:
        with tempfile.TemporaryDirectory(prefix="finder-v03-determinism-") as directory:
            root = Path(directory)
            first = root / "first"
            second = root / "second"
            self.execute(first)
            self.execute(second)
            def canonical_ledger(path: Path) -> bytes:
                with path.open(encoding="utf-8", newline="") as handle:
                    rows = list(csv.DictReader(handle))
                for row in rows:
                    row["retrieved_at"] = "<run-time>"
                rows.sort(key=lambda row: row["record_id"])
                return json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()

            first_bytes = canonical_ledger(first / "02-paper-ledger.csv")
            second_bytes = canonical_ledger(second / "02-paper-ledger.csv")
            self.assertEqual(
                hashlib.sha256(first_bytes).hexdigest(),
                hashlib.sha256(second_bytes).hexdigest(),
            )
            self.assertEqual(first_bytes, second_bytes)


if __name__ == "__main__":
    unittest.main(verbosity=2)
