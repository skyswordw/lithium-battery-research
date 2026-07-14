from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import csv
import json
from pathlib import Path
from unittest import mock


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "citation.py"
SPEC = importlib.util.spec_from_file_location("citation_script", SCRIPT)
citation = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
sys.modules[SPEC.name] = citation
SPEC.loader.exec_module(citation)


def sample_item(journal: str = "Applied Energy", issn: str = "0306-2619") -> dict:
    return {
        "title": ["Low-temperature battery heating with coupled electrothermal control"],
        "container-title": [journal],
        "ISSN": [issn],
        "published": {"date-parts": [[2024, 3, 2]]},
        "DOI": "10.1000/example",
        "URL": "https://doi.org/10.1000/example",
        "author": [{"family": "Chen", "given": "Li"}],
        "volume": "12",
        "issue": "3",
        "page": "10-20",
        "type": "journal-article",
        "score": 42.0,
        "abstract": "<jats:p>Example abstract.</jats:p>",
    }


class CitationTests(unittest.TestCase):
    def test_shared_profile_defaults_to_both_tiers(self) -> None:
        scope = citation.load_journal_scope(citation.DEFAULT_PROFILE)
        strict = citation.load_journal_scope(citation.DEFAULT_PROFILE, strict_only=True)
        self.assertEqual(51, len(scope.journals))
        self.assertEqual(43, len(strict.journals))
        self.assertEqual({"strict", "supplement"}, {item.journal_tier for item in scope.journals})

    def test_segmentation_has_stable_ids(self) -> None:
        segments = citation.segment_text(
            "Low temperature increases battery impedance. Active heating reduces warm-up time."
        )
        self.assertEqual(["S001", "S002"], [segment.id for segment in segments])

    def test_candidate_is_filtered_by_shared_scope(self) -> None:
        scope = citation.load_journal_scope(citation.DEFAULT_PROFILE)
        candidate = citation.candidate_from_crossref(sample_item(), "battery heating", scope)
        self.assertIsNotNone(candidate)
        assert candidate
        self.assertEqual("strict", candidate.journal_tier)
        self.assertEqual("metadata-only candidate", candidate.support_grade)
        self.assertIsNone(
            citation.candidate_from_crossref(sample_item("Unlisted Journal", "0000-0000"), "x", scope)
        )

    def test_strict_only_rejects_supplement(self) -> None:
        strict = citation.load_journal_scope(citation.DEFAULT_PROFILE, strict_only=True)
        supplement_item = sample_item("Applied Thermal Engineering", "1359-4311")
        self.assertIsNone(citation.candidate_from_crossref(supplement_item, "thermal", strict))

    def test_deduplication_prefers_first_doi_record(self) -> None:
        scope = citation.load_journal_scope(citation.DEFAULT_PROFILE)
        first = citation.candidate_from_crossref(sample_item(), "one", scope)
        second = citation.candidate_from_crossref(sample_item(), "two", scope)
        assert first and second
        self.assertEqual([first], citation.dedupe([first, second]))

    def test_all_export_formats_are_parseable(self) -> None:
        scope = citation.load_journal_scope(citation.DEFAULT_PROFILE)
        candidate = citation.candidate_from_crossref(sample_item(), "test", scope)
        assert candidate
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            citation.export_references([candidate], base / "refs.enw", "enw")
            citation.export_references([candidate], base / "refs.ris", "ris")
            citation.export_references([candidate], base / "refs.rdf", "zotero-rdf")
            self.assertIn("%0 Journal Article", (base / "refs.enw").read_text())
            self.assertIn("TY  - JOUR", (base / "refs.ris").read_text())
            ET.parse(base / "refs.rdf")

    def test_cli_requires_input(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(2, citation.main(["--outdir", directory]))

    def test_relative_outdir_is_not_duplicated(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            previous = Path.cwd()
            os.chdir(directory)
            try:
                with mock.patch.object(citation, "search_segment", return_value=([], [])):
                    status = citation.main([
                        "--claim",
                        "Low temperature increases lithium-ion battery impedance.",
                        "--outdir",
                        "result",
                        "--sleep",
                        "0",
                    ])
            finally:
                os.chdir(previous)
            self.assertEqual(0, status)
            self.assertTrue((Path(directory) / "result" / "references.enw").exists())
            self.assertFalse((Path(directory) / "result" / "result").exists())

    def write_finder_handoff(self, root: Path, stages: list[str]) -> Path:
        finder = root / "finder"
        finder.mkdir()
        plugin = Path(citation.__file__).resolve().parents[3]
        protocol_path = plugin / "skills" / "finder" / "scripts" / "protocol.py"
        protocol_spec = importlib.util.spec_from_file_location(
            "finder_protocol_for_citation_tests", protocol_path
        )
        finder_protocol = importlib.util.module_from_spec(protocol_spec)
        assert protocol_spec and protocol_spec.loader
        sys.modules[protocol_spec.name] = finder_protocol
        protocol_spec.loader.exec_module(finder_protocol)
        planned = finder_protocol.normalize_intake({
            "mode": "quick",
            "workflow": "quick-search",
            "research_question": "Low-temperature lithium-ion battery heating",
            "battery_chemistries": ["lithium-ion"],
            "system_levels": ["cell"],
            "operating_conditions": ["low temperature"],
            "interventions": ["internal heating"],
            "outcomes": ["heating rate"],
            "evidence_types": ["experimental validation"],
            "exclusion_criteria": ["Review", "material modification without active heating"],
            "year_range": {"from": 2020, "to": 2026},
            "concept_groups": {
                "required": [
                    {"name": "battery", "terms": ["lithium-ion battery"]},
                    {"name": "condition", "terms": ["low temperature"]},
                ],
                "optional": [
                    {"name": "heating", "terms": ["internal heating"]},
                ],
                "exclude": [],
            },
        })
        confirmed = finder_protocol.confirm_protocol(planned, choice="resolved")
        finder_protocol.save_protocol(finder / "search-protocol.json", confirmed)
        protocol_id = confirmed["protocol_id"]
        (finder / "run-state.json").write_text(
            json.dumps({"protocol_id": protocol_id, "state": "complete"}) + "\n",
            encoding="utf-8",
        )
        with (finder / "02-paper-ledger.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=["schema_version", "decision", "doi", "title"])
            writer.writeheader()
            writer.writerow({
                "schema_version": "2.0",
                "decision": "include",
                "doi": "10.1000/example",
                "title": "Low-temperature battery heating",
            })
        shared = plugin / "shared"
        if str(shared) not in sys.path:
            sys.path.insert(0, str(shared))
        import workflow_consent
        workflow_consent.write_consent(finder, stages)
        return finder

    def test_finder_source_requires_explicit_citation_handoff(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            finder = self.write_finder_handoff(root, ["reader"])
            with mock.patch.object(citation, "fetch_crossref_doi") as fetch:
                result = citation.main([
                    "--finder-dir", str(finder),
                    "--outdir", str(root / "out"),
                    "--sleep", "0",
                ])
            self.assertEqual(2, result)
            fetch.assert_not_called()
            self.assertFalse((root / "out").exists())

    def test_authorized_finder_dois_are_exported(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            finder = self.write_finder_handoff(root, ["citation"])
            with mock.patch.object(citation, "fetch_crossref_doi", return_value=sample_item()):
                result = citation.main([
                    "--finder-dir", str(finder),
                    "--outdir", str(root / "out"),
                    "--format", "ris",
                    "--sleep", "0",
                ])
            self.assertEqual(0, result)
            self.assertIn("10.1000/example", (root / "out" / "references.ris").read_text())


if __name__ == "__main__":
    unittest.main()
