"""Unit tests for all four conference ingestion adapters and the adapter registry."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from conference_atlas.ingestion.enrich_cvpr import extract_arxiv_id, extract_cvf_abstract
from conference_atlas.ingestion.registry import get_adapters
from conference_atlas.ingestion.sources import (
    CVPRAdapter,
    ICLRAdapter,
    ICMLAdapter,
    NeurIPSAdapter,
)
from conference_atlas.ingestion.sources.icml import extract_bibtex_field
from tests.helpers import write_sample_seeds


class SourceAdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.seed_dir = Path(self._tmp.name)
        write_sample_seeds(self.seed_dir)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_registry_resolves_case_insensitive_and_rejects_unknown(self) -> None:
        selected = get_adapters(["cvpr", "NeurIPS", "CVPR"])
        self.assertEqual([a.venue.key for a in selected], ["CVPR", "NeurIPS"])
        with self.assertRaises(ValueError):
            get_adapters(["ECCV"])

    def test_neurips_adapter_tracks_abstracts_and_oral_deduplication(self) -> None:
        adapter = NeurIPSAdapter()
        papers = list(adapter.iter_papers(self.seed_dir))
        self.assertEqual(len(papers), 2)
        first, second = papers
        self.assertEqual(first.id, "NeurIPS-1001")
        self.assertEqual(first.openreview_url, "https://openreview.net/forum?id=abc123")
        self.assertEqual(first.url, "https://neurips.cc/virtual/2026/poster/1001")
        self.assertIn("chain-of-thought", first.abstract.lower())
        self.assertEqual(first.extra["track"], "Main Conference")
        self.assertEqual(first.extra["pdf_url"], "https://openreview.net/pdf?id=abc123")
        self.assertIn("Orals 1A Reasoning", str(first.extra["session"]))
        self.assertEqual(second.extra["track"], "Evaluations & Datasets")

    def test_iclr_adapter_filters_main_conference_and_deduplicates_orals(self) -> None:
        papers = list(ICLRAdapter().iter_papers(self.seed_dir))
        self.assertEqual(len(papers), 1)
        paper = papers[0]
        self.assertEqual(paper.id, "ICLR-42")
        self.assertEqual(paper.title, "FlowAlign: Rectified Flow Matching for Video Generation")
        self.assertIn("FlowAlign", paper.abstract)
        self.assertEqual(paper.url, "https://iclr.cc/virtual/2026/poster/42")
        self.assertEqual(paper.openreview_url, "https://openreview.net/forum?id=iclr42")
        self.assertIn("Poster Session 1", str(paper.extra["session"]))
        self.assertIn("Oral Session 1A", str(paper.extra["session"]))

    def test_icml_adapter_and_nested_bibtex_braces(self) -> None:
        entry = "  abstract = {Sharp {O(1/T)} rate for {SGD}.},\n"
        self.assertEqual(extract_bibtex_field(entry, "abstract"), "Sharp {O(1/T)} rate for {SGD}.")

        papers = list(ICMLAdapter().iter_papers(self.seed_dir))
        self.assertEqual(len(papers), 1)
        self.assertEqual(papers[0].id, "ICML-diaz26a")
        self.assertEqual(papers[0].title, "MetaDistill: Convergence Bounds in ℝ²")
        self.assertIn("convergence bounds", papers[0].abstract)

    def test_cvpr_adapter_extracts_links_authors_pages_and_bibtex(self) -> None:
        papers = list(CVPRAdapter().iter_papers(self.seed_dir))
        self.assertEqual(len(papers), 2)

        first, second = papers
        self.assertEqual(first.id, "CVPR-Yang_DirectFisheye-GS_CVPR_2026_paper")
        self.assertEqual(first.conference, "CVPR")
        self.assertEqual(first.authors, "Zhengxian Yang, Tao Yu")
        self.assertEqual(
            first.url,
            "https://openaccess.thecvf.com/content/CVPR2026/html/Yang_DirectFisheye-GS_CVPR_2026_paper.html",
        )
        self.assertEqual(
            first.extra["pdf_url"],
            "https://openaccess.thecvf.com/content/CVPR2026/papers/Yang_DirectFisheye-GS_CVPR_2026_paper.pdf",
        )
        self.assertTrue(str(first.extra["supp_url"]).endswith(".zip"))
        self.assertEqual(first.extra["arxiv_url"], "https://arxiv.org/abs/2604.00648")
        self.assertEqual(first.extra["pages"], "4942-4952")
        self.assertIn("@InProceedings{Yang_2026_CVPR", str(first.extra["bibtex"]))

        self.assertEqual(second.title, "Category-Unified 3D Single Object Tracking & Pose Estimation")
        self.assertNotIn("arxiv_url", second.extra)
        self.assertTrue(str(second.extra["supp_url"]).endswith(".pdf"))

    def test_cvpr_abstract_enrichment_helpers(self) -> None:
        self.assertEqual(extract_arxiv_id("https://arxiv.org/abs/2604.00648v2"), "2604.00648")
        self.assertEqual(extract_arxiv_id("https://example.com/none"), "")
        sample_html = '<div id="abstract">\n  We introduce <b>Gabor</b> splatting.\n</div>'
        self.assertEqual(extract_cvf_abstract(sample_html), "We introduce Gabor splatting.")


if __name__ == "__main__":
    unittest.main()
