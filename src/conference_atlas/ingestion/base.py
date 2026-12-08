"""Base abstractions and helpers for conference venue ingestion adapters."""

from __future__ import annotations

import gzip
import json
from abc import ABC, abstractmethod
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from conference_atlas.domain.models import FeedSpec, PaperRecord, QuestionRecord, VenueSpec


def read_gzip_text(path: Path) -> str:
    """Read a UTF-8 gzipped text snapshot from disk."""
    with gzip.open(path, "rt", encoding="utf-8", errors="replace") as handle:
        return handle.read()


def iter_gzip_jsonl(path: Path) -> Iterator[dict[str, Any]]:
    """Stream JSON objects from a gzipped JSONL snapshot."""
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            stripped = line.strip()
            if stripped:
                yield json.loads(stripped)


class VenueAdapter(ABC):
    """Contract implemented by every conference data source adapter."""

    venue: VenueSpec
    feeds: tuple[FeedSpec, ...]

    @abstractmethod
    def iter_papers(self, seed_dir: Path) -> Iterator[PaperRecord]:
        """Yield normalized PaperRecord instances from cached feeds in seed_dir."""

    def iter_questions(self, seed_dir: Path) -> Iterator[QuestionRecord]:
        """Yield normalized QuestionRecord instances (optional per venue)."""
        return iter(())
