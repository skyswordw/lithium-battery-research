from __future__ import annotations

import csv
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


PLUGIN = Path(__file__).resolve().parents[1]
FINDER_SCRIPT = PLUGIN / "skills" / "finder" / "scripts" / "finder.py"
PROFILE = PLUGIN / "shared" / "journal-pool.csv"
WARNINGS = PLUGIN / "shared" / "warning-journals.csv"
SPEC = importlib.util.spec_from_file_location("finder_v2_integration", FINDER_SCRIPT)
finder = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(finder)


REQUIRED_V2_FIELDS = {
    "schema_version",
    "record_id",
    "title",
    "abstract",
    "doi",
    "author_keywords",
    "concepts",
    "topic_relevance",
    "relevance_score",
    "evidence_level",
    "publication_status",
    "quality_alert",
    "decision",
    "source",
    "source_tier",
}


class FinderV2IntegrationTests(unittest.TestCase):
    def write_input(self, root: Path) -> Path:
        path = root / "records.csv"
        fields = [
            "title",
            "doi",
            "authors",
            "journal",
            "issn",
            "year",
            "document type",
            "abstract",
            "author keywords",
            "source",
        ]
        rows = [
            {
                "title": "Low-temperature pulse heating of lithium-ion battery packs",
                "doi": "10.1000/finder-v2.relevant",
                "authors": "Li Chen; Wei Zhang",
                "journal": "Applied Energy",
                "issn": "0306-2619",
                "year": "2025",
                "document type": "article",
                "abstract": "A battery pack experiment evaluates pulse heating below zero degrees Celsius.",
                "author keywords": "lithium-ion battery; low temperature; pulse heating",
                "source": "scopus-export",
            },
            {
                "title": "Optimal scheduling of regional electricity markets",
                "doi": "10.1000/finder-v2.noise",
                "authors": "Alex Smith; Bo Wu",
                "journal": "Applied Energy",
                "issn": "0306-2619",
                "year": "2025",
                "document type": "article",
                "abstract": "A market-clearing model schedules generators and transmission assets.",
                "author keywords": "electricity market; scheduling",
                "source": "wos-export",
            },
        ]
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
        return path

    def run_import(self, root: Path, *extra: str) -> Path:
        output = root / "output"
        status = finder.main(
            [
                "run",
                "--mode",
                "quick",
                "--query",
                "low-temperature lithium-ion battery heating",
                "--confirm-scope",
                "--input",
                str(self.write_input(root)),
                "--journal-profile",
                str(PROFILE),
                "--warning-profile",
                str(WARNINGS),
                "--from-year",
                "2021",
                "--to-year",
                "2026",
                "--skip-download",
                "--output-dir",
                str(output),
                *extra,
            ]
        )
        self.assertEqual(0, status)
        return output

    def test_schema_v2_and_topic_screening_are_public_contract(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = self.run_import(Path(directory))
            with (output / "02-paper-ledger.csv").open(encoding="utf-8", newline="") as handle:
                reader = csv.DictReader(handle)
                fields = set(reader.fieldnames or [])
                rows = list(reader)
            self.assertTrue(REQUIRED_V2_FIELDS.issubset(fields))
            self.assertEqual({"2.0"}, {row["schema_version"] for row in rows})
            self.assertTrue({row["decision"] for row in rows}.issubset({"include", "exclude", "human-review"}))
            relevant = next(row for row in rows if row["doi"] == "10.1000/finder-v2.relevant")
            noise = next(row for row in rows if row["doi"] == "10.1000/finder-v2.noise")
            self.assertIn(relevant["topic_relevance"], {"high", "medium"})
            self.assertEqual("include", relevant["decision"])
            self.assertEqual("low", noise["topic_relevance"])
            self.assertEqual("exclude", noise["decision"])
            self.assertIn("topic", noise["decision_reason"].lower())

    def test_v2_run_writes_reproducibility_and_source_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = self.run_import(Path(directory), "--seed-doi", "10.1000/not-retrieved")
            manifest = json.loads((output / "06-search-manifest.json").read_text(encoding="utf-8"))
            status = json.loads((output / "07-source-status.json").read_text(encoding="utf-8"))
            recall = (output / "08-recall-report.md").read_text(encoding="utf-8")
            self.assertEqual("2.0", manifest["schema_version"])
            self.assertEqual("quick", manifest["mode"])
            self.assertIn("queries", manifest)
            self.assertEqual("2.0", status["schema_version"])
            self.assertTrue(status["sources"])
            self.assertIn("10.1000/not-retrieved", recall)
            self.assertIn("not retrieved", recall.lower())

    def test_systematic_mode_requires_scope_confirmation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaises(SystemExit) as raised:
                finder.main(
                    [
                        "run",
                        "--mode",
                        "systematic",
                        "--query",
                        "battery thermal management",
                        "--input",
                        str(self.write_input(root)),
                        "--journal-profile",
                        str(PROFILE),
                        "--warning-profile",
                        str(WARNINGS),
                        "--skip-download",
                        "--output-dir",
                        str(root / "output"),
                    ]
                )
            self.assertIn("confirm", str(raised.exception).lower())

    def test_confirmed_systematic_run_generates_review_page(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "systematic-output"
            status = finder.main([
                "run", "--mode", "systematic", "--confirm-scope",
                "--scope-note", "include pack-level heating experiments",
                "--query", "low-temperature lithium-ion battery heating",
                "--input", str(self.write_input(root)),
                "--journal-profile", str(PROFILE),
                "--warning-profile", str(WARNINGS),
                "--skip-download", "--output-dir", str(output),
            ])
            self.assertEqual(0, status)
            page = (output / "09-candidate-review.html").read_text(encoding="utf-8")
            self.assertIn("year-filter", page)
            manifest = json.loads((output / "06-search-manifest.json").read_text(encoding="utf-8"))
            self.assertTrue(manifest["confirmed_scope"])
            self.assertEqual(["include pack-level heating experiments"], manifest["scope_notes"])

    def test_citation_expansion_candidates_join_v2_ledger_and_manifest(self) -> None:
        original_expand = finder.citation_expansion.expand_citations
        original_preflight = finder.preflight_sources

        def fake_expand(*args, **kwargs):
            return {
                "schema_version": "1.0",
                "metadata_only": True,
                "seeds": ["10.1000/seed"],
                "directions": ["reference", "cited-by"],
                "candidates": [{
                    "openalex_id": "W99",
                    "source_record_ids": "https://openalex.org/W99",
                    "doi": "10.1000/citation-candidate",
                    "title": "Experimental battery pack heating under low-temperature conditions",
                    "authors": "A. Researcher; B. Researcher",
                    "first_author": "A. Researcher",
                    "journal": "Applied Energy",
                    "journal_issn_eissn": "0306-2619",
                    "publication_date": "2025-01-01",
                    "document_type": "research article",
                    "abstract": "An experiment evaluates low-temperature heating of a lithium-ion battery pack.",
                    "metadata_source": "OpenAlex",
                    "source_tier": "T1",
                    "citation_count": "3",
                }],
                "rounds": [{
                    "round": 1, "hits": 1, "unique_additions": 1,
                    "duplicate_hits": 0, "known_hits": 0, "complete": True,
                }],
                "failures": [],
                "partial": False,
                "resumed_seed_requests": 0,
                "saturation": {
                    "hint_reached": True,
                    "message": "Low-yield hint",
                    "disclaimer": "A stopping hint is not proof of complete recall.",
                },
            }

        finder.citation_expansion.expand_citations = fake_expand
        finder.preflight_sources = lambda **kwargs: finder.SourceRunReport()
        try:
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                output = root / "citation-output"
                status = finder.main([
                    "run", "--mode", "quick",
                    "--confirm-scope",
                    "--query", "low-temperature lithium-ion battery heating",
                    "--input", str(self.write_input(root)),
                    "--seed-doi", "10.1000/seed", "--expand-citations",
                    "--journal-profile", str(PROFILE),
                    "--warning-profile", str(WARNINGS),
                    "--skip-download", "--output-dir", str(output),
                ])
                self.assertEqual(0, status)
                with (output / "02-paper-ledger.csv").open(encoding="utf-8", newline="") as handle:
                    rows = list(csv.DictReader(handle))
                candidate = next(row for row in rows if row["doi"] == "10.1000/citation-candidate")
                self.assertEqual("2.0", candidate["schema_version"])
                self.assertEqual("include", candidate["decision"])
                manifest = json.loads((output / "06-search-manifest.json").read_text(encoding="utf-8"))
                self.assertEqual(1, manifest["citation_expansion"]["candidate_count"])
                self.assertIn("stopping hint", manifest["stop_reason"])
        finally:
            finder.citation_expansion.expand_citations = original_expand
            finder.preflight_sources = original_preflight


if __name__ == "__main__":
    unittest.main()
