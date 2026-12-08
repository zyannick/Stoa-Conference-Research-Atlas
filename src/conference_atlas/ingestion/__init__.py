"""Conference ingestion pipeline, layout engines, feed fetcher, and venue registry."""

from __future__ import annotations

from conference_atlas.ingestion.base import VenueAdapter
from conference_atlas.ingestion.fetcher import FeedFetcher, FeedFetchError
from conference_atlas.ingestion.layout import (
    DEFAULT_NEURAL_MODEL,
    VALID_LAYOUTS,
    HashLayoutEngine,
    LayoutEngine,
    LayoutResult,
    MissingDependencyError,
    NeuralUmapLayoutEngine,
    TfidfUmapLayoutEngine,
    create_layout_engine,
)
from conference_atlas.ingestion.pipeline import build_database
from conference_atlas.ingestion.registry import ALL_ADAPTERS, get_adapters

__all__ = [
    "ALL_ADAPTERS",
    "DEFAULT_NEURAL_MODEL",
    "VALID_LAYOUTS",
    "FeedFetchError",
    "FeedFetcher",
    "HashLayoutEngine",
    "LayoutEngine",
    "LayoutResult",
    "MissingDependencyError",
    "NeuralUmapLayoutEngine",
    "TfidfUmapLayoutEngine",
    "VenueAdapter",
    "build_database",
    "create_layout_engine",
    "get_adapters",
]
