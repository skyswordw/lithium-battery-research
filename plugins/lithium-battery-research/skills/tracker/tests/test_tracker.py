from __future__ import annotations

import csv
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from types import SimpleNamespace
from unittest import mock


TRACKER_DIR = Path(__file__).resolve().parents[1]
PLUGIN_DIR = TRACKER_DIR.parents[1]
TRACKER = TRACKER_DIR / "scripts" / "tracker.py"
FINDER = PLUGIN_DIR / "skills" / "finder" / "scripts" / "finder.py"
PROTOCOL = FINDER.with_name("protocol.py")


def load_module(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


FINDER_MODULE = load_module(FINDER, "tracker_test_finder")
TRACKER_MODULE = load_module(TRACKER, "tracker_test_tracker")
PROTOCOL_MODULE = load_module(PROTOCOL, "tracker_test_protocol")


class TrackerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.state = self.root / "state"
        self.profile = self.root / "journal-pool.csv"
        self.warnings = self.root / "warning-journals.csv"
        self.profile.write_text(
            "journal,issn,journal_tier,cas_zone_candidate,warning_status,active,topic_tags\n"
            "Joule,2542-4351,strict,2025-cas-major-zone-1-candidate,clear-through-2025,true,battery\n",
            encoding="utf-8",
        )
        self.warnings.write_text("journal,warning_year,warning_level\n", encoding="utf-8")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def record(self, title: str, doi: str, first_author: str = "A. Author", oa_status: str = "closed") -> dict[str, str]:
        record = FINDER_MODULE.default_record()
        record.update(
            title=title,
            doi=doi,
            authors=f"{first_author}; B. Author",
            first_author=first_author,
            journal="Joule",
            journal_issn_eissn="2542-4351",
            publication_date="2026-06-30",
            document_type="article",
            pool_tier="strict",
            candidate_zone="2025-cas-major-zone-1-candidate",
            warning_list_status="clear-through-2025",
            topic_tags="battery",
            screening_decision="include",
            metadata_source="OpenAlex; Crossref",
            oa_status=oa_status,
            full_text_status="not-requested",
        )
        record["record_id"] = FINDER_MODULE.stable_id(record)
        return record

    def ledger(self, name: str, records: list[dict[str, str]]) -> Path:
        path = self.root / name
        FINDER_MODULE.write_ledger(path, records)
        return path

    def protocol(
        self,
        name: str = "search-protocol.json",
        question: str = "low-temperature lithium-ion battery heating",
    ) -> Path:
        path = self.root / name
        protocol = PROTOCOL_MODULE.normalize_intake({
            "mode": "quick",
            "research_question": question,
            "concept_groups": {
                "required": [
                    {"name": "battery", "terms": ["lithium-ion battery"]},
                    {"name": "thermal", "terms": ["low-temperature heating"]},
                ]
            },
            "source_roles": [
                {"source": "OpenAlex", "tier": "T1", "role": "primary", "required": True}
            ],
        })
        protocol = PROTOCOL_MODULE.confirm_protocol(
            protocol, choice="defaults", kind="explicit"
        )
        PROTOCOL_MODULE.save_protocol(path, protocol, require_runnable=True)
        return path

    def protocol_fixture(self, name: str, doi: str, title: str) -> Path:
        fixture = self.root / name
        fixture.write_text(
            json.dumps({
                "openalex": {
                    "records": [{
                        "id": "https://openalex.org/W-" + doi.rsplit("/", 1)[-1],
                        "title": title,
                        "doi": "https://doi.org/" + doi,
                        "type": "article",
                        "publication_date": "2026-07-01",
                        "authorships": [{"author": {"display_name": "A. Author"}}],
                        "primary_location": {
                            "source": {"display_name": "Joule", "issn": ["2542-4351"]}
                        },
                    }]
                }
            }),
            encoding="utf-8",
        )
        return fixture

    def run_protocol_tracker(
        self,
        protocol: Path,
        fixture: Path,
        output: str,
        as_of: str,
        profile: Path | None = None,
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable, str(TRACKER), "run",
                "--protocol", str(protocol),
                *(["--profile", str(profile)] if profile else []),
                "--offline-fixture", str(fixture),
                "--state-dir", str(self.state),
                "--output-dir", str(self.root / output),
                "--journal-profile", str(self.profile),
                "--warning-profile", str(self.warnings),
                "--as-of", as_of,
            ],
            text=True,
            capture_output=True,
            check=False,
        )

    def plan_profile(self, protocol: Path, output: str = "profile") -> Path:
        output_dir = self.root / output
        completed = subprocess.run(
            [
                sys.executable, str(TRACKER), "plan",
                "--protocol", str(protocol),
                "--output-dir", str(output_dir),
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(0, completed.returncode, completed.stderr or completed.stdout)
        return output_dir / "radar-profile.json"

    @staticmethod
    def confirm_profile(path: Path) -> Path:
        profile = json.loads(path.read_text(encoding="utf-8"))
        profile["status"] = "confirmed"
        path.write_text(
            json.dumps(profile, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
            encoding="utf-8",
        )
        return path

    def run_tracker(
        self,
        ledger: Path,
        output: str,
        as_of: str,
        expect: int = 0,
        extra: list[str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        completed = subprocess.run(
            [
                sys.executable,
                str(TRACKER),
                "run",
                "--current-ledger",
                str(ledger),
                "--state-dir",
                str(self.state),
                "--output-dir",
                str(self.root / output),
                "--journal-profile",
                str(self.profile),
                "--warning-profile",
                str(self.warnings),
                "--as-of",
                as_of,
                *(extra or []),
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(expect, completed.returncode, completed.stderr or completed.stdout)
        return completed

    @staticmethod
    def csv_rows(path: Path) -> list[dict[str, str]]:
        with path.open(encoding="utf-8", newline="") as handle:
            return list(csv.DictReader(handle))

    def test_first_run_and_same_day_rerun_keep_deterministic_state(self) -> None:
        ledger = self.ledger(
            "initial.csv",
            [
                self.record("DOI paper", "10.1000/doi-paper"),
                self.record("No DOI battery paper", "", "C. Author"),
            ],
        )
        self.run_tracker(ledger, "run-1", "2026-07-01")
        self.assertEqual(2, len(self.csv_rows(self.root / "run-1" / "01-new-papers.csv")))
        first_state = (self.state / "tracker-state.json").read_bytes()
        first_ledger = (self.state / "paper-ledger.csv").read_bytes()

        self.run_tracker(ledger, "run-1-repeat", "2026-07-01")
        self.assertEqual(0, len(self.csv_rows(self.root / "run-1-repeat" / "01-new-papers.csv")))
        self.assertEqual(first_state, (self.state / "tracker-state.json").read_bytes())
        self.assertEqual(first_ledger, (self.state / "paper-ledger.csv").read_bytes())

    def test_run_identity_includes_finder_options(self) -> None:
        ledger = self.ledger("initial.csv", [self.record("Tracked paper", "10.1000/tracked")])
        self.run_tracker(ledger, "run-1", "2026-07-01")
        self.run_tracker(ledger, "run-2", "2026-07-01", extra=["--strict-only"])
        state = json.loads((self.state / "tracker-state.json").read_text(encoding="utf-8"))
        self.assertEqual(2, len(state["runs"]))
        self.assertEqual(
            [False, True],
            [run["finder_options"]["strict_only"] for run in state["runs"]],
        )

    def test_protocol_context_and_state_preserve_protocol_identity(self) -> None:
        protocol_path = self.protocol()
        args = SimpleNamespace(
            protocol=protocol_path,
            query=None,
            inputs=[],
            current_ledger=None,
            offline_fixture=None,
            finder_script=FINDER,
            journal_profile=self.profile,
            warning_profile=self.warnings,
            format="auto",
            from_year=None,
            to_year=None,
            strict_only=False,
            limit=50,
        )
        context = TRACKER_MODULE.protocol_context(args)
        protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
        self.assertEqual(protocol["protocol_id"], context["protocol_id"])

        next_state = TRACKER_MODULE.update_state(
            {"schema_version": 1, "records": [], "runs": []},
            [],
            [],
            args,
            {"overall_status": "ok"},
            TRACKER_MODULE.parse_as_of("2026-07-01"),
        )
        self.assertEqual(protocol["protocol_id"], next_state["protocol_id"])
        self.assertEqual(protocol["protocol_id"], next_state["runs"][0]["protocol_id"])
        self.assertEqual(context["protocol_sha256"], next_state["protocol_sha256"])

    def test_legacy_empty_identity_can_upgrade_but_nonempty_hash_must_match(self) -> None:
        protocol_path = self.protocol()
        args = SimpleNamespace(
            protocol=protocol_path,
            query=None,
            inputs=[],
            current_ledger=None,
            offline_fixture=None,
            finder_script=FINDER,
        )
        context = TRACKER_MODULE.protocol_context(args)
        TRACKER_MODULE.assert_state_protocol_compatible(
            {"schema_version": 1, "records": [], "runs": []}, context
        )
        with self.assertRaisesRegex(ValueError, "protocol hash does not match"):
            TRACKER_MODULE.assert_state_protocol_compatible(
                {
                    "protocol_id": context["protocol_id"],
                    "protocol_sha256": "0" * 64,
                },
                context,
            )

    def test_run_finder_stages_protocol_without_reconstructing_queries(self) -> None:
        protocol_path = self.protocol()
        args = SimpleNamespace(
            protocol=protocol_path,
            query=None,
            inputs=[],
            finder_script=FINDER,
            journal_profile=self.profile,
            warning_profile=self.warnings,
            limit=50,
            format="auto",
            from_year=None,
            to_year=None,
            strict_only=False,
            offline_fixture=None,
        )
        completed = subprocess.CompletedProcess([], 0, stdout='{"records": 0}\n', stderr="")
        with mock.patch.object(TRACKER_MODULE.subprocess, "run", return_value=completed) as run:
            snapshot = self.root / "snapshot"
            TRACKER_MODULE.run_finder(args, snapshot)
        command = run.call_args.args[0]
        self.assertNotIn("--protocol", command)
        self.assertNotIn("--query", command)
        self.assertNotIn("--limit", command)
        self.assertEqual(
            protocol_path.read_bytes(), (snapshot / "search-protocol.json").read_bytes()
        )

    def test_protocol_and_legacy_query_are_mutually_exclusive(self) -> None:
        parser = TRACKER_MODULE.build_parser()
        with self.assertRaises(SystemExit):
            parser.parse_args([
                "run", "--protocol", str(self.protocol()), "--query", "battery",
                "--state-dir", str(self.state), "--output-dir", str(self.root / "run"),
            ])

    def test_protocol_rejects_scientific_cli_overrides(self) -> None:
        completed = subprocess.run(
            [
                sys.executable, str(TRACKER), "run",
                "--protocol", str(self.protocol()),
                "--from-year", "2020",
                "--state-dir", str(self.state),
                "--output-dir", str(self.root / "run"),
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertNotEqual(0, completed.returncode)
        self.assertIn("does not accept scientific overrides", completed.stderr)

    def test_protocol_run_is_compatible_with_finder_output_directory_contract(self) -> None:
        protocol_path = self.protocol()
        fixture = self.protocol_fixture(
            "protocol-fixture.json",
            "10.1000/protocol-tracked",
            "Low-temperature lithium-ion battery heating experiment",
        )
        completed = self.run_protocol_tracker(
            protocol_path, fixture, "protocol-run", "2026-07-08"
        )
        self.assertEqual(0, completed.returncode, completed.stderr or completed.stdout)
        state = json.loads((self.state / "tracker-state.json").read_text(encoding="utf-8"))
        protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
        self.assertEqual(protocol["protocol_id"], state["protocol_id"])
        self.assertEqual(protocol["protocol_id"], state["runs"][0]["protocol_id"])
        self.assertEqual(protocol["confirmation"]["protocol_hash"], state["protocol_sha256"])
        self.assertNotIn(protocol["research_question"], json.dumps(state, ensure_ascii=False))
        self.assertEqual(1, len(self.csv_rows(self.state / "paper-ledger.csv")))

    def test_protocol_mismatch_rejects_before_changing_persistent_state(self) -> None:
        first_protocol = self.protocol()
        first_fixture = self.protocol_fixture(
            "first-fixture.json",
            "10.1000/first-protocol",
            "Low-temperature lithium-ion battery heating experiment",
        )
        first = self.run_protocol_tracker(
            first_protocol, first_fixture, "first-run", "2026-07-08"
        )
        self.assertEqual(0, first.returncode, first.stderr or first.stdout)
        state_path = self.state / "tracker-state.json"
        ledger_path = self.state / "paper-ledger.csv"
        state_bytes = state_path.read_bytes()
        ledger_bytes = ledger_path.read_bytes()

        second_protocol = self.protocol(
            "second-protocol.json", "fast charging lithium-ion battery degradation"
        )
        second_fixture = self.protocol_fixture(
            "second-fixture.json",
            "10.1000/second-protocol",
            "Fast charging lithium-ion battery degradation experiment",
        )
        second = self.run_protocol_tracker(
            second_protocol, second_fixture, "rejected-run", "2026-07-09"
        )

        self.assertNotEqual(0, second.returncode)
        self.assertIn("tracker state belongs to protocol", second.stderr)
        self.assertEqual(state_bytes, state_path.read_bytes())
        self.assertEqual(ledger_bytes, ledger_path.read_bytes())
        self.assertFalse((self.root / "rejected-run").exists())

    def test_same_protocol_can_append_a_later_snapshot(self) -> None:
        protocol_path = self.protocol()
        first_fixture = self.protocol_fixture(
            "first-fixture.json", "10.1000/same-first",
            "Low-temperature lithium-ion battery heating experiment",
        )
        second_fixture = self.protocol_fixture(
            "second-fixture.json", "10.1000/same-second",
            "Low-temperature lithium-ion battery heating cell experiment",
        )
        first = self.run_protocol_tracker(
            protocol_path, first_fixture, "same-run-1", "2026-07-08"
        )
        second = self.run_protocol_tracker(
            protocol_path, second_fixture, "same-run-2", "2026-07-09"
        )

        self.assertEqual(0, first.returncode, first.stderr or first.stdout)
        self.assertEqual(0, second.returncode, second.stderr or second.stdout)
        state = json.loads((self.state / "tracker-state.json").read_text(encoding="utf-8"))
        protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
        self.assertEqual(protocol["protocol_id"], state["protocol_id"])
        self.assertEqual(2, len(state["runs"]))
        self.assertEqual(2, len(self.csv_rows(self.state / "paper-ledger.csv")))

    def test_deduplicates_against_prior_by_doi_then_title_and_author(self) -> None:
        first = self.ledger(
            "first.csv",
            [
                self.record("Existing DOI paper", "10.1000/existing"),
                self.record("A Battery Paper Without DOI", "", "C. Author"),
            ],
        )
        self.run_tracker(first, "run-1", "2026-07-01")
        second = self.ledger(
            "second.csv",
            [
                self.record("Existing DOI paper", "https://doi.org/10.1000/existing"),
                self.record("A battery paper without DOI!", "", "C Author"),
                self.record("Brand new paper", "10.1000/new"),
            ],
        )
        self.run_tracker(second, "run-2", "2026-07-08")
        self.assertEqual(3, len(self.csv_rows(self.state / "paper-ledger.csv")))
        new_rows = self.csv_rows(self.root / "run-2" / "01-new-papers.csv")
        self.assertEqual(["10.1000/new"], [row["doi"] for row in new_rows])

    def test_reports_material_metadata_update(self) -> None:
        first = self.ledger("first.csv", [self.record("Original battery title", "10.1000/change")])
        self.run_tracker(first, "run-1", "2026-07-01")
        changed = self.record("Revised battery title", "10.1000/change", oa_status="open-no-pdf")
        second = self.ledger("second.csv", [changed])
        self.run_tracker(second, "run-2", "2026-07-08")
        updated = self.csv_rows(self.root / "run-2" / "02-updated-papers.csv")
        self.assertEqual(1, len(updated))
        self.assertEqual("Revised battery title", updated[0]["title"])
        weekly = (self.root / "run-2" / "03-weekly-report.md").read_text(encoding="utf-8")
        self.assertIn("更新文献：1", weekly)

    def test_delta_outputs_omit_excluded_records_but_state_keeps_them(self) -> None:
        included = self.record("Included paper", "10.1000/included")
        excluded = self.record("Excluded review", "10.1000/excluded")
        excluded.update(
            screening_decision="exclude",
            reason_code="non-research-article",
            screening_reason="Excluded document type: review",
            document_type="review",
        )
        ledger = self.ledger("screened.csv", [included, excluded])
        self.run_tracker(ledger, "run", "2026-07-01")
        self.assertEqual(2, len(self.csv_rows(self.state / "paper-ledger.csv")))
        new_rows = self.csv_rows(self.root / "run" / "01-new-papers.csv")
        self.assertEqual(["10.1000/included"], [row["doi"] for row in new_rows])
        weekly = (self.root / "run" / "03-weekly-report.md").read_text(encoding="utf-8")
        self.assertNotIn("Excluded review", weekly)

    def test_partial_finder_failure_keeps_records_and_status(self) -> None:
        fixture = self.root / "fixture.json"
        fixture.write_text(
            json.dumps(
                {
                    "openalex": {
                        "records": [
                            {
                                "id": "https://openalex.org/W1",
                                "title": "Tracked public paper",
                                "doi": "https://doi.org/10.1000/public",
                                "type": "article",
                                "publication_date": "2026-07-01",
                                "authorships": [{"author": {"display_name": "A. Author"}}],
                                "primary_location": {"source": {"display_name": "Joule", "issn": ["2542-4351"]}},
                            }
                        ]
                    },
                    "crossref": {"error": {"message": "rate limited"}},
                }
            ),
            encoding="utf-8",
        )
        output = self.root / "public-run"
        completed = subprocess.run(
            [
                sys.executable,
                str(TRACKER),
                "run",
                "--offline-fixture",
                str(fixture),
                "--state-dir",
                str(self.state),
                "--output-dir",
                str(output),
                "--journal-profile",
                str(self.profile),
                "--warning-profile",
                str(self.warnings),
                "--as-of",
                "2026-07-08",
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(0, completed.returncode, completed.stderr or completed.stdout)
        status = json.loads((output / "05-source-status.json").read_text(encoding="utf-8"))
        self.assertEqual("partial", status["overall_status"])
        self.assertEqual(1, len(self.csv_rows(self.state / "paper-ledger.csv")))
        weekly = (output / "03-weekly-report.md").read_text(encoding="utf-8")
        self.assertIn("rate limited", weekly)
        self.assertIn("来源失败不等于零结果；既有记录已保留", weekly)
        index = (output / "index.md").read_text(encoding="utf-8")
        self.assertIn("来源失败不等于零结果；既有记录已保留", index)

    def test_total_finder_failure_preserves_prior_ledger(self) -> None:
        first = self.ledger("first.csv", [self.record("Prior paper", "10.1000/prior")])
        self.run_tracker(first, "run-1", "2026-07-01")
        malformed = self.root / "malformed.json"
        malformed.write_text("{not json", encoding="utf-8")
        output = self.root / "failed-run"
        completed = subprocess.run(
            [
                sys.executable,
                str(TRACKER),
                "run",
                "--offline-fixture",
                str(malformed),
                "--state-dir",
                str(self.state),
                "--output-dir",
                str(output),
                "--journal-profile",
                str(self.profile),
                "--warning-profile",
                str(self.warnings),
                "--as-of",
                "2026-07-08",
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(1, completed.returncode)
        self.assertEqual(1, len(self.csv_rows(self.state / "paper-ledger.csv")))
        status = json.loads((output / "05-source-status.json").read_text(encoding="utf-8"))
        self.assertEqual("failed", status["overall_status"])

    def test_plan_is_deterministic_and_contains_neutral_profile_defaults(self) -> None:
        protocol = self.protocol()
        first = self.plan_profile(protocol, "plan-a")
        second = self.plan_profile(protocol, "plan-b")
        self.assertEqual(first.read_bytes(), second.read_bytes())
        profile = json.loads(first.read_text(encoding="utf-8"))
        self.assertEqual("draft", profile["status"])
        self.assertEqual("Lithium Battery Radar / 文献雷达", profile["display_name"])
        self.assertEqual(30, profile["candidate_limit"])
        self.assertEqual(5, profile["digest_limit"])
        self.assertEqual("weekly", profile["cadence"])
        self.assertTrue(profile["delivery"]["raw_only"])
        self.assertFalse(profile["delivery"]["external_messaging"])
        self.assertEqual(TRACKER_MODULE.SCORE_CAPS, profile["priority_rules"]["score_caps"])

    def test_confirmed_profile_binds_state_and_mismatch_is_non_mutating(self) -> None:
        protocol = self.protocol()
        profile = self.confirm_profile(self.plan_profile(protocol))
        fixture = self.protocol_fixture(
            "profile-fixture.json", "10.1000/profile-bound",
            "Low-temperature lithium-ion battery heating system",
        )
        first = self.run_protocol_tracker(
            protocol, fixture, "profile-run", "2026-07-10", profile
        )
        self.assertEqual(0, first.returncode, first.stderr or first.stdout)
        state_path = self.state / "tracker-state.json"
        ledger_path = self.state / "paper-ledger.csv"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        configured = json.loads(profile.read_text(encoding="utf-8"))
        self.assertEqual(configured["profile_id"], state["radar_profile_id"])
        self.assertEqual(TRACKER_MODULE.profile_hash(configured), state["radar_profile_sha256"])
        state_bytes = state_path.read_bytes()
        ledger_bytes = ledger_path.read_bytes()

        configured["cadence"] = "daily"
        profile.write_text(
            json.dumps(configured, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
            encoding="utf-8",
        )
        rejected_output = self.root / "profile-rejected"
        rejected = self.run_protocol_tracker(
            protocol, fixture, rejected_output.name, "2026-07-11", profile
        )
        self.assertNotEqual(0, rejected.returncode)
        self.assertIn("different radar profile", rejected.stderr)
        self.assertEqual(state_bytes, state_path.read_bytes())
        self.assertEqual(ledger_bytes, ledger_path.read_bytes())
        self.assertFalse(rejected_output.exists())

    def test_internal_priority_caps_and_recalculates_total(self) -> None:
        record = self.record("Battery pack system safety improves by 25%", "10.1000/scored")
        record.update(
            relevance_score="9",
            seed_similarity="4",
            evidence_level="abstract",
            abstract=(
                "We experimentally evaluate a battery pack thermal control system at 25 °C. "
                "Results show a 25% improvement over the baseline after 100 cycles."
            ),
            quality_status="clear",
            publication_status="normal",
        )
        score = TRACKER_MODULE.score_record(record)
        self.assertEqual(
            TRACKER_MODULE.SCORE_CAPS,
            {name: cap for name, cap in TRACKER_MODULE.SCORE_CAPS.items()},
        )
        for name, value in score["dimensions"].items():
            self.assertGreaterEqual(value, 0)
            self.assertLessEqual(value, TRACKER_MODULE.SCORE_CAPS[name])
        self.assertEqual(sum(score["dimensions"].values()), score["total"])
        self.assertIsInstance(score["total"], int)

    def test_journal_tier_and_venue_do_not_change_priority(self) -> None:
        record = self.record("Battery diagnostic method", "10.1000/journal-neutral")
        record.update(
            relevance_score="0.8",
            abstract="A diagnostic method evaluates battery safety over 50 cycles.",
            seed_similarity="0.3",
        )
        prestigious = dict(record, journal="Prestigious Journal", pool_tier="strict", candidate_zone="zone-1")
        unknown = dict(record, journal="Unknown Journal", pool_tier="outside-pool", candidate_zone="")
        self.assertEqual(
            TRACKER_MODULE.score_record(prestigious),
            TRACKER_MODULE.score_record(unknown),
        )

    def test_metadata_only_card_does_not_assert_scientific_results(self) -> None:
        record = self.record("Metadata-only battery claim", "10.1000/metadata")
        record.update(abstract="", evidence_level="metadata")
        card = "\n".join(TRACKER_MODULE.radar_card(record, None))
        self.assertIn("阅读深度：仅元数据", card)
        self.assertIn("元数据不能支持科学结果陈述", card)
        self.assertNotIn("摘要层面支持", card)

    def test_index_is_researcher_facing_and_does_not_trigger_downstream(self) -> None:
        protocol = self.protocol()
        profile = self.confirm_profile(self.plan_profile(protocol))
        record = self.record(
            "Low-temperature lithium-ion battery heating experiment",
            "10.1000/index-paper",
        )
        record.update(
            topic_relevance="high",
            relevance_score="0.9",
            matched_topic_groups="battery; thermal",
        )
        ledger = self.ledger("index-ledger.csv", [record])
        self.run_tracker(
            ledger, "index-run", "2026-07-12", extra=["--profile", str(profile)]
        )
        index = (self.root / "index-run" / "index.md").read_text(encoding="utf-8")
        for label in ("优先级", "相关性", "路线 / 系统层级", "方法", "确认结果", "阅读深度", "局限", "下一步"):
            self.assertIn(label, index)
        self.assertIn("元数据不能支持科学结果陈述", index)
        self.assertIn("不自动下载全文、不自动调用阅读工具", index)
        self.assertNotIn("Protocol", index)
        self.assertNotIn("hash", index.casefold())

    def test_source_failure_index_does_not_claim_zero_results(self) -> None:
        index = TRACKER_MODULE.render_radar_index(
            TRACKER_MODULE.dt.date(2026, 7, 15), [], [],
            {"overall_status": "failed", "entries": []}, None,
        )
        self.assertIn("已确认候选：0 篇", index)
        self.assertIn("无法完整判断是否存在新增或更新", index)
        self.assertNotIn("本轮候选：0 篇", index)
        self.assertNotIn("本轮来源正常", index)

    def test_legacy_profileless_run_remains_compatible(self) -> None:
        ledger = self.ledger("legacy.csv", [self.record("Legacy run", "10.1000/legacy")])
        self.run_tracker(ledger, "legacy-run", "2026-07-01")
        state = json.loads((self.state / "tracker-state.json").read_text(encoding="utf-8"))
        self.assertNotIn("radar_profile_id", state)
        self.assertTrue((self.root / "legacy-run" / "index.md").is_file())
        self.assertEqual(0, len(state.get("protocol_id", "")))

    def test_validate_accepts_complete_state_and_outputs(self) -> None:
        ledger = self.ledger("initial.csv", [self.record("Validation paper", "10.1000/valid")])
        self.run_tracker(ledger, "run", "2026-07-01")
        completed = subprocess.run(
            [
                sys.executable,
                str(TRACKER),
                "validate",
                "--state-dir",
                str(self.state),
                "--output-dir",
                str(self.root / "run"),
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(0, completed.returncode, completed.stdout + completed.stderr)
        self.assertTrue(json.loads(completed.stdout)["valid"])


if __name__ == "__main__":
    unittest.main()
