"""Registry of enabled conference ingestion adapters."""

from __future__ import annotations

from collections.abc import Sequence

from conference_atlas.ingestion.base import VenueAdapter
from conference_atlas.ingestion.sources import (
    CVPRAdapter,
    ICLRAdapter,
    ICMLAdapter,
    NeurIPSAdapter,
)

ALL_ADAPTERS: tuple[VenueAdapter, ...] = (
    NeurIPSAdapter(),
    ICLRAdapter(),
    ICMLAdapter(),
    CVPRAdapter(),
)

_ADAPTER_BY_LOWER_KEY: dict[str, VenueAdapter] = {
    adapter.venue.key.lower(): adapter for adapter in ALL_ADAPTERS
}


def get_adapters(venue_keys: Sequence[str] | None = None) -> list[VenueAdapter]:
    """Return adapters for the requested venues (or all registered venues if omitted)."""
    if not venue_keys:
        return list(ALL_ADAPTERS)
    selected: list[VenueAdapter] = []
    seen: set[str] = set()
    for raw_key in venue_keys:
        normalized = raw_key.strip().lower()
        adapter = _ADAPTER_BY_LOWER_KEY.get(normalized)
        if adapter is None:
            valid = ", ".join(a.venue.key for a in ALL_ADAPTERS)
            raise ValueError(f"Unknown venue {raw_key!r}. Valid venues: {valid}")
        if adapter.venue.key not in seen:
            seen.add(adapter.venue.key)
            selected.append(adapter)
    return selected
