"""CVPR 2026 (IEEE/CVF Open Access) ingestion adapter."""

from __future__ import annotations

import html
import json
import re
from collections.abc import Iterator
from pathlib import Path

from conference_atlas.config import VENUE_BY_KEY
from conference_atlas.domain.models import FeedSpec, PaperRecord
from conference_atlas.domain.tex import normalize_title, strip_html_tags
from conference_atlas.ingestion.base import VenueAdapter, read_gzip_text

_CVF_BASE_URL = "https://openaccess.thecvf.com"
CVPR_ABSTRACTS_FILENAME = "cvpr-abstracts.json.gz"

_BLOCK_SPLIT_RE = re.compile(r'(?=<dt class="ptitle">)')
_TITLE_LINK_RE = re.compile(
    r'<dt class="ptitle">\s*(?:<br\s*/?>\s*)?<a href="([^"]+)">(.*?)</a>\s*</dt>',
    re.S,
)
_AUTHOR_INPUT_RE = re.compile(r'name="query_author"\s+value="([^"]+)"')
_PDF_RE = re.compile(r'href="(/content/CVPR2026/papers/[^"]+\.pdf)"')
_SUPP_RE = re.compile(r'href="(/content/CVPR2026/supplemental/[^"]+)"')
_ARXIV_RE = re.compile(r'href="(https?://arxiv\.org/[^"]+)"')
_BIBREF_RE = re.compile(r'<div class="bibref[^"]*">(.*?)</div>', re.S)
_PAGES_RE = re.compile(r"pages\s*=\s*\{([^}]+)\}")


def _to_cvf_url(path_or_url: str) -> str:
    if path_or_url.startswith(("http://", "https://")):
        return path_or_url
    return f"{_CVF_BASE_URL}{path_or_url}"


def _load_optional_abstracts(seed_dir: Path) -> dict[str, str]:
    path = seed_dir / CVPR_ABSTRACTS_FILENAME
    if not path.exists():
        return {}
    raw = json.loads(read_gzip_text(path))
    return {str(k): str(v) for k, v in raw.items() if v}


class CVPRAdapter(VenueAdapter):
    """Ingests official IEEE/CVF CVPR 2026 Open Access proceedings (plus optional cached abstracts)."""

    venue = VENUE_BY_KEY["CVPR"]
    feeds = (
        FeedSpec(
            filename="cvpr-index.html.gz",
            url="https://openaccess.thecvf.com/CVPR2026?day=all",
            description="CVPR 2026 IEEE/CVF Open Access complete proceedings index",
        ),
    )

    def iter_papers(self, seed_dir: Path) -> Iterator[PaperRecord]:
        index_html = read_gzip_text(seed_dir / "cvpr-index.html.gz")
        abstracts_by_slug = _load_optional_abstracts(seed_dir)
        blocks = _BLOCK_SPLIT_RE.split(index_html)[1:]

        for block in blocks:
            title_match = _TITLE_LINK_RE.search(block)
            if not title_match:
                continue

            href = title_match.group(1).strip()
            raw_title = title_match.group(2)
            slug = href.rsplit("/", 1)[-1].removesuffix(".html")

            authors = [
                html.unescape(name).strip()
                for name in _AUTHOR_INPUT_RE.findall(block)
                if name.strip()
            ]
            pdf_match = _PDF_RE.search(block)
            supp_match = _SUPP_RE.search(block)
            arxiv_match = _ARXIV_RE.search(block)
            bib_match = _BIBREF_RE.search(block)

            bibtex = html.unescape(bib_match.group(1)).strip() if bib_match else ""
            pages_match = _PAGES_RE.search(bibtex) if bibtex else None

            extra: dict[str, object] = {}
            if pdf_match:
                extra["pdf_url"] = _to_cvf_url(pdf_match.group(1))
            if supp_match:
                extra["supp_url"] = _to_cvf_url(supp_match.group(1))
            if arxiv_match:
                extra["arxiv_url"] = arxiv_match.group(1)
            if pages_match:
                extra["pages"] = pages_match.group(1).strip()
            if bibtex:
                extra["bibtex"] = bibtex

            yield PaperRecord(
                id=f"CVPR-{slug}",
                conference=self.venue.key,
                year=self.venue.year,
                title=normalize_title(strip_html_tags(raw_title)),
                authors=", ".join(authors),
                abstract=abstracts_by_slug.get(slug, ""),
                summary="",
                source_topic="IEEE/CVF CVPR 2026 Proceedings",
                url=_to_cvf_url(href),
                openreview_url="",
                keywords="",
                extra=extra,
            )
