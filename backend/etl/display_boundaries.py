"""Build the two public map layers together with the dated dashboard copy."""
from __future__ import annotations

import gzip
import json
from pathlib import Path

import shapely

from app.services.map_boundaries import (
    DISPLAY_DIR, area_signature, layer_signature, polygonal_area,
)


def _area_change(original, simplified):
    return shapely.area(shapely.symmetric_difference(original, simplified)) / shapely.area(original)


def _compact_interiors(originals, fine):
    # Keep the coastline and small or irregular tracts at the finer resolution.
    # A trial pass identifies edges that can be simplified further. Repeat on
    # only the eligible tracts, leaving every edge against a protected area fixed.
    trial = shapely.coverage_simplify(fine, 0.00012, simplify_boundary=False)
    eligible = (
        (_area_change(originals, trial) < 0.0035)
        & (shapely.hausdorff_distance(fine, trial) < 0.00010)
    )
    result = fine.copy()
    if eligible.any():
        result[eligible] = shapely.coverage_simplify(fine[eligible], 0.00012, simplify_boundary=False)
    return result


def build_layer(rows: list[dict], level: str) -> dict:
    sources = {
        row["geoid"]: json.dumps(row["geometry"], separators=(",", ":"))
        for row in rows if row["type"] == level
    }
    ids = sorted(sources)
    if not ids or len(ids) != sum(row["type"] == level for row in rows):
        raise ValueError(f"Missing or duplicate areas in {level}")
    originals = [polygonal_area(sources[geoid]) for geoid in ids]
    # The official tract file has a three-way junction with unmatched nodes.
    # Match shared vertices without filling intentional gaps (e.g. water).
    coverage = shapely.set_precision(originals, 0.000001)
    if not shapely.coverage_is_valid(coverage):
        coverage = shapely.coverage_clean(coverage, gap_width=0, snapping_distance=0)
    if not shapely.coverage_is_valid(coverage):
        raise ValueError(f"Cannot match shared edges for {level}")

    # Simplify a shared edge once for both neighbours. A stable ring order
    # also keeps the packaged GeoJSON reproducible between builds.
    simple = shapely.coverage_simplify(coverage, 0.00004)
    if level == "census_tract":
        simple = _compact_interiors(originals, simple)
    shapes = shapely.orient_polygons(shapely.normalize(simple))
    encoded = shapely.to_geojson(shapes)
    exported = shapely.from_geojson(encoded)
    if (not shapely.is_valid(exported).all() or shapely.is_empty(exported).any()
            or not shapely.coverage_is_valid(exported)):
        raise ValueError(f"Invalid shared boundaries in {level}")
    change = _area_change(originals, exported)
    if level == "census_tract" and max(shapely.hausdorff_distance(originals, exported)) > 0.00015:
        raise ValueError("Review the tract map before publishing a boundary shift over 0.00015 degrees")
    limit = 0.0001 if level == "municipality" else 0.005
    if max(change) > limit:
        raise ValueError(f"Review {ids[change.argmax()]} before publishing a change over {limit:.2%}")
    signatures = {geoid: area_signature(sources[geoid]) for geoid in ids}
    print(f"{level}: {len(ids)} matched boundaries, largest area difference {max(change):.4%}")
    return {
        "source": layer_signature(signatures),
        "areas": {geoid: json.loads(shape) for geoid, shape in zip(ids, encoded, strict=True)},
    }


def check_display_boundaries(*, write: bool) -> None:
    seed = Path(__file__).resolve().parents[1] / "app" / "data" / "demo_seed.json"
    rows = json.loads(seed.read_text(encoding="utf-8"))["geographies"]
    for level in ("municipality", "census_tract"):
        layer = build_layer(rows, level)
        path = DISPLAY_DIR / f"{level}.json.gz"
        if write:
            path.parent.mkdir(exist_ok=True)
            raw = json.dumps(layer, sort_keys=True, separators=(",", ":"), allow_nan=False)
            path.write_bytes(gzip.compress(raw.encode(), compresslevel=9, mtime=0))
        with gzip.open(path, "rt", encoding="utf-8") as source:
            if json.load(source) != layer:
                raise ValueError(f"Stale {path.name}. Review and rebuild the dashboard copy.")
