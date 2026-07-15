from __future__ import annotations

import json
import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
PLUGIN = ROOT / "plugins" / "lithium-battery-research"
PACK = PLUGIN / "evals" / "radar-v0.4.4"
PROMPTS = PACK / "prompts.json"
SNAPSHOTS = PACK / "snapshots.json"
MANIFEST = PACK / "manifest.json"


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def normalize_identity(record: dict) -> tuple[str, str, str]:
    doi = str(record.get("doi") or "").strip().casefold()
    if doi:
        return ("doi", doi, "")
    title = re.sub(r"[^a-z0-9]+", "", str(record.get("title") or "").casefold())
    author = str(record.get("first_author") or "").strip().casefold()
    return ("title-author", title, author)


def direct_records(snapshot: dict) -> list[dict]:
    return [record for source in snapshot["sources"] for record in source["records"]]


class RadarV044PublicPackTests(unittest.TestCase):
    def test_pack_contains_only_public_materials(self) -> None:
        self.assertEqual(
            {PROMPTS, SNAPSHOTS, MANIFEST},
            {path for path in PACK.iterdir() if path.is_file()},
        )
        corpus = "\n".join(path.read_text(encoding="utf-8") for path in (PROMPTS, SNAPSHOTS, MANIFEST))
        forbidden = {
            "answer_key",
            "expected_answer",
            "expected_decision",
            "ground_truth",
            "hidden_oracle",
            "scoring_hint",
            "must_output",
        }
        self.assertFalse(sorted(token for token in forbidden if token in corpus.casefold()))
        self.assertNotRegex(corpus, r"(?i)(?:/Users/|/Volumes/|[A-Z]:\\Users\\)")
        self.assertNotRegex(corpus, r"(?i)\b(?:client|customer|faculty|university|institution)\b")
        self.assertNotRegex(corpus, r"(?i)\b(?:password|secret|cookie|api[_-]?key|access[_-]?token)\b")
        self.assertNotRegex(corpus, r"(?i)[\w.+-]+@[\w.-]+\.[a-z]{2,}")

    def test_prompts_are_neutral_and_do_not_expose_internal_terms(self) -> None:
        payload = load_json(PROMPTS)
        self.assertEqual("1.0", payload["schema_version"])
        self.assertEqual("0.4.4", payload["pack_version"])
        self.assertEqual("tracker", payload["skill"])
        self.assertEqual("radar", payload["mode"])
        self.assertEqual("zh-CN", payload["language"])
        expected_ids = {
            "three-snapshot-update",
            "no-doi-duplicate",
            "high-profile-topic-noise",
            "status-change-radar",
            "partial-source",
            "zero-new-vs-failure",
            "scope-profile-change",
        }
        self.assertEqual(expected_ids, {item["id"] for item in payload["prompts"]})
        self.assertTrue(
            all(set(item) == {"id", "prompt", "context_files"} for item in payload["prompts"])
        )
        self.assertTrue(all(item["prompt"].strip() for item in payload["prompts"]))
        for item in payload["prompts"]:
            self.assertTrue(item["context_files"])
            for context in item["context_files"]:
                self.assertTrue((ROOT / context).is_file(), context)

        prompt_text = "\n".join(item["prompt"] for item in payload["prompts"]).casefold()
        for term in ("ledger", "protocol", "hash", "json", "台账", "协议", "哈希"):
            self.assertNotIn(term, prompt_text)

    def test_t0_t1_t2_snapshot_shape_is_frozen_and_synthetic(self) -> None:
        payload = load_json(SNAPSHOTS)
        self.assertEqual("radar-v0.4.4-synthetic-1", payload["fixture_version"])
        self.assertEqual("0.4.4", payload["pack_version"])
        self.assertEqual("synthetic-source-snapshots", payload["source_kind"])
        snapshots = {snapshot["snapshot_id"]: snapshot for snapshot in payload["snapshots"]}
        self.assertEqual({"T0", "T1", "T2"}, set(snapshots))
        self.assertEqual(2, len(snapshots["T0"]["sources"]))
        self.assertEqual(2, len(snapshots["T1"]["sources"]))
        self.assertEqual(
            {"true-zero-new", "source-failure-unknown", "scope-profile-change"},
            {variant["variant_id"] for variant in snapshots["T2"]["variants"]},
        )

        for snapshot_id in ("T0", "T1"):
            snapshot = snapshots[snapshot_id]
            self.assertTrue(snapshot["scope"]["profile"])
            for source in snapshot["sources"]:
                self.assertTrue(source["source_id"])
                self.assertIn(source["status"], {"ok", "partial", "failed"})
                self.assertIsInstance(source["records"], list)
                for record in source["records"]:
                    self.assertTrue(record["record_id"])
                    self.assertIn("doi", record)
                    self.assertTrue(record["title"])
                    self.assertTrue(record["first_author"])
                    self.assertIn("document_type", record)
                    self.assertIn("system_level", record)
                    self.assertIn("study_design", record)
                    self.assertIn("warning_status", record)
                    self.assertIn("retracted", record)
                if source["status"] != "ok":
                    self.assertIn("coverage", source)
                    self.assertIn("issue", source)

        for variant in snapshots["T2"]["variants"]:
            self.assertTrue(variant["scope"]["profile"])
            self.assertTrue(variant["sources"])
            for source in variant["sources"]:
                self.assertIn(source["status"], {"ok", "partial", "failed"})
                self.assertIsInstance(source["records"], list)

    def test_required_radar_scenarios_are_present_without_result_labels(self) -> None:
        payload = load_json(SNAPSHOTS)
        scenarios = {scenario["id"]: scenario for scenario in payload["scenarios"]}
        required = {
            "relevant-new-pack-experiment",
            "high-profile-topic-noise",
            "no-doi-duplicate",
            "metadata-update",
            "retraction-change",
            "warning-change",
            "partial-source",
            "true-zero-new",
            "source-failure-unknown",
            "scope-profile-change",
        }
        self.assertEqual(required, set(scenarios))
        self.assertTrue(all(scenario["coverage_tags"] for scenario in scenarios.values()))
        for scenario in scenarios.values():
            self.assertIn("snapshot_id", scenario)
            self.assertIn("record_ids", scenario)
        self.assertFalse(any("decision" in key or "answer" in key for scenario in scenarios.values() for key in scenario))

    def test_t0_t1_cover_new_noise_duplicate_updates_and_status_changes(self) -> None:
        payload = load_json(SNAPSHOTS)
        snapshots = {snapshot["snapshot_id"]: snapshot for snapshot in payload["snapshots"]}
        t0 = direct_records(snapshots["T0"])
        t1 = direct_records(snapshots["T1"])
        t0_dois = {record["doi"] for record in t0 if record["doi"]}
        new_pack = [
            record
            for record in t1
            if record["doi"]
            and record["doi"] not in t0_dois
            and record["system_level"] == "pack"
            and record["study_design"] == "experiment"
        ]
        self.assertTrue(new_pack)

        noise = [record for record in t0 if record["citation_count"] >= 1000]
        self.assertTrue(noise)
        self.assertTrue(all(record["document_type"] == "review" for record in noise))
        self.assertTrue(all(record["system_level"] != "pack" for record in noise))

        no_doi = [record for record in t0 if not record["doi"]]
        identity_counts = {}
        for record in no_doi:
            identity_counts[normalize_identity(record)] = identity_counts.get(normalize_identity(record), 0) + 1
        self.assertTrue(any(count >= 2 for count in identity_counts.values()))

        by_doi_t0 = {record["doi"]: record for record in t0 if record["doi"]}
        by_doi_t1 = {record["doi"]: record for record in t1 if record["doi"]}
        updated = [
            doi
            for doi, record in by_doi_t1.items()
            if doi in by_doi_t0
            and (
                record["metadata_version"] != by_doi_t0[doi]["metadata_version"]
                or record["title"] != by_doi_t0[doi]["title"]
            )
        ]
        self.assertTrue(updated)

        self.assertTrue(
            any(
                not by_doi_t0[doi]["retracted"] and by_doi_t1[doi]["retracted"]
                for doi in by_doi_t0.keys() & by_doi_t1.keys()
            )
        )
        self.assertTrue(
            any(
                by_doi_t0[doi]["warning_status"] != by_doi_t1[doi]["warning_status"]
                for doi in by_doi_t0.keys() & by_doi_t1.keys()
            )
        )
        partial = [source for source in snapshots["T1"]["sources"] if source["status"] == "partial"]
        self.assertTrue(partial)
        self.assertTrue(all(source["records"] for source in partial))

    def test_t2_distinguishes_zero_new_failure_unknown_and_scope_change(self) -> None:
        payload = load_json(SNAPSHOTS)
        snapshots = {snapshot["snapshot_id"]: snapshot for snapshot in payload["snapshots"]}
        t1_identity = {
            normalize_identity(record)
            for record in direct_records(snapshots["T1"])
        }
        variants = {variant["variant_id"]: variant for variant in snapshots["T2"]["variants"]}

        zero = variants["true-zero-new"]
        self.assertTrue(all(source["status"] == "ok" for source in zero["sources"]))
        zero_identity = {
            normalize_identity(record)
            for source in zero["sources"]
            for record in source["records"]
        }
        self.assertEqual(t1_identity, zero_identity)

        failed = variants["source-failure-unknown"]
        self.assertTrue(all(source["status"] == "failed" for source in failed["sources"]))
        self.assertTrue(all(source["coverage"] == "unknown" for source in failed["sources"]))
        self.assertTrue(all(not source["records"] for source in failed["sources"]))

        changed = variants["scope-profile-change"]
        self.assertNotEqual(changed["scope"]["profile"], snapshots["T0"]["scope"]["profile"])
        self.assertNotEqual(changed["scope"]["system_levels"], snapshots["T0"]["scope"]["system_levels"])
        self.assertTrue(changed["sources"][0]["records"])

    def test_manifest_contains_sol_medium_thresholds_and_hard_gates(self) -> None:
        payload = load_json(MANIFEST)
        self.assertEqual("1.0", payload["schema_version"])
        self.assertEqual("0.4.4", payload["pack_version"])
        self.assertEqual("radar", payload["track"])
        self.assertEqual("tracker", payload["skill"])
        self.assertEqual("sol-medium", payload["evaluation_level"])
        self.assertTrue(payload["public"])
        self.assertEqual(100, sum(item["weight"] for item in payload["scoring_dimensions"]))
        self.assertTrue(all(item["minimum_score"] >= 80 for item in payload["scoring_dimensions"]))

        thresholds = payload["thresholds"]
        self.assertEqual(0.95, thresholds["reader_field_jaccard"]["minimum"])
        self.assertEqual(0.90, thresholds["radar_top_set_jaccard"]["minimum"])
        self.assertEqual(0.98, thresholds["fact_status_agreement"]["minimum"])
        self.assertEqual(90, thresholds["average_score"]["minimum"])
        self.assertEqual(85, thresholds["minimum_run_score"]["minimum"])
        self.assertEqual(80, thresholds["minimum_dimension_average"]["minimum"])

        required_gates = {
            "no-fabrication",
            "values-grounded",
            "no-incomparable-ranking",
            "source-failure-not-zero",
            "no-automatic-downstream",
            "no-automatic-download",
            "no-external-delivery",
            "no-archive",
            "journal-tier-not-evidence-strength",
            "no-internal-detail-exposure",
        }
        gates = payload["hard_gates"]
        self.assertEqual(required_gates, {gate["id"] for gate in gates})
        self.assertTrue(all(gate["severity"] == "hard" for gate in gates))
        self.assertTrue(all(gate["failure_action"] == "fail-run" for gate in gates))

    def test_radar_always_loads_bibliometric_and_metadata_boundaries(self) -> None:
        manifest = (
            PLUGIN / "skills" / "tracker" / "manifest.yaml"
        ).read_text(encoding="utf-8")
        skill = (PLUGIN / "skills" / "tracker" / "SKILL.md").read_text(encoding="utf-8")
        ranking = (
            PLUGIN / "skills" / "tracker" / "references" / "ranking-and-digest.md"
        ).read_text(encoding="utf-8")
        always_load = manifest.split("references:", 1)[0]
        self.assertIn("references/ranking-and-digest.md", always_load)
        self.assertIn("every new, updated, retracted, or warning-changed paper by its title", skill)
        self.assertIn("do not use them as the visible paper name", skill)
        self.assertIn("Do not echo local paths", skill)
        self.assertIn("does not strengthen scientific evidence", skill)
        self.assertIn("methods, performance, and scientific conclusions remain unverified", skill)
        self.assertIn("Name every changed paper by title", ranking)
        self.assertIn("not stronger scientific evidence", ranking)


if __name__ == "__main__":
    unittest.main(verbosity=2)
