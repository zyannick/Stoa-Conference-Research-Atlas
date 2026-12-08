"""Shared adapter for official MiniConf virtual conference JSON feeds (NeurIPS, ICLR)."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any, ClassVar

from conference_atlas.domain.models import PaperRecord
from conference_atlas.domain.tex import normalize_title
from conference_atlas.ingestion.base import VenueAdapter, read_gzip_text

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


class MiniConfAdapter(VenueAdapter):
    """Base adapter for virtual conferences hosted on the MiniConf platform."""

    base_url: ClassVar[str]
    id_prefix: ClassVar[str]
    papers_filename: ClassVar[str]
    abstracts_filename: ClassVar[str]
    track_labels_by_sourceurl: ClassVar[dict[str, str]]

    def iter_papers(self, seed_dir: Path) -> Iterator[PaperRecord]:
        events = json.loads(read_gzip_text(seed_dir / self.papers_filename)).get("results", [])
        abstracts: dict[str, str] = json.loads(read_gzip_text(seed_dir / self.abstracts_filename))

        # MiniConf virtual feeds emit two events for Oral papers (one Oral slot and one
        # Poster slot). Deduplicate by normalized title + first author, keeping the real
        # OpenReview URL, richest abstract, and merged session names.
        grouped: dict[tuple[str, str], list[tuple[dict[str, Any], str]]] = {}
        for item in events:
            source_url = str(item.get("sourceurl") or "")
            if source_url not in self.track_labels_by_sourceurl:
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
            url = (
                f"{self.base_url}{virtual_path}"
                if virtual_path.startswith("/")
                else virtual_path
            )
            raw_openreview = str(primary.get("paper_url") or "")
            openreview_url = raw_openreview if _is_real_openreview_url(raw_openreview) else ""

            raw_keywords = primary.get("keywords") or ()
            if isinstance(raw_keywords, list):
                keywords = ", ".join(str(k).strip() for k in raw_keywords if str(k).strip())
            else:
                keywords = str(raw_keywords).strip()

            extra: dict[str, Any] = {
                "decision": primary.get("decision"),
                "session": " · ".join(sessions) if sessions else None,
                "track": self.track_labels_by_sourceurl.get(str(primary.get("sourceurl") or "")),
            }
            pdf_url = str(primary.get("paper_pdf_url") or "").strip()
            if pdf_url.startswith(("http://", "https://")):
                extra["pdf_url"] = pdf_url

            yield PaperRecord(
                id=f"{self.id_prefix}-{key}",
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
                keywords=keywords,
                extra=extra,
            )
