"""Resilient stdlib HTTP feed downloader with retry, backoff, and atomic gzip writes."""

from __future__ import annotations

import gzip
import logging
import time
import urllib.error
import urllib.request
from collections.abc import Iterable
from pathlib import Path

from conference_atlas import __version__
from conference_atlas.domain.models import FeedSpec

LOGGER = logging.getLogger(__name__)


class FeedFetchError(RuntimeError):
    """Raised when a remote source feed cannot be downloaded after retries."""


class FeedFetcher:
    """Downloads remote conference feeds and persists them as atomic .gz snapshots."""

    def __init__(
        self,
        *,
        timeout_seconds: float = 60.0,
        max_retries: int = 3,
        backoff_seconds: float = 1.5,
        compress_level: int = 6,
        user_agent: str = f"ConferenceAtlas/{__version__} (+https://github.com/zyannick/Stoa-Conference-Research-Atlas)",
    ) -> None:
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.backoff_seconds = backoff_seconds
        self.compress_level = compress_level
        self.user_agent = user_agent

    def fetch_all(self, feeds: Iterable[FeedSpec], seed_dir: Path) -> dict[str, int]:
        """Download every feed into seed_dir, returning compressed byte sizes."""
        seed_dir.mkdir(parents=True, exist_ok=True)
        sizes: dict[str, int] = {}
        for feed in feeds:
            sizes[feed.filename] = self.fetch_one(feed, seed_dir)
        return sizes

    def fetch_one(self, feed: FeedSpec, seed_dir: Path) -> int:
        """Download a single feed with retries and atomically write its .gz file."""
        payload = self._download_with_retries(feed.url)
        target = seed_dir / feed.filename
        staging = target.with_suffix(target.suffix + ".part")
        try:
            with gzip.open(staging, "wb", compresslevel=self.compress_level) as handle:
                handle.write(payload)
            staging.replace(target)
        except Exception:
            staging.unlink(missing_ok=True)
            raise
        size = target.stat().st_size
        LOGGER.info(
            "Cached %s (%d bytes raw -> %d bytes gzip)",
            feed.filename,
            len(payload),
            size,
        )
        return size

    def _download_with_retries(self, url: str) -> bytes:
        last_error: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            request = urllib.request.Request(
                url,
                headers={
                    "User-Agent": self.user_agent,
                    "Accept-Encoding": "gzip",
                },
            )
            try:
                LOGGER.info("Fetching %s (attempt %d/%d)", url, attempt, self.max_retries)
                with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                    raw: bytes = response.read()
                    if response.headers.get("Content-Encoding", "").lower() == "gzip":
                        raw = gzip.decompress(raw)
                    return raw
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_error = exc
                if attempt < self.max_retries:
                    delay = self.backoff_seconds * (2 ** (attempt - 1))
                    LOGGER.warning("Fetch failed for %s (%s); retrying in %.1fs", url, exc, delay)
                    time.sleep(delay)
        raise FeedFetchError(f"Failed to fetch {url} after {self.max_retries} attempts: {last_error}")
