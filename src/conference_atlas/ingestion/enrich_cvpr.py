"""CVPR 2026 abstract enricher using arXiv batch API and CVF OpenAccess HTML pages."""

from __future__ import annotations

import concurrent.futures
import gzip
import json
import logging
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

from conference_atlas import __version__
from conference_atlas.domain.tex import strip_html_tags
from conference_atlas.ingestion.base import read_gzip_text
from conference_atlas.ingestion.sources.cvpr import (
    CVPR_ABSTRACTS_FILENAME,
    CVPRAdapter,
)

LOGGER = logging.getLogger(__name__)

_ARXIV_ID_RE = re.compile(r"arxiv\.org/(?:abs|pdf)/([0-9]{4}\.[0-9]{4,5}(?:v\d+)?)", re.I)
_CVF_ABSTRACT_RE = re.compile(r'<div\s+id="abstract"\s*>(.*?)</div>', re.S | re.I)
_ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}
_USER_AGENT = f"ConferenceAtlas/{__version__} (+https://github.com/zyannick/Stoa-Conference-Research-Atlas)"


def extract_arxiv_id(url: str) -> str:
    """Extract a canonical arXiv identifier (stripping version suffix) from an arXiv URL."""
    match = _ARXIV_ID_RE.search(url or "")
    if not match:
        return ""
    return re.sub(r"v\d+$", "", match.group(1))


def extract_cvf_abstract(page_html: str) -> str:
    """Extract plain abstract text from an IEEE/CVF OpenAccess paper HTML page."""
    match = _CVF_ABSTRACT_RE.search(page_html)
    if not match:
        return ""
    return strip_html_tags(match.group(1))


def _fetch_bytes(url: str, *, timeout: float = 25.0, retries: int = 2) -> bytes:
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data: bytes = resp.read()
                return data
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(1.0 * (attempt + 1))
    raise RuntimeError(f"Failed fetching {url}: {last_err}")


def _fetch_arxiv_batch(arxiv_ids: list[str]) -> dict[str, str]:
    """Fetch abstracts for up to 100 arXiv IDs via a single arXiv Atom API call."""
    if not arxiv_ids:
        return {}
    query = urllib.parse.urlencode({"id_list": ",".join(arxiv_ids), "max_results": len(arxiv_ids)})
    url = f"https://export.arxiv.org/api/query?{query}"
    xml_bytes = _fetch_bytes(url, timeout=45.0, retries=3)
    root = ET.fromstring(xml_bytes)
    found: dict[str, str] = {}
    for entry in root.findall("atom:entry", _ATOM_NS):
        id_el = entry.find("atom:id", _ATOM_NS)
        summary_el = entry.find("atom:summary", _ATOM_NS)
        if id_el is None or summary_el is None or not id_el.text or not summary_el.text:
            continue
        aid = extract_arxiv_id(id_el.text)
        cleaned = re.sub(r"\s+", " ", summary_el.text).strip()
        if aid and cleaned:
            found[aid] = cleaned
    return found


def _save_abstracts(path: Path, abstracts: dict[str, str]) -> None:
    staging = path.with_suffix(path.suffix + ".part")
    payload = json.dumps(abstracts, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    with gzip.open(staging, "wb", compresslevel=6) as handle:
        handle.write(payload)
    staging.replace(path)


def enrich_cvpr_abstracts(
    seed_dir: Path,
    *,
    include_cvf_html: bool = True,
    arxiv_batch_size: int = 100,
    cvf_workers: int = 16,
) -> dict[str, int]:
    """Populate data/seed/cvpr-abstracts.json.gz using arXiv batch API and CVF paper HTML pages."""
    target = seed_dir / CVPR_ABSTRACTS_FILENAME
    abstracts: dict[str, str] = {}
    if target.exists():
        abstracts = json.loads(read_gzip_text(target))
        LOGGER.info("Loaded %d existing cached CVPR abstracts", len(abstracts))

    papers = list(CVPRAdapter().iter_papers(seed_dir))
    arxiv_by_slug: dict[str, str] = {}
    url_by_slug: dict[str, str] = {}

    for paper in papers:
        slug = paper.id.removeprefix("CVPR-")
        if abstracts.get(slug):
            continue
        url_by_slug[slug] = paper.url
        arxiv_url = str(paper.extra.get("arxiv_url") or "")
        aid = extract_arxiv_id(arxiv_url)
        if aid:
            arxiv_by_slug[slug] = aid

    # Stage 1: Fast batch fetch via arXiv Atom API (100 IDs per request)
    arxiv_fetched = 0
    if arxiv_by_slug:
        slugs_by_aid: dict[str, list[str]] = {}
        for slug, aid in arxiv_by_slug.items():
            slugs_by_aid.setdefault(aid, []).append(slug)

        unique_aids = list(slugs_by_aid)
        LOGGER.info(
            "Fetching CVPR abstracts from arXiv API for %d papers (%d batches)",
            len(unique_aids),
            (len(unique_aids) + arxiv_batch_size - 1) // arxiv_batch_size,
        )
        for idx in range(0, len(unique_aids), arxiv_batch_size):
            batch = unique_aids[idx : idx + arxiv_batch_size]
            try:
                results = _fetch_arxiv_batch(batch)
                for aid, text in results.items():
                    for slug in slugs_by_aid.get(aid, ()):
                        abstracts[slug] = text
                        arxiv_fetched += 1
            except Exception as exc:
                LOGGER.warning("arXiv batch %d failed: %s", idx // arxiv_batch_size, exc)
            if idx + arxiv_batch_size < len(unique_aids):
                time.sleep(0.5)
        _save_abstracts(target, abstracts)
        LOGGER.info("arXiv enrichment complete: +%d abstracts", arxiv_fetched)

    # Stage 2: Fetch remaining non-arXiv papers directly from CVF OpenAccess paper HTML pages
    cvf_fetched = 0
    if include_cvf_html:
        remaining = [
            (slug, url)
            for slug, url in url_by_slug.items()
            if not abstracts.get(slug) and url
        ]
        if remaining:
            LOGGER.info(
                "Fetching remaining %d CVPR abstracts from CVF OpenAccess HTML (%d workers)",
                len(remaining),
                cvf_workers,
            )

            def _fetch_one(pair: tuple[str, str]) -> tuple[str, str]:
                slug, url = pair
                try:
                    page_html = _fetch_bytes(url, timeout=20.0, retries=2).decode(
                        "utf-8", errors="replace"
                    )
                    return slug, extract_cvf_abstract(page_html)
                except Exception:
                    return slug, ""

            with concurrent.futures.ThreadPoolExecutor(max_workers=cvf_workers) as pool:
                for completed, (slug, text) in enumerate(pool.map(_fetch_one, remaining), start=1):
                    if text:
                        abstracts[slug] = text
                        cvf_fetched += 1
                    if completed % 250 == 0:
                        LOGGER.info(
                            "CVF HTML progress: %d/%d checked (+%d abstracts)",
                            completed,
                            len(remaining),
                            cvf_fetched,
                        )
            _save_abstracts(target, abstracts)
            LOGGER.info("CVF HTML enrichment complete: +%d abstracts", cvf_fetched)

    return {
        "total_papers": len(papers),
        "total_abstracts": len(abstracts),
        "arxiv_fetched": arxiv_fetched,
        "cvf_fetched": cvf_fetched,
    }
