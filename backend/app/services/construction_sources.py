"""Assemble tract counts without crossing observation periods or geographies."""
from __future__ import annotations

from functools import lru_cache
from typing import Any

from app.services.cmhc_allocations import INVENTORY, START_TYPES


@lru_cache(maxsize=2)
def _published(recent: bool):
    from app.services.cmhc_construction import load_legacy_starts, load_tract_construction
    return load_tract_construction() if recent else load_legacy_starts()


def set_construction_sources(values: dict[str, Any], tract: bool, geoid: str | None) -> None:
    """Never mix types with a revised, custom or allocated headline."""
    year = values["construction_year"]
    if tract and year is not None and geoid:
        key = geoid, year
        recent = year >= 2023
        if not recent:
            from app.services.cmhc_construction import same_boundary
            values["construction_boundary_match"] = same_boundary(geoid)
        row = _published(recent).get(key)
        types_match = (row is not None and values["starts_source"] == "official"
                       and values["housing_starts_total"] == row["housing_starts_total"])
        for field in START_TYPES:
            values[field] = row[field] if types_match else None
        # Older tracts without a reviewed match have no defensible December
        # observation. Mixing published counts with allocations would double count.
        for field in INVENTORY:
            values[field] = row[field] if row is not None else None

    # If an independently updated municipal field no longer reconciles,
    # suppress the whole breakdown. The release verifier also catches it.
    parts = [values[field] for field in START_TYPES]
    if None in parts or sum(parts) != values["housing_starts_total"]:
        for field in START_TYPES:
            values[field] = None
    for field in (*START_TYPES, *INVENTORY):
        values[f"{field}_source"] = "official" if values[field] is not None else None
