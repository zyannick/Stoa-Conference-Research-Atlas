"""Application configuration and canonical venue registry."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from conference_atlas.domain.models import VenueSpec

VENUES: tuple[VenueSpec, ...] = (
    VenueSpec(
        key="NeurIPS",
        display_name="NeurIPS 2026",
        year=2026,
        color="#66c2ae",
        pill_bg="#d3eee9",
        pill_fg="#2d7065",
        description="Official virtual conference abstracts, topics & tracks",
        source_label="Official NeurIPS 2026 virtual conference",
        source_url="https://neurips.cc/virtual/2026/papers.html",
        sort_order=0,
    ),
    VenueSpec(
        key="ICLR",
        display_name="ICLR 2026",
        year=2026,
        color="#aa9bff",
        pill_bg="#e7e3ff",
        pill_fg="#6557af",
        description="Official conference abstracts and topics",
        source_label="Official ICLR 2026 virtual conference",
        source_url="https://iclr.cc/virtual/2026/papers.html",
        sort_order=1,
    ),
    VenueSpec(
        key="ICML",
        display_name="ICML 2026",
        year=2026,
        color="#f4b781",
        pill_bg="#fbe8d9",
        pill_fg="#9e643a",
        description="Official PMLR proceedings and abstracts",
        source_label="PMLR Volume 306",
        source_url="https://proceedings.mlr.press/v306/",
        sort_order=2,
    ),
    VenueSpec(
        key="CVPR",
        display_name="CVPR 2026",
        year=2026,
        color="#69b7e8",
        pill_bg="#d9eefb",
        pill_fg="#255d82",
        description="Official IEEE/CVF open-access proceedings, PDFs & arXiv",
        source_label="CVF Open Access CVPR 2026",
        source_url="https://openaccess.thecvf.com/CVPR2026?day=all",
        sort_order=3,
    ),
)

VENUE_BY_KEY: dict[str, VenueSpec] = {venue.key: venue for venue in VENUES}
VENUE_KEYS: frozenset[str] = frozenset(VENUE_BY_KEY)


def default_project_root() -> Path:
    """Resolve the repository root from the installed package layout."""
    # src/conference_atlas/config.py -> parents[2] is repository root when run from checkout.
    candidate = Path(__file__).resolve().parents[2]
    if (candidate / "data" / "seed").exists() or (candidate / "pyproject.toml").exists():
        return candidate
    return Path.cwd()


@dataclass(frozen=True, slots=True)
class Settings:
    """Runtime settings for CLI, ingestion pipeline, and HTTP server."""

    db_path: Path
    seed_dir: Path
    embeddings_dir: Path
    host: str = "127.0.0.1"
    port: int = 8766
    log_level: str = "INFO"

    @classmethod
    def from_env(
        cls,
        *,
        db_path: Path | None = None,
        seed_dir: Path | None = None,
        embeddings_dir: Path | None = None,
        host: str | None = None,
        port: int | None = None,
        log_level: str | None = None,
    ) -> Settings:
        root = default_project_root()
        resolved_db = (
            db_path
            if db_path is not None
            else Path(os.environ.get("ATLAS_DB_PATH", str(root / "data" / "atlas.db")))
        )
        resolved_seed = (
            seed_dir
            if seed_dir is not None
            else Path(os.environ.get("ATLAS_SEED_DIR", str(root / "data" / "seed")))
        )
        resolved_embeddings = (
            embeddings_dir
            if embeddings_dir is not None
            else Path(
                os.environ.get("ATLAS_EMBEDDINGS_DIR", str(root / "data" / "embeddings"))
            )
        )
        resolved_host = host or os.environ.get("ATLAS_HOST", "127.0.0.1")
        resolved_port = (
            port if port is not None else int(os.environ.get("ATLAS_PORT", "8766"))
        )
        resolved_level = (log_level or os.environ.get("ATLAS_LOG_LEVEL", "INFO")).upper()
        return cls(
            db_path=resolved_db.expanduser().resolve(),
            seed_dir=resolved_seed.expanduser().resolve(),
            embeddings_dir=resolved_embeddings.expanduser().resolve(),
            host=resolved_host,
            port=resolved_port,
            log_level=resolved_level,
        )
