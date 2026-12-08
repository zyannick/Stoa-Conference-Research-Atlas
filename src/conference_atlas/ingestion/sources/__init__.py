"""Concrete conference source adapters."""

from __future__ import annotations

from conference_atlas.ingestion.sources.cvpr import CVPRAdapter
from conference_atlas.ingestion.sources.iclr import ICLRAdapter
from conference_atlas.ingestion.sources.icml import ICMLAdapter
from conference_atlas.ingestion.sources.neurips import NeurIPSAdapter

__all__ = ["CVPRAdapter", "ICLRAdapter", "ICMLAdapter", "NeurIPSAdapter"]
