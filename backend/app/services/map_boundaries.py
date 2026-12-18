"""Serve one matched Census layer or the current full-resolution polygons."""
from functools import lru_cache
import gzip
import hashlib
import json
import logging
from pathlib import Path
import zlib

DISPLAY_DIR = Path(__file__).resolve().parents[1] / "data" / "display"


def _polygons(geometry):
    if geometry.geom_type == "Polygon":
        if not geometry.is_empty:
            yield geometry
    elif geometry.geom_type in {"MultiPolygon", "GeometryCollection"}:
        for part in geometry.geoms:
            yield from _polygons(part)


def polygonal_area(source: str):
    # PostgreSQL serves maps natively. Avoid loading the fallback geometry
    # library until a SQLite map or an individual boundary is requested.
    import shapely

    geometry = shapely.from_geojson(source)
    # Some Census rings double back over an edge. Repair may retain collapsed
    # fragments as lines alongside the actual area. Only polygons are regions.
    if not geometry.is_valid:
        geometry = shapely.make_valid(geometry)
    if geometry.geom_type not in {"Polygon", "MultiPolygon"}:
        geometry = shapely.MultiPolygon(list(_polygons(geometry)))
    if geometry.is_empty or not geometry.is_valid or geometry.area <= 0:
        raise ValueError("Census boundary has no valid polygonal area")
    return geometry


def map_boundary(geometry: dict) -> dict:
    """An individual area never has enough context to simplify a shared edge."""
    import shapely

    area = polygonal_area(json.dumps(geometry, separators=(",", ":")))
    return json.loads(shapely.to_geojson(shapely.orient_polygons(area)))


@lru_cache(maxsize=1500)
def area_signature(source: str) -> str:
    # Match ST_Normalize + little-endian 2D WKB in PostgreSQL. Cache by
    # content, not ID, so a revised boundary invalidates the whole layer.
    import shapely

    area = shapely.normalize(polygonal_area(source))
    return hashlib.sha256(shapely.to_wkb(area, byte_order=1)).hexdigest()


def layer_signature(signatures: dict[str, str]) -> str:
    return hashlib.sha256(json.dumps(signatures, sort_keys=True).encode()).hexdigest()


@lru_cache(maxsize=2)
def _read_layer(level: str) -> dict:
    if level not in {"municipality", "census_tract"}:
        return {}
    try:
        with gzip.open(DISPLAY_DIR / f"{level}.json.gz", "rt", encoding="utf-8") as source:
            layer = json.load(source)
        if isinstance(layer, dict) and isinstance(layer.get("areas"), dict):
            return layer
    except (OSError, EOFError, ValueError, zlib.error):
        pass
    logging.getLogger(__name__).warning("Cannot read %s display layer. Using full boundaries.", level)
    return {}


def matching_display(level: str | None, signatures: dict[str, str]) -> dict[str, dict]:
    """Never mix an old simplified edge with a new full-resolution neighbour."""
    if not level or not signatures:
        return {}
    layer = _read_layer(level)
    areas = layer.get("areas", {})
    if areas.keys() == signatures.keys() and layer.get("source") == layer_signature(signatures):
        return areas
    return {}
