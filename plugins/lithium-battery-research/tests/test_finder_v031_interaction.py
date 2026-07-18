from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PLUGIN = Path(__file__).resolve().parents[1]
FINDER_ROOT = PLUGIN / "skills" / "finder"
FINDER = FINDER_ROOT / "scripts" / "finder.py"
PROTOCOL_SCRIPT = FINDER_ROOT / "scripts" / "protocol.py"
FIXTURES = PLUGIN / "tests" / "fixtures"
VAGUE_INTAKE = FIXTURES / "finder-v031-vague-intake.json"
SCOPE_ANSWERS = FIXTURES / "finder-v031-scope-answers.json"

SPEC = importlib.util.spec_from_file_location("finder_protocol_v031", PROTOCOL_SCRIPT)
protocol = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
sys.modules[SPEC.name] = protocol
SPEC.loader.exec_module(protocol)


def run_cli(
    *arguments: str,
    timeout: int = 30,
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


class FinderV031ProtocolTests(unittest.TestCase):
    def intake(self) -> dict[str, object]:
        return json.loads(VAGUE_INTAKE.read_text(encoding="utf-8"))

    def answers(self) -> dict[str, object]:
        return json.loads(SCOPE_ANSWERS.read_text(encoding="utf-8"))["answers"]

    def test_vague_question_produces_five_question_draft_and_explicit_dates(self) -> None:
        planned = protocol.normalize_intake(self.intake(), base_dir=FIXTURES)
        self.assertEqual("1.2", planned["protocol_version"])
        self.assertEqual("draft", planned["status"])
        self.assertIsNone(planned["confirmation"])
        scope = planned["scope_review"]
        brief = protocol.research_brief_from_protocol(planned)
        self.assertIsNotNone(brief)
        self.assertEqual("needs-review", scope["state"])
        self.assertEqual(
            [
                "object-system",
                "intervention-mechanism",
                "outcome",
                "evidence-requirement",
                "exclusions",
            ],
            [item["id"] for item in brief["questions"]],
        )
        self.assertEqual(5, len(scope["questions"]))
        self.assertTrue(all(item["default"] for item in scope["questions"]))
        self.assertTrue(scope["risks"])
        self.assertTrue(planned["assumptions"])
        self.assertTrue(planned["unresolved_questions"])
        self.assertEqual({"from": 2022, "to": 2026}, planned["year_range"])
        self.assertEqual("2022-01-01", planned["date_range"]["from"])
        self.assertEqual("2026-12-31", planned["date_range"]["to"])
        self.assertIn("2026-07-14", planned["date_range"]["interpretation"])
        self.assertEqual([], planned["execution_plan"]["authorized_stages"])
        with self.assertRaises(protocol.ProtocolError):
            protocol.assert_runnable(planned)

    def test_default_quick_confirmation_preserves_assumptions_and_only_authorizes_finder(self) -> None:
        planned = protocol.normalize_intake(self.intake(), base_dir=FIXTURES)
        confirmed = protocol.confirm_protocol(planned, choice="defaults")
        self.assertEqual("confirmed", confirmed["status"])
        self.assertEqual("defaults-accepted", confirmed["scope_review"]["state"])
        self.assertEqual("explicit", confirmed["confirmation"]["kind"])
        self.assertEqual("defaults", confirmed["confirmation"]["choice"])
        self.assertTrue(confirmed["assumptions"])
        self.assertTrue(confirmed["unresolved_questions"])
        self.assertEqual(["finder"], confirmed["execution_plan"]["authorized_stages"])
        self.assertEqual(["finder"], confirmed["execution_plan"]["requested_stages"])
        protocol.assert_runnable(confirmed)

    def test_answered_scope_changes_protocol_and_compiled_queries(self) -> None:
        planned = protocol.normalize_intake(self.intake(), base_dir=FIXTURES)
        revised = protocol.revise_protocol(planned, self.answers())
        self.assertNotEqual(planned["protocol_id"], revised["protocol_id"])
        self.assertNotEqual(planned["compiled_queries"], revised["compiled_queries"])
        self.assertEqual("resolved", revised["scope_review"]["state"])
        self.assertTrue(all(item["status"] == "resolved" for item in revised["scope_review"]["questions"]))
        self.assertEqual([], revised["scope_review"]["risks"])
        self.assertEqual(["battery pack"], revised["system_levels"])
        self.assertEqual(["internal heating"], revised["interventions"])
        self.assertEqual(["energy consumption", "heating rate"], revised["outcomes"])
        self.assertEqual(["experimental research"], revised["study_designs"])
        self.assertFalse(
            any("provisional" in item.casefold() for item in revised["assumptions"]),
            "resolved scope must not retain a stale provisional-default assumption",
        )
        confirmed = protocol.confirm_protocol(revised, choice="resolved")
        self.assertEqual("resolved", confirmed["confirmation"]["choice"])
        self.assertEqual(["finder"], confirmed["execution_plan"]["authorized_stages"])
        protocol.assert_runnable(confirmed)

    def test_requested_downstream_work_remains_unauthorized_by_finder_confirmation(self) -> None:
        intake = self.intake()
        intake["requested_downstream_stages"] = ["reader", "citation", "downloader"]
        intake["pagination"] = {"limit": 500, "per_page": 100, "max_pages": 5}
        planned = protocol.normalize_intake(intake, base_dir=FIXTURES)
        execution = planned["execution_plan"]
        self.assertEqual("long", execution["duration_class"])
        self.assertEqual(
            ["finder", "citation", "downloader", "reader"],
            execution["requested_stages"],
        )
        self.assertEqual([], execution["authorized_stages"])
        confirmed = protocol.confirm_protocol(planned, choice="defaults")
        self.assertEqual(["finder"], confirmed["execution_plan"]["authorized_stages"])
        self.assertNotIn("reader", confirmed["execution_plan"]["authorized_stages"])
        self.assertNotIn("citation", confirmed["execution_plan"]["authorized_stages"])
        self.assertNotIn("downloader", confirmed["execution_plan"]["authorized_stages"])

    def test_scope_revision_rejects_unknown_question_ids(self) -> None:
        planned = protocol.normalize_intake(self.intake(), base_dir=FIXTURES)
        with self.assertRaises(protocol.ProtocolError):
            protocol.revise_protocol(planned, {"unlisted-boundary": ["anything"]})


class FinderV031CliGateTests(unittest.TestCase):
    def guarded_environment(self, root: Path) -> tuple[dict[str, str], Path]:
        guard = root / "network-guard"
        guard.mkdir()
        marker = guard / "network-attempted.txt"
        (guard / "sitecustomize.py").write_text(
            """import os
import pathlib
import socket

def blocked(address, *args, **kwargs):
    pathlib.Path(os.environ["FINDER_NETWORK_MARKER"]).write_text(str(address), encoding="utf-8")
    raise RuntimeError("network disabled by Finder v0.3.1 interaction test")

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

    def test_cli_exposes_v031_scope_and_handoff_lifecycle(self) -> None:
        completed = run_cli("--help")
        self.assertEqual(0, completed.returncode, completed.stderr)
        for command in ("plan", "revise", "confirm", "run", "handoff"):
            self.assertRegex(completed.stdout, rf"\b{command}\b")
        self.assertIn("--answers", run_cli("revise", "--help").stdout)
        self.assertIn("--choice", run_cli("confirm", "--help").stdout)
        self.assertIn("--stages", run_cli("handoff", "--help").stdout)

    def test_plan_and_rejected_run_contact_no_search_endpoint(self) -> None:
        with tempfile.TemporaryDirectory(prefix="finder-v031-cli-gate-") as directory:
            root = Path(directory)
            output = root / "output"
            environment, marker = self.guarded_environment(root)
            planned = run_cli(
                "plan",
                "--intake",
                str(VAGUE_INTAKE),
                "--output-dir",
                str(output),
                env=environment,
            )
            self.assertEqual(0, planned.returncode, planned.stderr or planned.stdout)
            document = json.loads((output / "search-protocol.json").read_text(encoding="utf-8"))
            self.assertEqual("draft", document["status"])
            self.assertFalse(marker.exists(), "planning contacted a search endpoint")

            rejected = run_cli(
                "run",
                "--output-dir",
                str(output),
                env=environment,
            )
            self.assertNotEqual(0, rejected.returncode)
            self.assertFalse(marker.exists(), "unconfirmed run contacted a search endpoint")

    def test_cli_defaults_and_resolved_choices_are_explicit_and_deterministic(self) -> None:
        with tempfile.TemporaryDirectory(prefix="finder-v031-cli-confirm-") as directory:
            root = Path(directory)
            defaults = root / "defaults"
            planned = run_cli(
                "plan", "--intake", str(VAGUE_INTAKE), "--output-dir", str(defaults)
            )
            self.assertEqual(0, planned.returncode, planned.stderr or planned.stdout)
            confirmed = run_cli(
                "confirm", "--output-dir", str(defaults), "--choice", "defaults"
            )
            self.assertEqual(0, confirmed.returncode, confirmed.stderr or confirmed.stdout)
            default_document = json.loads(
                (defaults / "search-protocol.json").read_text(encoding="utf-8")
            )
            self.assertEqual("defaults", default_document["confirmation"]["choice"])
            self.assertFalse((defaults / "workflow-consent.json").exists())

            resolved = root / "resolved"
            planned = run_cli(
                "plan", "--intake", str(VAGUE_INTAKE), "--output-dir", str(resolved)
            )
            self.assertEqual(0, planned.returncode, planned.stderr or planned.stdout)
            revised = run_cli(
                "revise",
                "--output-dir",
                str(resolved),
                "--answers",
                str(SCOPE_ANSWERS),
            )
            self.assertEqual(0, revised.returncode, revised.stderr or revised.stdout)
            confirmed = run_cli(
                "confirm", "--output-dir", str(resolved), "--choice", "resolved"
            )
            self.assertEqual(0, confirmed.returncode, confirmed.stderr or confirmed.stdout)
            resolved_document = json.loads(
                (resolved / "search-protocol.json").read_text(encoding="utf-8")
            )
            self.assertEqual("resolved", resolved_document["confirmation"]["choice"])
            self.assertNotEqual(default_document["protocol_id"], resolved_document["protocol_id"])
            self.assertNotEqual(
                default_document["compiled_queries"], resolved_document["compiled_queries"]
            )
            self.assertFalse((resolved / "workflow-consent.json").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
