"""Return usable area boundaries without changing stored Census coordinates."""
from functools import lru_cache
import json

from app.services.geojson import round_geometry
from app.services.postgis import display_tolerance


def _polygons(geometry):
    if geometry.geom_type == "Polygon":
        if not geometry.is_empty:
            yield geometry
    elif geometry.geom_type in {"MultiPolygon", "GeometryCollection"}:
        for part in geometry.geoms:
            yield from _polygons(part)


@lru_cache(maxsize=2800)
def _area(source: str, tolerance: float) -> dict:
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

    if tolerance:
        simplified = shapely.simplify(geometry, tolerance, preserve_topology=True)
        reduced = shapely.set_precision(simplified, grid_size=0.00001)
        if not reduced.is_empty:
            area = shapely.orient_polygons(reduced)
            return round_geometry(json.loads(shapely.to_geojson(area)), precision=5)
    return json.loads(shapely.to_geojson(shapely.orient_polygons(geometry)))


def map_boundary(geometry: dict, detail: str, geography_type: str | None) -> dict:
    tolerance = display_tolerance(geography_type) if detail == "display" else 0.0
    # Key on the input, so an updated polygon never reuses a stale map.
    return _area(json.dumps(geometry, separators=(",", ":")), tolerance)
