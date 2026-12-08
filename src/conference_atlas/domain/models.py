"""Typed domain models for Conference Atlas."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class FeedSpec:
    """Describes a single remote source feed and its local compressed cache name."""

    filename: str
    url: str
    description: str


@dataclass(frozen=True, slots=True)
class VenueSpec:
    """Static metadata describing an indexed conference venue."""

    key: str
    display_name: str
    year: int
    color: str
    pill_bg: str
    pill_fg: str
    description: str
    source_label: str
    source_url: str
    sort_order: int

    def to_public_dict(self) -> dict[str, Any]:
        """Serialize venue metadata for API consumers and the web frontend."""
        return {
            "key": self.key,
            "display_name": self.display_name,
            "year": self.year,
            "color": self.color,
            "pill_bg": self.pill_bg,
            "pill_fg": self.pill_fg,
            "description": self.description,
            "source_label": self.source_label,
            "source_url": self.source_url,
            "sort_order": self.sort_order,
        }


@dataclass(frozen=True, slots=True)
class PaperRecord:
    """Normalized paper metadata produced by a venue ingestion adapter."""

    id: str
    conference: str
    year: int
    title: str
    authors: str = ""
    abstract: str = ""
    summary: str = ""
    source_topic: str = ""
    url: str = ""
    openreview_url: str = ""
    keywords: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class QuestionRecord:
    """Normalized cross-paper research question record (currently NeurIPS)."""

    id: str
    question: str
    label: str = ""
    category: str = ""
    group_name: str = ""
    paper_count: int = 0
    status: str = ""
    bottom_line: str = ""
    approaches: tuple[str, ...] = ()
    answer: dict[str, Any] = field(default_factory=dict)
    paper_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ClusterRecord:
    """Unsupervised semantic micro-cluster spanning one or more conferences."""

    id: int
    label: str
    keywords: str
    category: str
    paper_count: int
    venue_counts: dict[str, int]
    convergence: float
    x: float
    y: float


@dataclass(frozen=True, slots=True)
class ClusterLink:
    """Directed edge between two micro-clusters weighted by centroid cosine similarity."""

    source_id: int
    target_id: int
    similarity: float
    rank: int


@dataclass(frozen=True, slots=True)
class PaperQuery:
    """Validated query parameters for paper search, map filtering, and CSV export."""

    q: str = ""
    conference: str = ""
    category: str = ""
    cluster_id: int | None = None
    ids: tuple[str, ...] = ()
    sort: str = "relevance"
    page: int = 1
    page_size: int = 24


@dataclass(frozen=True, slots=True)
class QuestionQuery:
    """Validated query parameters for research question search."""

    q: str = ""
    category: str = ""
    status: str = ""
    page: int = 1
    page_size: int = 20


@dataclass(frozen=True, slots=True)
class BuildReport:
    """Summary returned after building the SQLite atlas database."""

    counts: dict[str, int]
    question_count: int
    duration_seconds: float
    db_bytes: int
    updated_at: str
    layout_method: str = "hash"
    layout_model: str = "blake2b-disc"
    neighbor_count: int = 0
    cluster_count: int = 0
    cluster_link_count: int = 0

    @property
    def total_papers(self) -> int:
        return sum(self.counts.values())


@dataclass(frozen=True, slots=True)
class RefreshSnapshot:
    """Immutable view of the background refresh job state."""

    running: bool
    started_at: str | None
    finished_at: str | None
    last_error: str
    last_output: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "running": self.running,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "last_error": self.last_error,
            "last_output": self.last_output,
        }
