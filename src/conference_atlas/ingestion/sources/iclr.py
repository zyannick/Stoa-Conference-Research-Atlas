"""ICLR 2026 virtual conference ingestion adapter with oral/poster deduplication."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from conference_atlas.config import VENUE_BY_KEY
from conference_atlas.domain.models import FeedSpec, PaperRecord
from conference_atlas.domain.tex import normalize_title
from conference_atlas.ingestion.base import VenueAdapter, read_gzip_text

_ICLR_MAIN_SOURCE_URL = "https://openreview.net/group?id=ICLR.cc/2026/Conference"
_SYNTHETIC_ORAL_ID_RE = re.compile(r"2026-Oral--", re.I)


def _is_real_openreview_url(url: str) -> bool:
    return bool(url) and not _SYNTHETIC_ORAL_ID_RE.search(url)


def _record_priority(item: dict[str, Any], abstract: str) -> tuple[int, int, int]:
    """Rank duplicate virtual events so real OpenReview links and full abstracts win."""
    paper_url = str(item.get("paper_url") or "")
    return (
        1 if _is_real_openreview_url(paper_url) else 0,
        len(abstract),
        1 if "poster" in str(item.get("session") or "").lower() else 0,
    )


class ICLRAdapter(VenueAdapter):
    """Ingests accepted ICLR 2026 conference papers and abstracts, deduplicating oral/poster pairs."""

    venue = VENUE_BY_KEY["ICLR"]
    feeds = (
        FeedSpec(
            filename="iclr-papers.json.gz",
            url="https://iclr.cc/static/virtual/data/iclr-2026-orals-posters.json",
            description="ICLR 2026 virtual conference orals and posters metadata",
        ),
        FeedSpec(
            filename="iclr-abstracts.json.gz",
            url="https://iclr.cc/static/virtual/data/iclr-2026-abstracts.json",
            description="ICLR 2026 paper abstracts keyed by virtual event ID",
        ),
    )

    def iter_papers(self, seed_dir: Path) -> Iterator[PaperRecord]:
        events = json.loads(read_gzip_text(seed_dir / "iclr-papers.json.gz")).get("results", [])
        abstracts: dict[str, str] = json.loads(
            read_gzip_text(seed_dir / "iclr-abstracts.json.gz")
        )

        # ICLR emits two virtual events for every Oral paper (one Poster event with the real
        # OpenReview forum ID and one Oral event with a synthetic `2026-Oral--...` URL).
        # Deduplicate by normalized title + first author, keeping the real OpenReview link
        # and merging both session labels.
        grouped: dict[tuple[str, str], list[tuple[dict[str, Any], str]]] = {}
        for item in events:
            if item.get("sourceurl") != _ICLR_MAIN_SOURCE_URL:
                continue
            key = str(item["id"])
            title = normalize_title(str(item["name"]))
            authors_list = [
                str(author.get("fullname", "")).strip()
                for author in (item.get("authors") or ())
                if author.get("fullname")
            ]
            first_author = authors_list[0].lower() if authors_list else ""
            dedup_key = (title.lower(), first_author)
            grouped.setdefault(dedup_key, []).append((item, str(abstracts.get(key) or "")))

        for candidates in grouped.values():
            candidates.sort(key=lambda pair: _record_priority(pair[0], pair[1]), reverse=True)
            primary, primary_abstract = candidates[0]

            # Fall back to any non-empty abstract across merged events
            best_abstract = primary_abstract or next(
                (abs_text for _, abs_text in candidates if abs_text),
                "",
            )
            sessions: list[str] = []
            for cand, _ in candidates:
                sess = str(cand.get("session") or "").strip()
                if sess and sess not in sessions:
                    sessions.append(sess)

            key = str(primary["id"])
            virtual_path = str(primary.get("virtualsite_url") or "")
            url = f"https://iclr.cc{virtual_path}" if virtual_path.startswith("/") else virtual_path
            raw_openreview = str(primary.get("paper_url") or "")
            openreview_url = raw_openreview if _is_real_openreview_url(raw_openreview) else ""

            yield PaperRecord(
                id=f"ICLR-{key}",
                conference=self.venue.key,
                year=self.venue.year,
                title=normalize_title(str(primary["name"])),
                authors=", ".join(
                    str(author.get("fullname", "")).strip()
                    for author in (primary.get("authors") or ())
                    if author.get("fullname")
                ),
                abstract=best_abstract,
                summary="",
                source_topic=str(primary.get("topic") or ""),
                url=url,
                openreview_url=openreview_url,
                keywords="",
                extra={
                    "decision": primary.get("decision"),
                    "session": " · ".join(sessions) if sessions else None,
                },
            )
