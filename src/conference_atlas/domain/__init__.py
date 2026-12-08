"""Core domain types, text normalization, and research taxonomy."""

from __future__ import annotations

from conference_atlas.domain.models import (
    BuildReport,
    ClusterLink,
    ClusterRecord,
    FeedSpec,
    PaperQuery,
    PaperRecord,
    QuestionQuery,
    QuestionRecord,
    RefreshSnapshot,
    VenueSpec,
)
from conference_atlas.domain.taxonomy import (
    CATEGORIES,
    CATEGORY_CENTERS,
    classify_paper,
    compute_map_position,
)
from conference_atlas.domain.tex import normalize_title, strip_html_tags

__all__ = [
    "CATEGORIES",
    "CATEGORY_CENTERS",
    "BuildReport",
    "ClusterLink",
    "ClusterRecord",
    "FeedSpec",
    "PaperQuery",
    "PaperRecord",
    "QuestionQuery",
    "QuestionRecord",
    "RefreshSnapshot",
    "VenueSpec",
    "classify_paper",
    "compute_map_position",
    "normalize_title",
    "strip_html_tags",
]
