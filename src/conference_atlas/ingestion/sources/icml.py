"""ICML 2026 (PMLR Volume 306) ingestion adapter."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

from conference_atlas.config import VENUE_BY_KEY
from conference_atlas.domain.models import FeedSpec, PaperRecord
from conference_atlas.domain.tex import normalize_title, strip_html_tags
from conference_atlas.ingestion.base import VenueAdapter, read_gzip_text

_BIB_ENTRY_RE = re.compile(r"(?ms)^@InProceedings\{([^,]+),(.*?)(?=^@|\Z)")
_PAPER_BLOCK_RE = re.compile(r'<div class="paper">(.*?)</div>', re.S)
_TITLE_RE = re.compile(r'<p class="title">(.*?)</p>', re.S)
_AUTHORS_RE = re.compile(r'<span class="authors">(.*?)</span>', re.S)
_ABS_URL_RE = re.compile(
    r'<a href="(https://proceedings\.mlr\.press/v306/[^"]+\.html)">abs</a>'
)
_OPENREVIEW_RE = re.compile(r'<a href="(https://openreview\.net/forum\?id=[^"]+)"')


def extract_bibtex_field(entry: str, field: str) -> str:
    """Extract a balanced-brace field value from a BibTeX entry."""
    match = re.search(r"(?m)^\s*" + re.escape(field) + r"\s*=\s*\{", entry)
    if not match:
        return ""
    start = match.end()
    depth = 1
    for index in range(start, len(entry)):
        char = entry[index]
        if char == "{" and entry[index - 1] != "\\":
            depth += 1
        elif char == "}" and entry[index - 1] != "\\":
            depth -= 1
            if depth == 0:
                return entry[start:index]
    return ""


class ICMLAdapter(VenueAdapter):
    """Ingests ICML 2026 proceedings from PMLR Volume 306."""

    venue = VENUE_BY_KEY["ICML"]
    feeds = (
        FeedSpec(
            filename="icml-index.html.gz",
            url="https://proceedings.mlr.press/v306/",
            description="ICML 2026 (PMLR v306) proceedings index",
        ),
        FeedSpec(
            filename="icml-bibliography.bib.gz",
            url="https://proceedings.mlr.press/v306/assets/bib/bibliography.bib",
            description="ICML 2026 (PMLR v306) BibTeX bibliography with abstracts",
        ),
    )

    def iter_papers(self, seed_dir: Path) -> Iterator[PaperRecord]:
        index_html = read_gzip_text(seed_dir / "icml-index.html.gz")
        bibliography = read_gzip_text(seed_dir / "icml-bibliography.bib.gz")

        abstracts_by_url: dict[str, str] = {}
        for _, entry in _BIB_ENTRY_RE.findall(bibliography):
            url = extract_bibtex_field(entry, "url")
            if url:
                abstracts_by_url[url] = strip_html_tags(extract_bibtex_field(entry, "abstract"))

        for block in _PAPER_BLOCK_RE.findall(index_html):
            title_match = _TITLE_RE.search(block)
            url_match = _ABS_URL_RE.search(block)
            if not title_match or not url_match:
                continue
            author_match = _AUTHORS_RE.search(block)
            openreview_match = _OPENREVIEW_RE.search(block)
            url = url_match.group(1)
            slug = url.rsplit("/", 1)[-1].removesuffix(".html")
            yield PaperRecord(
                id=f"ICML-{slug}",
                conference=self.venue.key,
                year=self.venue.year,
                title=normalize_title(strip_html_tags(title_match.group(1))),
                authors=strip_html_tags(author_match.group(1)) if author_match else "",
                abstract=abstracts_by_url.get(url, ""),
                summary="",
                source_topic="",
                url=url,
                openreview_url=openreview_match.group(1) if openreview_match else "",
                keywords="",
                extra={},
            )
