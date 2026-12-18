from __future__ import annotations

import json
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.services.map_boundaries import matching_display

SUPPORTED_GEOGRAPHY_TYPES = {"municipality", "census_tract"}

# A repaired Census ring can also contain a collapsed, zero-area line.
_POLYGONS = "ST_CollectionExtract(g.geom, 3)"
_SIGNATURE = f"encode(sha256(ST_AsBinary(ST_Normalize({_POLYGONS}), 'NDR')), 'hex')"
_FULL = f"ST_AsGeoJSON(ST_ForcePolygonCCW({_POLYGONS}), 15)"


def supports_postgis(db: Session) -> bool:
    return db.get_bind().dialect.name == "postgresql"


def has_geom_column(db: Session) -> bool:
    if not supports_postgis(db):
        return False

    return bool(
        db.execute(
            text(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM information_schema.columns
                    WHERE table_name = 'geographies'
                      AND column_name = 'geom'
                )
                """
            )
        ).scalar()
    )


def sync_geography_geoms(db: Session) -> int:
    if not has_geom_column(db):
        return 0

    result = db.execute(
        text(
            """
            UPDATE geographies
            SET geom = ST_SetSRID(ST_MakeValid(ST_GeomFromGeoJSON(geometry::text)), 4326)
            WHERE geometry IS NOT NULL
            """
        )
    )
    return int(result.rowcount or 0)


def load_postgis_map_geometries(
    db: Session,
    *,
    year: int,
    detail: str,
    geography_type: str | None = None,
) -> dict[str, dict[str, Any]]:
    if not has_geom_column(db):
        return {}

    if geography_type is not None and geography_type not in SUPPORTED_GEOGRAPHY_TYPES:
        raise ValueError(f"Invalid geography_type: {geography_type!r}")

    if detail not in {"display", "full"}:
        raise ValueError(f"Invalid detail level: {detail!r}")

    geography_filter = "AND g.type = :geography_type" if geography_type else ""

    def fetch(expression: str):
        return db.execute(
            text(
                f"""
                SELECT g.geoid, {expression}
                FROM geographies g
                JOIN metrics m ON m.geoid = g.geoid
                WHERE m.year = :year
                  {geography_filter}
                """
            ),
            {"year": year, "geography_type": geography_type},
        )

    if detail == "display" and geography_type:
        # Compare in the database to avoid sending megabytes of coordinates
        # on every view. A null geometry must also invalidate the layer.
        display = matching_display(geography_type, dict(fetch(_SIGNATURE).all()))
        if display:
            return display

    geometries = {}
    for geoid, raw in fetch(_FULL):
        if raw is None:
            continue
        geometry = json.loads(raw)
        if geometry.get("coordinates") and geometry["type"] in {"Polygon", "MultiPolygon"}:
            geometries[geoid] = geometry
    return geometries
