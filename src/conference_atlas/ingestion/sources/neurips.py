"""Official NeurIPS 2026 virtual conference ingestion adapter."""

from __future__ import annotations

from typing import ClassVar

from conference_atlas.config import VENUE_BY_KEY
from conference_atlas.domain.models import FeedSpec
from conference_atlas.ingestion.sources.miniconf import MiniConfAdapter


class NeurIPSAdapter(MiniConfAdapter):
    """Ingests accepted NeurIPS 2026 papers and abstracts from neurips.cc."""

    venue = VENUE_BY_KEY["NeurIPS"]
    base_url = "https://neurips.cc"
    id_prefix = "NeurIPS"
    papers_filename = "neurips-papers.json.gz"
    abstracts_filename = "neurips-abstracts.json.gz"
    track_labels_by_sourceurl: ClassVar[dict[str, str]] = {
        "https://openreview.net/group?id=NeurIPS.cc/2026/Conference": "Main Conference",
        "https://openreview.net/group?id=NeurIPS.cc/2026/Evaluations_and_Datasets_Track": "Evaluations & Datasets",
        "https://openreview.net/group?id=NeurIPS.cc/2026/Position_Paper_Track": "Position Paper",
    }
    feeds = (
        FeedSpec(
            filename="neurips-papers.json.gz",
            url="https://neurips.cc/static/virtual/data/neurips-2026-orals-posters.json",
            description="Official NeurIPS 2026 virtual conference orals and posters metadata",
        ),
        FeedSpec(
            filename="neurips-abstracts.json.gz",
            url="https://neurips.cc/static/virtual/data/neurips-2026-abstracts.json",
            description="Official NeurIPS 2026 paper abstracts keyed by virtual event ID",
        ),
    )
