"""Pluggable 2D map layout, micro-clustering, and cross-conference semantic neighbor engines.

Supported modes:
- ``hash``: Zero-dependency deterministic BLAKE2b disc layout around area centers.
- ``tfidf-umap``: Lightweight CPU-only TF-IDF + TruncatedSVD (LSA) + UMAP + micro-clusters + k-NN.
- ``neural-umap``: Dense neural embeddings (SentenceTransformers, with content-addressed
  on-disk vector cache) + UMAP + c-TF-IDF micro-clusters + exact cross-conference cosine k-NN.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
from abc import ABC, abstractmethod
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from statistics import median
from typing import Any

from conference_atlas.domain.models import ClusterLink, ClusterRecord, PaperRecord
from conference_atlas.domain.taxonomy import CATEGORY_CENTERS, compute_map_position

LOGGER = logging.getLogger(__name__)

VALID_LAYOUTS = ("hash", "tfidf-umap", "neural-umap")
DEFAULT_NEURAL_MODEL = "BAAI/bge-small-en-v1.5"
DEFAULT_TOP_K_NEIGHBORS = 6
DEFAULT_TOP_K_CLUSTER_LINKS = 8

# Domain-generic boilerplate tokens suppressed during c-TF-IDF cluster naming so labels
# surface concrete research themes rather than "Deep Learning Method".
_CLUSTER_STOPWORDS: frozenset[str] = frozenset(
    {
        "ai",
        "algorithm",
        "algorithms",
        "analysis",
        "approach",
        "approaches",
        "based",
        "beyond",
        "data",
        "deep",
        "effective",
        "efficient",
        "enhanced",
        "fast",
        "framework",
        "general",
        "high",
        "improved",
        "improving",
        "large",
        "learn",
        "learning",
        "machine",
        "method",
        "methods",
        "model",
        "modeling",
        "models",
        "multi",
        "network",
        "networks",
        "neural",
        "new",
        "novel",
        "paper",
        "performance",
        "pre",
        "proceedings",
        "real",
        "rethinking",
        "robust",
        "scalable",
        "self",
        "study",
        "system",
        "systems",
        "task",
        "tasks",
        "time",
        "toward",
        "towards",
        "training",
        "unified",
        "understanding",
        "using",
        "via",
        "2026",
        "cvpr",
        "iclr",
        "icml",
        "neurips",
        "ieee",
        "cvf",
    }
)

_ACRONYM_TOKENS: dict[str, str] = {
    "3d": "3D",
    "4d": "4D",
    "3dgs": "3DGS",
    "ai": "AI",
    "cot": "CoT",
    "dna": "DNA",
    "eeg": "EEG",
    "fmri": "fMRI",
    "gan": "GAN",
    "gnn": "GNN",
    "gnns": "GNNs",
    "gpu": "GPU",
    "kv": "KV",
    "lidar": "LiDAR",
    "llm": "LLM",
    "llms": "LLMs",
    "lora": "LoRA",
    "mllm": "MLLM",
    "mllms": "MLLMs",
    "moe": "MoE",
    "mri": "MRI",
    "nerf": "NeRF",
    "nlp": "NLP",
    "ode": "ODE",
    "pde": "PDE",
    "pdes": "PDEs",
    "rag": "RAG",
    "rl": "RL",
    "rlhf": "RLHF",
    "rna": "RNA",
    "sde": "SDE",
    "sgd": "SGD",
    "slam": "SLAM",
    "ssm": "SSM",
    "vla": "VLA",
    "vlm": "VLM",
    "vlms": "VLMs",
}


class MissingDependencyError(RuntimeError):
    """Raised when a semantic layout mode is requested without its optional ML extras."""


@dataclass(frozen=True, slots=True)
class LayoutResult:
    """Output produced by a LayoutEngine for a corpus of papers."""

    method: str
    model: str
    coords: dict[str, tuple[float, float]]
    neighbors: list[tuple[str, str, float, int]]
    category_centers: dict[str, tuple[float, float]]
    clusters: list[ClusterRecord] = field(default_factory=list)
    cluster_assignments: dict[str, int] = field(default_factory=dict)
    cluster_links: list[ClusterLink] = field(default_factory=list)


def build_paper_text(paper: PaperRecord) -> str:
    """Build a compact semantic text representation for embedding/TF-IDF models."""
    parts = [paper.title.strip()]
    if paper.source_topic and "proceedings" not in paper.source_topic.lower():
        parts.append(paper.source_topic.strip())
    body = paper.summary.strip() or paper.abstract.strip()
    if body:
        parts.append(body[:1200])
    elif paper.keywords:
        parts.append(paper.keywords.strip())
    return ". ".join(part for part in parts if part)


def content_hash(text: str) -> str:
    """Deterministic short digest used to detect changed paper text in the embedding cache."""
    return hashlib.blake2b(text.encode("utf-8"), digest_size=12).hexdigest()


def _model_slug(model_name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "_", model_name).strip("_") or "model"


def _format_phrase(phrase: str) -> str:
    words = phrase.split()
    formatted: list[str] = []
    for word in words:
        lower = word.lower()
        if lower in _ACRONYM_TOKENS:
            formatted.append(_ACRONYM_TOKENS[lower])
        elif len(word) <= 2 and word.isalpha():
            formatted.append(word.lower())
        else:
            formatted.append(word.capitalize())
    return " ".join(formatted)


def compute_venue_convergence(venue_counts: dict[str, int], num_venues: int) -> float:
    """Compute normalized Shannon entropy in [0.0, 1.0] across conference counts."""
    total = sum(venue_counts.values())
    if total <= 0 or num_venues <= 1:
        return 0.0
    entropy = 0.0
    for count in venue_counts.values():
        if count > 0:
            p = count / total
            entropy -= p * math.log(p)
    return round(min(1.0, max(0.0, entropy / math.log(num_venues))), 4)


def normalize_2d_coords(
    raw_xy: Sequence[tuple[float, float]],
    *,
    pad: float = 0.06,
    clip_percentile: float = 0.5,
) -> list[tuple[float, float]]:
    """Scale arbitrary 2D coordinates into [pad, 1 - pad] with optional outlier clipping."""
    if not raw_xy:
        return []
    n = len(raw_xy)
    if n == 1:
        return [(0.5, 0.5)]

    xs = [float(p[0]) for p in raw_xy]
    ys = [float(p[1]) for p in raw_xy]

    def _bounds(values: list[float]) -> tuple[float, float]:
        ordered = sorted(values)
        if n >= 50 and clip_percentile > 0:
            lo_idx = max(0, int((clip_percentile / 100.0) * (n - 1)))
            hi_idx = min(n - 1, int(((100.0 - clip_percentile) / 100.0) * (n - 1)))
            lo, hi = ordered[lo_idx], ordered[hi_idx]
        else:
            lo, hi = ordered[0], ordered[-1]
        if hi <= lo:
            return lo - 1.0, hi + 1.0
        return lo, hi

    x_lo, x_hi = _bounds(xs)
    y_lo, y_hi = _bounds(ys)
    span = 1.0 - 2.0 * pad

    normalized: list[tuple[float, float]] = []
    for x, y in zip(xs, ys, strict=True):
        nx = min(1.0, max(0.0, (x - x_lo) / (x_hi - x_lo)))
        ny = min(1.0, max(0.0, (y - y_lo) / (y_hi - y_lo)))
        normalized.append((round(pad + nx * span, 5), round(pad + ny * span, 5)))
    return normalized


def compute_category_centers(
    categories: Sequence[str],
    coords: Sequence[tuple[float, float]],
) -> dict[str, tuple[float, float]]:
    """Compute robust median (x, y) cluster label centers per broad area."""
    grouped_x: dict[str, list[float]] = defaultdict(list)
    grouped_y: dict[str, list[float]] = defaultdict(list)
    for cat, (x, y) in zip(categories, coords, strict=True):
        grouped_x[cat].append(x)
        grouped_y[cat].append(y)

    centers: dict[str, tuple[float, float]] = {}
    for cat in grouped_x:
        centers[cat] = (round(median(grouped_x[cat]), 5), round(median(grouped_y[cat]), 5))
    return centers


def compute_cluster_links(
    centroids: Any,
    *,
    top_k: int = DEFAULT_TOP_K_CLUSTER_LINKS,
) -> list[ClusterLink]:
    """Build a connected k-NN cosine similarity graph over L2-normalized cluster centroids."""
    import numpy as np

    mat = np.asarray(centroids, dtype=np.float32)
    k_clusters = int(mat.shape[0]) if mat.ndim == 2 else 0
    if k_clusters < 2 or top_k <= 0:
        return []

    norms = np.linalg.norm(mat, axis=1, keepdims=True)
    norms = np.where(norms > 0, norms, 1.0)
    unit = mat / norms

    sims = unit @ unit.T
    np.fill_diagonal(sims, -np.inf)

    eff_k = min(top_k, k_clusters - 1)
    adj: dict[int, dict[int, float]] = {i: {} for i in range(k_clusters)}
    for src in range(k_clusters):
        row = sims[src]
        top_idx = np.argsort(row)[::-1][:eff_k]
        for dst in top_idx:
            score = float(row[int(dst)])
            if np.isfinite(score):
                adj[src][int(dst)] = round(score, 4)

    # Ensure undirected graph connectivity via Union-Find so any two clusters have a path.
    parent = list(range(k_clusters))

    def _find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def _union(a: int, b: int) -> None:
        ra, rb = _find(a), _find(b)
        if ra != rb:
            parent[rb] = ra

    for src, nbrs in adj.items():
        for dst in nbrs:
            _union(src, dst)

    while len({_find(i) for i in range(k_clusters)}) > 1:
        best_sim = -math.inf
        best_pair: tuple[int, int] | None = None
        for i in range(k_clusters):
            ri = _find(i)
            for j in range(i + 1, k_clusters):
                if _find(j) != ri:
                    score = float(sims[i, j])
                    if score > best_sim:
                        best_sim = score
                        best_pair = (i, j)
        if best_pair is None or not math.isfinite(best_sim):
            break
        u, v = best_pair
        rounded = round(best_sim, 4)
        adj[u][v] = rounded
        adj[v][u] = rounded
        _union(u, v)

    links: list[ClusterLink] = []
    for src in range(k_clusters):
        ordered_nbrs = sorted(adj[src].items(), key=lambda pair: (-pair[1], pair[0]))
        for rank, (dst, score) in enumerate(ordered_nbrs, start=1):
            links.append(
                ClusterLink(
                    source_id=src,
                    target_id=dst,
                    similarity=score,
                    rank=rank,
                )
            )
    return links


def compute_semantic_clusters(
    papers: Sequence[PaperRecord],
    categories: Sequence[str],
    coords: Sequence[tuple[float, float]],
    vectors: Any,
    *,
    random_state: int = 42,
) -> tuple[list[ClusterRecord], dict[str, int], list[ClusterLink]]:
    """Discover cross-conference micro-clusters, c-TF-IDF labels, and centroid link graph."""
    import numpy as np
    from sklearn.cluster import MiniBatchKMeans
    from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, TfidfVectorizer

    n = len(papers)
    if n < 6:
        return [], {}, []

    n_clusters = min(160, max(2, round(math.sqrt(n))))
    if n < 40:
        n_clusters = min(n_clusters, max(2, n // 3))

    LOGGER.info("Clustering %d papers into %d semantic micro-clusters", n, n_clusters)
    kmeans = MiniBatchKMeans(
        n_clusters=n_clusters,
        random_state=random_state,
        batch_size=min(2048, max(256, n)),
        n_init=3,
    )
    raw_labels = kmeans.fit_predict(np.asarray(vectors, dtype=np.float32))

    members_by_cluster: dict[int, list[int]] = defaultdict(list)
    for idx, cid in enumerate(raw_labels.tolist()):
        members_by_cluster[int(cid)].append(idx)

    # Re-index clusters sequentially by descending size so IDs 0..K-1 are stable and clean.
    ordered_raw_ids = sorted(
        members_by_cluster,
        key=lambda cid: len(members_by_cluster[cid]),
        reverse=True,
    )

    cluster_docs: list[str] = []
    for raw_cid in ordered_raw_ids:
        member_indices = members_by_cluster[raw_cid]
        # Use titles only for c-TF-IDF so venue-specific source_topic strings do not
        # skew or repeat words in cluster labels.
        cluster_docs.append(" ".join(papers[i].title for i in member_indices))

    combined_stop = list(ENGLISH_STOP_WORDS.union(_CLUSTER_STOPWORDS))
    ctfidf = TfidfVectorizer(
        ngram_range=(1, 3),
        max_features=12_000,
        stop_words=combined_stop,
        token_pattern=r"(?u)\b[a-zA-Z0-9][a-zA-Z0-9-]{1,}\b",
        sublinear_tf=True,
    )
    try:
        term_matrix = ctfidf.fit_transform(cluster_docs)
        vocab = ctfidf.get_feature_names_out()
    except ValueError:
        term_matrix = None
        vocab = np.asarray([], dtype=str)

    active_venue_count = max(1, len({p.conference for p in papers}))
    clusters: list[ClusterRecord] = []
    assignments: dict[str, int] = {}

    vec_mat = np.asarray(vectors, dtype=np.float32)
    centroids = np.empty((len(ordered_raw_ids), vec_mat.shape[1]), dtype=np.float32)

    for new_cid, raw_cid in enumerate(ordered_raw_ids):
        member_indices = members_by_cluster[raw_cid]
        centroids[new_cid] = vec_mat[member_indices].mean(axis=0)
        for idx in member_indices:
            assignments[papers[idx].id] = new_cid

        # Pick top non-overlapping c-TF-IDF keyphrases for a concise human-readable label
        selected_phrases: list[str] = []
        used_tokens: set[str] = set()
        if term_matrix is not None and len(vocab) > 0:
            row_scores = term_matrix[new_cid].toarray().ravel()
            top_indices = np.argsort(row_scores)[::-1][:24]
            for tidx in top_indices:
                if row_scores[tidx] <= 0:
                    break
                phrase = str(vocab[tidx])
                tokens = set(phrase.split())
                # Skip phrases that share half or more of their tokens with already chosen ones
                overlap = len(tokens & used_tokens)
                if overlap > 0 and overlap / len(tokens) >= 0.5:
                    continue
                if any(
                    phrase in existing or existing in phrase
                    for existing in selected_phrases
                ):
                    continue
                selected_phrases.append(phrase)
                used_tokens.update(tokens)
                if len(selected_phrases) >= 5:
                    break

        formatted_phrases = [_format_phrase(p) for p in selected_phrases]
        dominant_category = Counter(categories[i] for i in member_indices).most_common(1)[0][0]
        label = (
            " · ".join(formatted_phrases[:2])
            if formatted_phrases
            else dominant_category
        )
        keywords = ", ".join(formatted_phrases[:5])

        venue_counts = dict(Counter(papers[i].conference for i in member_indices))
        convergence = compute_venue_convergence(venue_counts, active_venue_count)
        cx = round(median(coords[i][0] for i in member_indices), 5)
        cy = round(median(coords[i][1] for i in member_indices), 5)

        clusters.append(
            ClusterRecord(
                id=new_cid,
                label=label,
                keywords=keywords,
                category=dominant_category,
                paper_count=len(member_indices),
                venue_counts=venue_counts,
                convergence=convergence,
                x=cx,
                y=cy,
            )
        )

    cluster_links = compute_cluster_links(centroids)
    return clusters, assignments, cluster_links


def compute_cross_conference_neighbors(
    paper_ids: Sequence[str],
    conferences: Sequence[str],
    vectors: Any,
    *,
    top_k: int = DEFAULT_TOP_K_NEIGHBORS,
    batch_size: int = 1024,
) -> list[tuple[str, str, float, int]]:
    """Compute exact top-k cross-conference cosine neighbors via batched BLAS GEMM.

    ``vectors`` must be an L2-normalized 2D float32 numpy array of shape ``(N, D)``.
    Returns rows of ``(paper_id, neighbor_id, similarity, rank)`` with 1-based rank.
    """
    import numpy as np

    n = len(paper_ids)
    if n < 2 or top_k <= 0:
        return []

    conf_array = np.asarray(conferences)
    if len(set(conferences)) < 2:
        return []

    mat = np.asarray(vectors, dtype=np.float32)
    neighbors: list[tuple[str, str, float, int]] = []

    for start in range(0, n, batch_size):
        end = min(start + batch_size, n)
        sims = mat[start:end] @ mat.T  # shape: (batch, N)
        batch_confs = conf_array[start:end, None]
        same_conf_mask = batch_confs == conf_array[None, :]
        sims[same_conf_mask] = -np.inf

        for row_offset in range(end - start):
            row = sims[row_offset]
            valid_count = int(np.isfinite(row).sum())
            k = min(top_k, valid_count)
            if k <= 0:
                continue
            if k < n:
                top_idx = np.argpartition(row, -k)[-k:]
                top_idx = top_idx[np.argsort(row[top_idx])[::-1]]
            else:
                top_idx = np.argsort(row)[::-1][:k]

            src_id = paper_ids[start + row_offset]
            for rank, nbr_idx in enumerate(top_idx, start=1):
                score = float(row[nbr_idx])
                if not np.isfinite(score):
                    continue
                neighbors.append((src_id, paper_ids[int(nbr_idx)], round(score, 4), rank))

    return neighbors


def _project_umap_2d(
    vectors: Any,
    *,
    n_neighbors: int = 25,
    min_dist: float = 0.12,
    random_state: int = 42,
) -> list[tuple[float, float]]:
    """Project normalized embeddings to 2D via UMAP (with safe small-corpus handling)."""
    import numpy as np

    n = len(vectors)
    if n <= 1:
        return [(0.5, 0.5)] * n
    if n <= 4:
        centered = vectors - np.mean(vectors, axis=0, keepdims=True)
        _, _, vt = np.linalg.svd(centered, full_matrices=False)
        proj = centered @ vt[:2].T
        if proj.shape[1] == 1:
            proj = np.hstack([proj, np.zeros((n, 1), dtype=np.float32)])
        return normalize_2d_coords([(float(p[0]), float(p[1])) for p in proj])

    try:
        import umap
    except ImportError as exc:
        raise MissingDependencyError(
            "UMAP layout requires `umap-learn`. Install with: pip install -e '.[semantic-cpu]'"
        ) from exc

    effective_neighbors = max(2, min(n_neighbors, n - 1))
    umap_cls: Any = umap.UMAP  # type: ignore[attr-defined]
    reducer = umap_cls(
        n_components=2,
        n_neighbors=effective_neighbors,
        min_dist=min_dist,
        metric="cosine",
        random_state=random_state,
    )
    coords_2d = reducer.fit_transform(vectors)
    return normalize_2d_coords([(float(p[0]), float(p[1])) for p in coords_2d])


class LayoutEngine(ABC):
    """Strategy interface for computing 2D map coordinates, clusters, and k-NN neighbors."""

    method: str

    @abstractmethod
    def compute(
        self,
        papers: Sequence[PaperRecord],
        categories: Sequence[str],
    ) -> LayoutResult:
        """Compute coordinates, optional micro-clusters, semantic neighbors, and area centers."""


class HashLayoutEngine(LayoutEngine):
    """Zero-dependency deterministic BLAKE2b disc layout around predefined area centers."""

    method = "hash"

    def compute(
        self,
        papers: Sequence[PaperRecord],
        categories: Sequence[str],
    ) -> LayoutResult:
        coords = {
            paper.id: compute_map_position(paper.id, category)
            for paper, category in zip(papers, categories, strict=True)
        }
        return LayoutResult(
            method=self.method,
            model="blake2b-disc",
            coords=coords,
            neighbors=[],
            category_centers=dict(CATEGORY_CENTERS),
            clusters=[],
            cluster_assignments={},
        )


class TfidfUmapLayoutEngine(LayoutEngine):
    """Lightweight CPU-only semantic layout using TF-IDF + TruncatedSVD + UMAP + k-NN."""

    method = "tfidf-umap"

    def __init__(
        self,
        *,
        svd_components: int = 128,
        max_features: int = 25_000,
        n_neighbors: int = 25,
        top_k: int = DEFAULT_TOP_K_NEIGHBORS,
        random_state: int = 42,
    ) -> None:
        self.svd_components = svd_components
        self.max_features = max_features
        self.n_neighbors = n_neighbors
        self.top_k = top_k
        self.random_state = random_state

    def compute(
        self,
        papers: Sequence[PaperRecord],
        categories: Sequence[str],
    ) -> LayoutResult:
        try:
            import numpy as np
            from sklearn.decomposition import TruncatedSVD
            from sklearn.feature_extraction.text import TfidfVectorizer
            from sklearn.preprocessing import normalize
        except ImportError as exc:
            raise MissingDependencyError(
                "TF-IDF + UMAP layout requires `numpy`, `scikit-learn`, and `umap-learn`. "
                "Install with: pip install -e '.[semantic-cpu]'"
            ) from exc

        texts = [build_paper_text(p) for p in papers]
        n = len(papers)
        LOGGER.info("Computing TF-IDF + TruncatedSVD vectors for %d papers", n)

        min_df = 2 if n >= 20 else 1
        max_df = 0.85 if n >= 10 else 1.0
        vectorizer = TfidfVectorizer(
            max_features=self.max_features,
            ngram_range=(1, 2),
            min_df=min_df,
            max_df=max_df,
            stop_words="english",
            sublinear_tf=True,
        )
        tfidf = vectorizer.fit_transform(texts)
        max_rank = max(1, min(self.svd_components, tfidf.shape[0] - 1, tfidf.shape[1] - 1))

        if max_rank >= 2:
            svd = TruncatedSVD(n_components=max_rank, random_state=self.random_state)
            dense = svd.fit_transform(tfidf).astype(np.float32)
        else:
            dense = tfidf.toarray().astype(np.float32)

        normalized = normalize(dense, norm="l2", axis=1).astype(np.float32)

        LOGGER.info("Projecting %d vectors (%d-dim) with UMAP", n, normalized.shape[1])
        coords_list = _project_umap_2d(
            normalized,
            n_neighbors=self.n_neighbors,
            random_state=self.random_state,
        )

        clusters, assignments, cluster_links = compute_semantic_clusters(
            papers,
            categories,
            coords_list,
            normalized,
            random_state=self.random_state,
        )

        LOGGER.info("Computing top-%d cross-conference cosine neighbors", self.top_k)
        neighbors = compute_cross_conference_neighbors(
            [p.id for p in papers],
            [p.conference for p in papers],
            normalized,
            top_k=self.top_k,
        )
        coords = {p.id: xy for p, xy in zip(papers, coords_list, strict=True)}
        centers = compute_category_centers(categories, coords_list)
        return LayoutResult(
            method=self.method,
            model=f"tfidf-svd-{normalized.shape[1]}",
            coords=coords,
            neighbors=neighbors,
            category_centers=centers,
            clusters=clusters,
            cluster_assignments=assignments,
            cluster_links=cluster_links,
        )


class EmbeddingCache:
    """Content-addressed .npz cache storing float16 dense vectors keyed by (paper_id, text_hash)."""

    def __init__(self, cache_dir: Path, model_name: str) -> None:
        self.path = cache_dir / f"{_model_slug(model_name)}.npz"

    def load(self) -> dict[str, tuple[str, Any]]:
        if not self.path.exists():
            return {}
        import numpy as np

        try:
            with np.load(self.path, allow_pickle=False) as archive:
                ids = archive["ids"].tolist()
                hashes = archive["hashes"].tolist()
                vectors = archive["vectors"].astype(np.float32)
            return {
                str(pid): (str(digest), vectors[idx])
                for idx, (pid, digest) in enumerate(zip(ids, hashes, strict=True))
            }
        except Exception as exc:
            LOGGER.warning("Ignoring corrupt embedding cache %s (%s)", self.path, exc)
            return {}

    def save(self, ids: Sequence[str], hashes: Sequence[str], vectors: Any) -> None:
        import numpy as np

        self.path.parent.mkdir(parents=True, exist_ok=True)
        staging = self.path.with_name(f"{self.path.stem}.part.npz")
        np.savez_compressed(
            staging,
            ids=np.asarray(ids, dtype=str),
            hashes=np.asarray(hashes, dtype=str),
            vectors=np.asarray(vectors, dtype=np.float16),
        )
        staging.replace(self.path)
        LOGGER.info("Saved %d cached embeddings to %s", len(ids), self.path)


class NeuralUmapLayoutEngine(LayoutEngine):
    """High-quality neural embeddings (SentenceTransformers) + UMAP + micro-clusters + k-NN."""

    method = "neural-umap"

    def __init__(
        self,
        *,
        model_name: str = DEFAULT_NEURAL_MODEL,
        cache_dir: Path | None = None,
        batch_size: int = 128,
        n_neighbors: int = 25,
        top_k: int = DEFAULT_TOP_K_NEIGHBORS,
        random_state: int = 42,
    ) -> None:
        self.model_name = model_name
        self.cache_dir = cache_dir
        self.batch_size = batch_size
        self.n_neighbors = n_neighbors
        self.top_k = top_k
        self.random_state = random_state

    def compute(
        self,
        papers: Sequence[PaperRecord],
        categories: Sequence[str],
    ) -> LayoutResult:
        try:
            import numpy as np
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise MissingDependencyError(
                "Neural UMAP layout requires `sentence-transformers` and `umap-learn`. "
                "Install with: pip install -e '.[semantic-neural]'"
            ) from exc

        ids = [p.id for p in papers]
        texts = [build_paper_text(p) for p in papers]
        hashes = [content_hash(t) for t in texts]

        cache = EmbeddingCache(self.cache_dir, self.model_name) if self.cache_dir else None
        cached = cache.load() if cache else {}

        missing_indices: list[int] = []
        missing_texts: list[str] = []
        for idx, (pid, digest, text) in enumerate(zip(ids, hashes, texts, strict=True)):
            entry = cached.get(pid)
            if entry is None or entry[0] != digest:
                missing_indices.append(idx)
                missing_texts.append(text)

        LOGGER.info(
            "Neural embeddings (%s): %d cached hits, %d to encode",
            self.model_name,
            len(papers) - len(missing_indices),
            len(missing_indices),
        )

        new_vectors: Any = None
        if missing_texts:
            encoder = SentenceTransformer(self.model_name)
            new_vectors = encoder.encode(
                missing_texts,
                batch_size=self.batch_size,
                show_progress_bar=False,
                normalize_embeddings=True,
                convert_to_numpy=True,
            ).astype(np.float32)

        dim = (
            int(new_vectors.shape[1])
            if new_vectors is not None and len(new_vectors) > 0
            else int(next(iter(cached.values()))[1].shape[0])
        )
        matrix = np.empty((len(papers), dim), dtype=np.float32)
        new_pos = 0
        missing_set = set(missing_indices)
        for idx, pid in enumerate(ids):
            if idx in missing_set:
                matrix[idx] = new_vectors[new_pos]
                new_pos += 1
            else:
                vec = cached[pid][1]
                norm = float(np.linalg.norm(vec))
                matrix[idx] = vec / norm if norm > 0 else vec

        if cache and missing_indices:
            cache.save(ids, hashes, matrix)

        LOGGER.info("Projecting %d neural embeddings (%d-dim) with UMAP", len(papers), dim)
        coords_list = _project_umap_2d(
            matrix,
            n_neighbors=self.n_neighbors,
            random_state=self.random_state,
        )

        clusters, assignments, cluster_links = compute_semantic_clusters(
            papers,
            categories,
            coords_list,
            matrix,
            random_state=self.random_state,
        )

        LOGGER.info("Computing top-%d cross-conference cosine neighbors", self.top_k)
        neighbors = compute_cross_conference_neighbors(
            ids,
            [p.conference for p in papers],
            matrix,
            top_k=self.top_k,
        )

        coords = {p.id: xy for p, xy in zip(papers, coords_list, strict=True)}
        centers = compute_category_centers(categories, coords_list)
        return LayoutResult(
            method=self.method,
            model=self.model_name,
            coords=coords,
            neighbors=neighbors,
            category_centers=centers,
            clusters=clusters,
            cluster_assignments=assignments,
            cluster_links=cluster_links,
        )


def create_layout_engine(
    layout: str = "hash",
    *,
    embedding_model: str = DEFAULT_NEURAL_MODEL,
    cache_dir: Path | None = None,
    top_k_neighbors: int = DEFAULT_TOP_K_NEIGHBORS,
) -> LayoutEngine:
    """Factory returning the requested LayoutEngine strategy."""
    normalized = layout.strip().lower()
    if normalized == "hash":
        return HashLayoutEngine()
    if normalized == "tfidf-umap":
        return TfidfUmapLayoutEngine(top_k=top_k_neighbors)
    if normalized == "neural-umap":
        return NeuralUmapLayoutEngine(
            model_name=embedding_model,
            cache_dir=cache_dir,
            top_k=top_k_neighbors,
        )
    valid = ", ".join(VALID_LAYOUTS)
    raise ValueError(f"Unknown layout {layout!r}. Valid layouts: {valid}")
