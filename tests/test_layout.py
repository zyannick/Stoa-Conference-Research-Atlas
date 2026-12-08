"""Unit and integration tests for pluggable map layout and semantic neighbor engines."""

from __future__ import annotations

import importlib.util
import tempfile
import unittest
from collections.abc import Sequence
from pathlib import Path

from conference_atlas.domain.models import ClusterLink, ClusterRecord, PaperRecord
from conference_atlas.ingestion.layout import (
    EmbeddingCache,
    HashLayoutEngine,
    LayoutEngine,
    LayoutResult,
    MissingDependencyError,
    NeuralUmapLayoutEngine,
    TfidfUmapLayoutEngine,
    build_paper_text,
    compute_category_centers,
    compute_cluster_links,
    compute_cross_conference_neighbors,
    compute_venue_convergence,
    content_hash,
    create_layout_engine,
    normalize_2d_coords,
)
from conference_atlas.ingestion.pipeline import build_database
from conference_atlas.storage.repository import AtlasRepository
from tests.helpers import write_sample_seeds

HAS_SEMANTIC_CPU = all(
    importlib.util.find_spec(pkg) is not None for pkg in ("numpy", "sklearn", "umap")
)


class _StubSemanticLayoutEngine(LayoutEngine):
    """Deterministic semantic layout engine for testing storage & API without ML deps."""

    method = "neural-umap"

    def compute(
        self,
        papers: Sequence[PaperRecord],
        categories: Sequence[str],
    ) -> LayoutResult:
        coords = {
            paper.id: (round(0.1 + 0.12 * idx, 4), round(0.2 + 0.1 * idx, 4))
            for idx, paper in enumerate(papers)
        }
        # Link every paper to the first paper from a different conference
        neighbors: list[tuple[str, str, float, int]] = []
        for paper in papers:
            rank = 1
            for candidate in papers:
                if candidate.conference != paper.conference:
                    neighbors.append((paper.id, candidate.id, round(0.92 - 0.05 * rank, 4), rank))
                    rank += 1
                    if rank > 2:
                        break
        centers = compute_category_centers(categories, [coords[p.id] for p in papers])
        clusters = [
            ClusterRecord(
                id=0,
                label="Reasoning · Language",
                keywords="Reasoning, Language",
                category=categories[0],
                paper_count=2,
                venue_counts={"NeurIPS": 2},
                convergence=0.0,
                x=0.2,
                y=0.3,
            ),
            ClusterRecord(
                id=1,
                label="Generative · Multimodal",
                keywords="Generative, Multimodal",
                category=categories[2 % len(categories)],
                paper_count=2,
                venue_counts={"ICLR": 1, "ICML": 1},
                convergence=0.5,
                x=0.5,
                y=0.5,
            ),
            ClusterRecord(
                id=2,
                label="3D Vision · Gaussian Splatting",
                keywords="3D Vision, Gaussian Splatting",
                category=categories[-1],
                paper_count=2,
                venue_counts={"CVPR": 2},
                convergence=0.0,
                x=0.8,
                y=0.7,
            ),
        ]
        assignments = {p.id: idx % 3 for idx, p in enumerate(papers)}
        # 0 -> 1 (0.88) -> 2 (0.86) is much smoother than weak direct edge 0 -> 2 (0.40)
        cluster_links = [
            ClusterLink(source_id=0, target_id=1, similarity=0.88, rank=1),
            ClusterLink(source_id=0, target_id=2, similarity=0.40, rank=2),
            ClusterLink(source_id=1, target_id=0, similarity=0.88, rank=1),
            ClusterLink(source_id=1, target_id=2, similarity=0.86, rank=2),
            ClusterLink(source_id=2, target_id=1, similarity=0.86, rank=1),
            ClusterLink(source_id=2, target_id=0, similarity=0.40, rank=2),
        ]
        return LayoutResult(
            method=self.method,
            model="stub/bge-small",
            coords=coords,
            neighbors=neighbors,
            category_centers=centers,
            clusters=clusters,
            cluster_assignments=assignments,
            cluster_links=cluster_links,
        )


class LayoutUnitTests(unittest.TestCase):
    def test_build_paper_text_and_content_hash(self) -> None:
        paper = PaperRecord(
            id="CVPR-1",
            conference="CVPR",
            year=2026,
            title="Gaussian Splatting",
            source_topic="3D Vision",
            abstract="Fast novel view synthesis.",
        )
        text = build_paper_text(paper)
        self.assertIn("Gaussian Splatting", text)
        self.assertIn("3D Vision", text)
        self.assertIn("Fast novel view synthesis.", text)
        self.assertEqual(content_hash(text), content_hash(text))
        self.assertNotEqual(content_hash(text), content_hash(text + " extra"))

    def test_normalize_2d_coords_respects_padding_and_outliers(self) -> None:
        self.assertEqual(normalize_2d_coords([]), [])
        self.assertEqual(normalize_2d_coords([(42.0, -7.0)]), [(0.5, 0.5)])

        points = [(float(i), float(i * 2)) for i in range(100)]
        points.append((10_000.0, -10_000.0))  # extreme outlier
        norm = normalize_2d_coords(points, pad=0.06, clip_percentile=1.0)
        self.assertEqual(len(norm), len(points))
        for x, y in norm:
            self.assertGreaterEqual(x, 0.06)
            self.assertLessEqual(x, 0.94)
            self.assertGreaterEqual(y, 0.06)
            self.assertLessEqual(y, 0.94)
        # Main distribution should not be collapsed near 0.06 due to outlier clipping
        self.assertGreater(norm[50][0], 0.40)

    def test_compute_category_centers_uses_median(self) -> None:
        centers = compute_category_centers(
            ["Vision & multimodal", "Vision & multimodal", "Vision & multimodal"],
            [(0.1, 0.2), (0.2, 0.3), (0.99, 0.99)],
        )
        self.assertEqual(centers["Vision & multimodal"], (0.2, 0.3))

    def test_create_layout_engine_variants_and_validation(self) -> None:
        self.assertIsInstance(create_layout_engine("hash"), HashLayoutEngine)
        self.assertIsInstance(create_layout_engine("tfidf-umap"), TfidfUmapLayoutEngine)
        self.assertIsInstance(create_layout_engine("neural-umap"), NeuralUmapLayoutEngine)
        with self.assertRaises(ValueError):
            create_layout_engine("unknown-layout")

    def test_missing_dependency_error_is_actionable(self) -> None:
        if HAS_SEMANTIC_CPU:
            self.skipTest("Optional semantic-cpu dependencies are installed")
        paper = PaperRecord(id="P1", conference="CVPR", year=2026, title="Test")
        with self.assertRaises(MissingDependencyError) as ctx:
            TfidfUmapLayoutEngine().compute([paper], ["Vision & multimodal"])
        self.assertIn("semantic-cpu", str(ctx.exception))


class SemanticPipelineIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.seed_dir = base / "seed"
        self.db_path = base / "atlas.db"
        write_sample_seeds(self.seed_dir)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_semantic_layout_populates_neighbors_and_meta(self) -> None:
        report = build_database(
            self.db_path,
            self.seed_dir,
            online=False,
            layout_engine=_StubSemanticLayoutEngine(),
        )
        self.assertEqual(report.layout_method, "neural-umap")
        self.assertEqual(report.layout_model, "stub/bge-small")
        self.assertEqual(report.cluster_count, 3)
        self.assertEqual(report.cluster_link_count, 6)
        self.assertGreater(report.neighbor_count, 0)

        self.assertAlmostEqual(
            compute_venue_convergence({"NeurIPS": 10, "ICLR": 10, "ICML": 10, "CVPR": 10}, 4),
            1.0,
            places=4,
        )
        self.assertEqual(compute_venue_convergence({"CVPR": 10}, 4), 0.0)

        repo = AtlasRepository(self.db_path)
        meta = repo.get_meta()
        self.assertEqual(meta["layout"], {"method": "neural-umap", "model": "stub/bge-small"})
        self.assertEqual(meta["clusters"], 3)
        self.assertIn("Vision & multimodal", meta["category_centers"])

        clusters = repo.get_clusters()
        self.assertEqual(len(clusters), 3)
        c0 = next(c for c in clusters if c["id"] == 0)
        self.assertEqual(c0["label"], "Reasoning · Language")
        self.assertEqual([n["id"] for n in c0["neighbors"]], [1, 2])
        self.assertAlmostEqual(c0["neighbors"][0]["similarity"], 0.88, places=4)

        # Dijkstra should pick smooth 2-hop bridge 0 -> 1 -> 2 over weak direct jump 0 -> 2
        path = repo.find_cluster_path(0, 2)
        self.assertIsNotNone(path)
        assert path is not None
        self.assertEqual([h["id"] for h in path["hops"]], [0, 1, 2])
        self.assertEqual(path["total_hops"], 2)
        self.assertAlmostEqual(path["avg_similarity"], 0.87, places=4)

        self_path = repo.find_cluster_path(1, 1)
        self.assertIsNotNone(self_path)
        assert self_path is not None
        self.assertEqual(self_path["total_hops"], 0)
        self.assertIsNone(repo.find_cluster_path(0, 999))

        paper = repo.get_paper("NeurIPS-1001")
        self.assertIsNotNone(paper)
        assert paper is not None
        self.assertEqual(paper["neighbor_mode"], "semantic")
        self.assertIsNotNone(paper["cluster"])
        self.assertEqual(len(paper["same_area"]), 2)
        self.assertIn("x", paper["same_area"][0])
        self.assertAlmostEqual(paper["same_area"][0]["similarity"], 0.87, places=4)
        self.assertNotEqual(paper["same_area"][0]["conference"], "NeurIPS")

        stats = repo.get_stats()
        self.assertEqual(stats["neighbors"], report.neighbor_count)
        self.assertEqual(stats["layout"]["method"], "neural-umap")

    @unittest.skipUnless(HAS_SEMANTIC_CPU, "Requires optional semantic-cpu dependencies")
    def test_real_tfidf_umap_and_embedding_cache(self) -> None:
        import numpy as np

        report = build_database(
            self.db_path,
            self.seed_dir,
            online=False,
            layout="tfidf-umap",
        )
        self.assertEqual(report.layout_method, "tfidf-umap")
        self.assertGreater(report.neighbor_count, 0)

        # Verify exact cross-conference neighbor filtering
        vecs = np.asarray(
            [
                [1.0, 0.0],
                [0.99, 0.14],  # same conference as 0
                [0.8, 0.6],  # different conference
            ],
            dtype=np.float32,
        )
        vecs /= np.linalg.norm(vecs, axis=1, keepdims=True)
        nbrs = compute_cross_conference_neighbors(
            ["A1", "A2", "B1"], ["NeurIPS", "NeurIPS", "CVPR"], vecs, top_k=2
        )
        a1_nbrs = [n for n in nbrs if n[0] == "A1"]
        self.assertEqual(len(a1_nbrs), 1)
        self.assertEqual(a1_nbrs[0][1], "B1")

        # Verify cluster link graph ensures connectivity even with top_k=1 across 2 pairs
        centroids = np.asarray(
            [
                [1.0, 0.0, 0.0],
                [0.98, 0.19, 0.0],
                [0.0, 0.15, 0.99],
                [0.0, 0.0, 1.0],
            ],
            dtype=np.float32,
        )
        links = compute_cluster_links(centroids, top_k=1)
        # Undirected reachability check from node 0 to node 3
        undirected: dict[int, set[int]] = {i: set() for i in range(4)}
        for link in links:
            undirected[link.source_id].add(link.target_id)
            undirected[link.target_id].add(link.source_id)
        visited = {0}
        stack = [0]
        while stack:
            cur = stack.pop()
            for nxt in undirected[cur]:
                if nxt not in visited:
                    visited.add(nxt)
                    stack.append(nxt)
        self.assertEqual(visited, {0, 1, 2, 3})

        # Verify embedding cache roundtrip
        cache = EmbeddingCache(Path(self._tmp.name) / "cache", "BAAI/bge-small-en-v1.5")
        cache.save(["A1", "B1"], ["h1", "h2"], vecs[:2])
        loaded = cache.load()
        self.assertEqual(set(loaded.keys()), {"A1", "B1"})
        self.assertEqual(loaded["A1"][0], "h1")


if __name__ == "__main__":
    unittest.main()
