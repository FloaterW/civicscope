"""Guard geometry, cache validation and network-size improvements."""

from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import gzip
import hashlib
import json
from threading import Barrier

import pytest
import shapely
from app.services.geojson import compact_geometry
from app.services.map_boundaries import map_boundary, matching_display


def assert_area_shapes(areas, count):
    assert len(areas) == count
    for geoid, shape in areas.items():
        assert shape["type"] in {"Polygon", "MultiPolygon"}, geoid
        region = shapely.from_geojson(json.dumps(shape))
        assert not region.is_empty and region.area > 0 and region.is_valid, geoid


def assert_shared_edges(full, display, level):
    ids = sorted(full)
    assert ids == sorted(display)
    original = shapely.from_geojson([json.dumps(full[k]) for k in ids])
    simple = shapely.from_geojson([json.dumps(display[k]) for k in ids])
    assert shapely.coverage_is_valid(simple)
    assert sum(shapely.get_num_coordinates(simple)) < sum(shapely.get_num_coordinates(original)) / 2
    error = shapely.area(shapely.symmetric_difference(original, simple)) / shapely.area(original)
    assert max(error) < (0.0001 if level == "municipality" else 0.005), ids[error.argmax()]
    # Coverage validity alone allows gaps. Check the combined footprint for
    # new seams, filled lakes or lost islands after rounding and export.
    footprint = shapely.get_parts(shapely.coverage_union_all(simple))
    assert len(footprint) == 60
    assert sum(shapely.get_num_interior_rings(footprint)) == (7 if level == "municipality" else 6)


@pytest.mark.parametrize("level,count", [("municipality", 25), ("census_tract", 1338)])
def test_all_exported_boundaries_remain_valid_after_serialization(client, level, count):
    layers = {}
    for detail in ("display", "full"):
        result = client.get(f"/api/map-data?detail={detail}&type={level}")
        assert result.status_code == 200
        shapes = {f["properties"]["geoid"]: f["geometry"] for f in result.json()["features"]}
        assert_area_shapes(shapes, count)
        layers[detail] = shapes
    assert_shared_edges(layers["full"], layers["display"], level)
    if level == "census_tract":
        # This official ring contains a collapsed return edge. The same
        # repaired area must also be available in the individual profile.
        tract = client.get("/api/geographies/5350017.01").json()["geometry"]
        assert tract == layers["full"]["5350017.01"]


def test_changed_boundary_invalidates_the_entire_layer(client, db_session):
    from app.models import Geography

    def polygons(detail):
        payload = client.get(f"/api/map-data?type=municipality&detail={detail}").json()
        return {f["properties"]["geoid"]: f["geometry"] for f in payload["features"]}

    published = polygons("display")
    row = db_session.query(Geography).filter_by(geoid="3520005").one()
    row.geometry = {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [0, 1], [0, 0]]]}
    db_session.flush()
    updated = polygons("display")
    assert updated == polygons("full")
    assert updated[row.geoid] == row.geometry
    assert updated["3524002"] != published["3524002"]
    assert matching_display("municipality", {"3520005": "partial"}) == {}


def test_sqlite_display_keeps_full_polygons_unloaded(client, db_session):
    from sqlalchemy import event, inspect
    from app.models import Geography

    loaded = []

    def remember_geography(session, instance):
        if isinstance(instance, Geography):
            loaded.append(instance)

    event.listen(db_session, "loaded_as_persistent", remember_geography)
    try:
        result = client.get("/api/map-data?type=census_tract&detail=display")
    finally:
        event.remove(db_session, "loaded_as_persistent", remember_geography)

    assert result.status_code == 200
    assert len(loaded) == 1338
    assert all("geometry" in inspect(area).unloaded for area in loaded)
    assert all(feature["geometry"]["coordinates"] for feature in result.json()["features"])


def test_display_rechecks_membership_for_the_current_metric_year(client, db_session):
    from app.models import Metric

    path = "/api/map-data?type=municipality&detail="
    published = client.get(path + "display").json()["features"]
    row = db_session.query(Metric).filter_by(geoid="3520005", year=2021).one()
    row.year = 2020
    db_session.flush()
    updated = client.get(path + "display").json()["features"]
    assert len(updated) == len(published) - 1
    assert all(feature["properties"]["geoid"] != "3520005" for feature in updated)
    assert updated == client.get(path + "full").json()["features"]


def test_signature_cache_retains_only_digests_and_evicts_the_least_recent(monkeypatch):
    from app.services import map_boundaries

    cache = OrderedDict()
    monkeypatch.setattr(map_boundaries, "_signature_cache", cache)
    monkeypatch.setattr(map_boundaries, "_SIGNATURE_CACHE_SIZE", 2)
    polygon = {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [0, 1], [0, 0]]]}
    first = json.dumps(polygon)
    polygon["coordinates"][0].reverse()
    reversed_ring = json.dumps(polygon, indent=2)
    polygon["coordinates"][0][1][1] = 2
    changed = json.dumps(polygon)

    original = map_boundaries.area_signature(first)
    assert map_boundaries.area_signature(reversed_ring) == original
    assert map_boundaries.area_signature(first) == original
    assert map_boundaries.area_signature(changed) != original
    assert list(cache) == [hashlib.sha256(text.encode()).digest() for text in (first, changed)]


def test_concurrent_signatures_share_one_cold_boundary_repair(monkeypatch):
    from app.services import map_boundaries

    monkeypatch.setattr(map_boundaries, "_signature_cache", OrderedDict())
    parse = map_boundaries.polygonal_area
    calls = []

    def counted(source):
        calls.append(source)
        return parse(source)

    monkeypatch.setattr(map_boundaries, "polygonal_area", counted)
    text = json.dumps({"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [0, 1], [0, 0]]]})
    with ThreadPoolExecutor(max_workers=4) as workers:
        results = list(workers.map(map_boundaries.area_signature, [text] * 16))
    assert len(set(results)) == 1
    assert calls == [text]


def test_concurrent_display_requests_decode_one_layer_and_validate_each_request(tmp_path, monkeypatch):
    from app.services import map_boundaries

    signatures = {"3520005": "original"}
    areas = {"3520005": {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [0, 1], [0, 0]]]}}
    layer = {"source": map_boundaries.layer_signature(signatures), "areas": areas}
    (tmp_path / "municipality.json.gz").write_bytes(gzip.compress(json.dumps(layer).encode()))
    monkeypatch.setattr(map_boundaries, "DISPLAY_DIR", tmp_path)
    start = Barrier(4)

    def read(signature):
        start.wait(timeout=5)
        return matching_display("municipality", {"3520005": signature})

    map_boundaries._read_layer.cache_clear()
    try:
        with ThreadPoolExecutor(max_workers=4) as workers:
            results = list(workers.map(read, ["original", "changed", "original", "changed"]))
        assert results == [areas, {}, areas, {}]
        assert map_boundaries._read_layer.cache_info().misses == 1
    finally:
        map_boundaries._read_layer.cache_clear()


@pytest.mark.parametrize("payload", [None, b"damaged"])
def test_missing_or_damaged_display_layer_falls_back(tmp_path, monkeypatch, payload):
    from app.services import map_boundaries

    monkeypatch.setattr(map_boundaries, "DISPLAY_DIR", tmp_path)
    if payload is not None:
        (tmp_path / "municipality.json.gz").write_bytes(payload)
    map_boundaries._read_layer.cache_clear()
    try:
        assert matching_display("municipality", {"3520005": "current"}) == {}
    finally:
        map_boundaries._read_layer.cache_clear()


def test_preserve_holes_and_very_small_regions_without_mutating_source():
    geometry = {"type": "GeometryCollection", "geometries": [
        {"type": "LineString", "coordinates": [[4, 0], [5, 0]]},
        {"type": "Polygon", "coordinates": [
            [[0, 0], [4, 0], [4, 4], [0, 4], [0, 0]],
            [[1, 1], [1, 2], [2, 2], [2, 1], [1, 1]],
        ]},
    ]}
    before = deepcopy(geometry)
    shape = map_boundary(geometry)
    assert shapely.from_geojson(json.dumps(shape)).area == 15
    assert geometry == before
    tiny = {"type": "Polygon", "coordinates": [[[0, 0], [0.000001, 0], [0, 0.000001], [0, 0]]]}
    assert_area_shapes({"test": map_boundary(tiny)}, 1)
    with pytest.raises(ValueError, match="no valid polygonal area"):
        map_boundary(geometry["geometries"][0])


@pytest.mark.parametrize("revision,unsupported", [
    ("cmhc-transit-20261213", {"oakville", "up_express", "milton", "yrt"}),
    ("shared-boundaries-20261218", {"milton", "yrt"}),
])
def test_old_dashboard_tabs_receive_only_supported_transit_categories(client, revision, unsupported):
    path = "/api/transit-routes?detail=display"
    old_path = path + "&data_revision=" + revision
    latest = client.get(path)
    legacy = client.get(old_path, headers={"If-None-Match": latest.headers["etag"]})
    assert legacy.status_code == 200
    assert legacy.headers["etag"] != latest.headers["etag"]
    assert client.get(old_path, headers={"If-None-Match": legacy.headers["etag"]}).status_code == 304

    accepted = {"ttc_subway", "ttc_other", "go_transit", "miway", "brampton", "durham_rt"}
    if revision == "shared-boundaries-20261218":
        accepted |= {"oakville", "up_express"}
    previous = legacy.json()
    current = latest.json()
    assert previous["features"] == [
        feature for feature in current["features"] if feature["properties"]["transit_category"] in accepted
    ]
    assert {f["properties"]["transit_category"] for f in previous["features"]} == accepted
    assert previous["metadata"]["coverage_status"] == "partial"
    assert previous["metadata"]["feature_count"] == len(previous["features"])
    assert {a["name"] for a in previous["metadata"]["included_agencies"]} == {
        f["properties"]["agency"] for f in previous["features"]
    }
    assert set(previous["metadata"]["excluded_agencies"]) == unsupported
    assert previous["metadata"]["service_calendar_policy"] == current["metadata"]["service_calendar_policy"]
    assert {f["properties"]["transit_category"] for f in current["features"]} == accepted | unsupported
    assert "full service snapshot" in " ".join(previous["metadata"]["notes"])
    assert "artifacts" not in previous["metadata"]
    for unknown in ("cmhc-transit-20261218", "newer", ""):
        assert client.get(path + "&data_revision=" + unknown).content == latest.content
    assert current["metadata"]["coverage_status"] == "complete"
    assert client.get("/api/transit-routes?data_revision=" + revision).json()["metadata"] == current["metadata"]
    # A legacy request must leave the current response and its validator intact.
    assert client.get(path, headers={"If-None-Match": legacy.headers["etag"]}).content == latest.content
    assert client.get(path, headers={"If-None-Match": latest.headers["etag"]}).status_code == 304


def test_display_overlay_retains_all_route_ids_properties_and_endpoints(client):
    raw = client.get("/api/transit-routes")
    compact = client.get("/api/transit-routes?detail=display")
    assert raw.status_code == compact.status_code == 200
    full, display = raw.json(), compact.json()
    assert full["metadata"] == display["metadata"]
    assert len(full["features"]) == len(display["features"]) > 0
    for a, b in zip(full["features"], display["features"], strict=True):
        assert a["properties"] == b["properties"]
        assert a["geometry"]["type"] == b["geometry"]["type"]
        points, simplified = (item["geometry"]["coordinates"] for item in (a, b))
        assert 2 <= len(simplified) <= len(points)
        for end in (0, -1):
            assert simplified[end] == [round(x, 5) for x in points[end]]
    assert len(compact.content) < len(raw.content) * 0.75
    assert client.get("/api/transit-routes?detail=other").status_code == 422


def test_display_geometry_never_changes_original():
    sample = {"type": "MultiLineString", "coordinates": [
        [[0.0, 0.0], [0.5, 0.5], [1.0, 1.0]], [[2.0, 1.0], [2.1, 2.2]],
    ]}
    original = deepcopy(sample)
    compact = compact_geometry(sample, tolerance=0.00008, precision=5)
    assert compact["coordinates"] == [[[0.0, 0.0], [1.0, 1.0]], [[2.0, 1.0], [2.1, 2.2]]]
    compact["coordinates"][0][0][0] = 9
    assert original == sample


def test_revalidate_map_and_transit_against_actual_representation(client):
    for path in ["/api/map-data?detail=display", "/api/transit-routes?detail=display"]:
        response = client.get(path)
        assert response.status_code == 200
        assert all(f["geometry"]["coordinates"] for f in response.json()["features"])
        tag = response.headers["etag"]
        assert tag.startswith('W/"')
        again = client.get(path, headers={"If-None-Match": f'"old", {tag}', "Accept-Encoding": "identity"})
        assert again.status_code == 304 and not again.content
        assert again.headers["etag"] == tag
        changed = client.get(path.replace("display", "full"), headers={"If-None-Match": tag})
        assert changed.status_code == 200 and changed.headers["etag"] != tag
