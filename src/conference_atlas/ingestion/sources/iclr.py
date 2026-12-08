"""Official ICLR 2026 virtual conference ingestion adapter."""

from __future__ import annotations

from typing import ClassVar

from conference_atlas.config import VENUE_BY_KEY
from conference_atlas.domain.models import FeedSpec
from conference_atlas.ingestion.sources.miniconf import MiniConfAdapter


class ICLRAdapter(MiniConfAdapter):
    """Ingests accepted ICLR 2026 conference papers and abstracts from iclr.cc."""

    venue = VENUE_BY_KEY["ICLR"]
    base_url = "https://iclr.cc"
    id_prefix = "ICLR"
    papers_filename = "iclr-papers.json.gz"
    abstracts_filename = "iclr-abstracts.json.gz"
    track_labels_by_sourceurl: ClassVar[dict[str, str]] = {
        "https://openreview.net/group?id=ICLR.cc/2026/Conference": "Main Conference",
    }
    feeds = (
        FeedSpec(
            filename="iclr-papers.json.gz",
            url="https://iclr.cc/static/virtual/data/iclr-2026-orals-posters.json",
            description="Official ICLR 2026 virtual conference orals and posters metadata",
        ),
        FeedSpec(
            filename="iclr-abstracts.json.gz",
            url="https://iclr.cc/static/virtual/data/iclr-2026-abstracts.json",
            description="Official ICLR 2026 paper abstracts keyed by virtual event ID",
        ),
    )
