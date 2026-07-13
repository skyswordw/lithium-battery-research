from __future__ import annotations

import csv
import json
import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
PLUGIN = ROOT / "plugins" / "lithium-battery-research"
FIXTURES = PLUGIN / "tests" / "fixtures"
EVALS = ROOT / "evals" / "finder-v0.3"
CORPUS = FIXTURES / "finder-v03-openalex.json"
IMPORTS = FIXTURES / "finder-v03-import.csv"
FAILURES = FIXTURES / "finder-v03-failure-schedules.json"
MATRIX = FIXTURES / "acceptance-matrix.csv"


def normalize_doi(value: object) -> str:
    return re.sub(
        r"^https?://(?:dx\.)?doi\.org/",
        "",
        str(value or "").strip().casefold(),
    )


def normalize_title(value: object) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value or "").casefold())


class FinderV03PublicPackTests(unittest.TestCase):
    def test_acceptance_matrix_uses_canonical_decisions_and_output_count(self) -> None:
        with MATRIX.open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            rows = list(reader)
            fields = list(reader.fieldnames or [])
        self.assertEqual(
            ["scenario", "fixture_key", "expected_result", "evidence"],
            fields,
        )
        self.assertEqual(len(rows), len({row["fixture_key"] for row in rows}))
        decisions = "\n".join(row["expected_result"] for row in rows).casefold()
        for legacy in (r"\bincluded\b", r"\bexcluded\b", r"\bmaybe\b", r"human review"):
            self.assertIsNone(re.search(legacy, decisions), legacy)
        for canonical in ("include", "exclude", "human-review"):
            self.assertIn(canonical, decisions)
        output_row = next(row for row in rows if row["scenario"] == "output contract")
        self.assertIn("all nine result files, two control files", output_row["expected_result"])

    def test_frozen_corpus_covers_screening_and_dedup_inputs(self) -> None:
        payload = json.loads(CORPUS.read_text(encoding="utf-8"))
        self.assertEqual("finder-v0.3-corpus-1", payload["fixture_version"])
        openalex = payload["openalex"]["records"]
        crossref = payload["crossref"]["records"]
        with IMPORTS.open(encoding="utf-8", newline="") as handle:
            imports = list(csv.DictReader(handle))

        openalex_dois = {normalize_doi(row.get("doi")) for row in openalex}
        crossref_dois = {normalize_doi(row.get("DOI")) for row in crossref}
        import_dois = {normalize_doi(row.get("doi")) for row in imports}
        self.assertTrue((openalex_dois & crossref_dois) - {""})
        self.assertTrue((openalex_dois & import_dois) - {""})

        doiless_openalex = {
            (normalize_title(row.get("title")), str(row.get("first_author", "")).casefold())
            for row in openalex
            if not normalize_doi(row.get("doi"))
        }
        doiless_imports = {
            (normalize_title(row.get("title")), row.get("first_author", "").casefold())
            for row in imports
            if not normalize_doi(row.get("doi"))
        }
        self.assertTrue(doiless_openalex & doiless_imports)

        self.assertTrue(any(row.get("document_type") == "review" for row in openalex))
        self.assertTrue(any(row.get("is_retracted") is True for row in openalex))
        self.assertTrue(
            any(row.get("journal") == "International Journal of Energy Research" for row in openalex)
        )
        self.assertTrue(any(int(row.get("year") or 0) < 2020 for row in openalex))
        self.assertTrue(any(not row.get("document_type") for row in openalex))
        self.assertTrue(any(not row.get("year") for row in imports))
        self.assertTrue(
            any(
                normalize_doi(row.get("doi"))
                != normalize_doi(row.get("doi_url"))
                for row in openalex
                if row.get("doi_url")
            )
        )
        self.assertTrue(
            any(
                "market" in str(row.get("title", "")).casefold()
                and "battery" not in str(row.get("abstract", "")).casefold()
                for row in openalex
            )
        )
        self.assertTrue(
            any("simulation" in str(row.get("abstract", "")).casefold() for row in openalex)
        )
        self.assertTrue(
            any("conference" in str(row.get("document_type", "")).casefold() for row in openalex)
        )
        self.assertTrue(
            any("materials modification" in row.get("author_keywords", []) for row in openalex)
        )
        self.assertTrue(
            any(
                row.get("oa_status") == "open" and row.get("pdf_url")
                for row in openalex
            )
        )

    def test_frozen_corpus_does_not_embed_screening_answers(self) -> None:
        texts = [
            path.read_text(encoding="utf-8")
            for path in sorted(FIXTURES.glob("finder-v03-*"))
            if path.is_file()
        ]
        serialized = "\n".join(texts).casefold()
        forbidden = {
            "answer_key",
            "expected_answer",
            "expected_decision",
            "ground_truth",
            "hidden_oracle",
            "pass_threshold",
            "screening_decision",
        }
        self.assertFalse(sorted(token for token in forbidden if token in serialized))

    def test_failure_schedules_cover_retry_parse_and_resume_conditions(self) -> None:
        payload = json.loads(FAILURES.read_text(encoding="utf-8"))
        schedules = payload["schedules"]
        by_id = {item["id"]: item for item in schedules}
        self.assertEqual(
            {
                "rate-limit-then-success",
                "permanent-service-unavailable",
                "malformed-success-response",
                "transport-timeout-then-success",
                "pagination-interrupted-after-checkpoint",
            },
            set(by_id),
        )
        self.assertEqual(
            [429, 200],
            [request["status"] for request in by_id["rate-limit-then-success"]["requests"]],
        )
        self.assertTrue(
            all(
                request["status"] == 503
                for request in by_id["permanent-service-unavailable"]["requests"]
            )
        )
        malformed = by_id["malformed-success-response"]["requests"][0]
        self.assertEqual(200, malformed["status"])
        with self.assertRaises(json.JSONDecodeError):
            json.loads(malformed["raw_body"])
        page_one = by_id["pagination-interrupted-after-checkpoint"]["requests"][0]
        self.assertEqual("cursor-page-2", page_one["json"]["meta"]["next_cursor"])
        self.assertTrue(
            all(
                request["status"] == 503
                for request in by_id["pagination-interrupted-after-checkpoint"]["requests"][1:]
            )
        )

    def test_public_eval_pack_has_no_private_or_hidden_evaluator_material(self) -> None:
        files = sorted(path for path in EVALS.rglob("*") if path.is_file())
        self.assertEqual([EVALS / "prompts.json"], files)
        distributable_eval_files = files + sorted(
            path for path in FIXTURES.glob("finder-v03-*") if path.is_file()
        )
        corpus = "\n".join(
            path.read_text(encoding="utf-8") for path in distributable_eval_files
        )
        patterns = {
            "institution identity": r"(?i)重庆大学|faculty\.[a-z0-9.-]+",
            "client-specific wording": r"(?i)\b(?:client|customer)\b|课题组|客户|老师",
            "credentials": r"(?i)(?:password|secret|api[_-]?key|access[_-]?token)\s*[:=]",
            "local path": r"(?:/Users/|/Volumes/|[A-Za-z]:\\Users\\)",
            "hidden evaluation": r"(?i)ground[_ -]?truth|answer[_ -]?key|hidden[_ -]?oracle|rubric",
        }
        findings = [label for label, pattern in patterns.items() if re.search(pattern, corpus)]
        self.assertFalse(findings, f"public eval pollution findings: {findings}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
