"""Integration tests for atomic database builds and AtlasRepository queries."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from conference_atlas.domain.models import PaperQuery, QuestionQuery
from conference_atlas.ingestion.pipeline import build_database
from conference_atlas.storage.repository import (
    AtlasRepository,
    build_fts_query,
    sanitize_csv_cell,
)
from tests.helpers import write_sample_seeds


class PipelineAndRepositoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.seed_dir = base / "seed"
        self.db_path = base / "atlas.db"
        write_sample_seeds(self.seed_dir)
        self.report = build_database(self.db_path, self.seed_dir, online=False)
        self.repo = AtlasRepository(self.db_path)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_build_report_contains_all_four_venues(self) -> None:
        self.assertEqual(
            self.report.counts,
            {"NeurIPS": 2, "ICLR": 1, "ICML": 1, "CVPR": 2},
        )
        self.assertEqual(self.report.total_papers, 6)
        self.assertEqual(self.report.question_count, 1)
        self.assertTrue(self.db_path.exists())

    def test_meta_and_health_expose_dynamic_venue_registry(self) -> None:
        health = self.repo.health()
        self.assertEqual(health["status"], "ok")
        self.assertEqual(health["papers"], 6)

        meta = self.repo.get_meta()
        self.assertEqual(meta["total"], 6)
        self.assertEqual([v["key"] for v in meta["venues"]], ["NeurIPS", "ICLR", "ICML", "CVPR"])
        self.assertIn("Vision & multimodal", meta["category_centers"])

    def test_fts_search_and_filtering_for_cvpr(self) -> None:
        res = self.repo.search_papers(PaperQuery(q="Gaussian Splatting", conference="CVPR"))
        self.assertEqual(res["total"], 1)
        self.assertEqual(res["items"][0]["conference"], "CVPR")
        self.assertIn("DirectFisheye-GS", res["items"][0]["title"])

        # Punctuation and operators should not break FTS5 syntax
        self.assertEqual(build_fts_query('AND "OR" (foo) bar!'), '"AND"* AND "OR"* AND "foo"* AND "bar"*')
        safe_res = self.repo.search_papers(PaperQuery(q='(fisheye) "AND"'))
        self.assertEqual(safe_res["total"], 0)

    def test_paper_and_question_detail_lookups(self) -> None:
        paper = self.repo.get_paper("NIPS-1")
        self.assertIsNotNone(paper)
        assert paper is not None
        self.assertEqual(len(paper["questions"]), 1)
        self.assertEqual(paper["questions"][0]["id"], "Q1")

        self.assertIsNone(self.repo.get_paper("DOES-NOT-EXIST"))

        q_res = self.repo.search_questions(QuestionQuery(q="test-time", status="verified"))
        self.assertEqual(q_res["total"], 1)
        q_detail = self.repo.get_question("Q1")
        self.assertIsNotNone(q_detail)
        assert q_detail is not None
        self.assertEqual(q_detail["papers"][0]["id"], "NIPS-1")
        self.assertEqual(len(q_detail["answer"]["convergence"]), 1)

    def test_csv_export_neutralizes_formula_injection(self) -> None:
        self.assertEqual(sanitize_csv_cell("=SUM(A1:A2)"), "'=SUM(A1:A2)")
        self.assertEqual(sanitize_csv_cell("Normal Title"), "Normal Title")

        rows = self.repo.export_rows(PaperQuery(conference="NeurIPS"))
        titles = [row[3] for row in rows]
        self.assertIn("'=SUM(A1:A2) Formula Title Safety Check", titles)


if __name__ == "__main__":
    unittest.main()
