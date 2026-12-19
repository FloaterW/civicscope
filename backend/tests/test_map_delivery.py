"""Guard geometry, cache validation and network-size improvements."""

from copy import deepcopy
import json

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


def test_old_dashboard_tabs_receive_only_supported_transit_categories(client):
    path = "/api/transit-routes?detail=display"
    old_path = path + "&data_revision=cmhc-transit-20261213"
    latest = client.get(path)
    legacy = client.get(old_path, headers={"If-None-Match": latest.headers["etag"]})
    assert legacy.status_code == 200
    assert legacy.headers["etag"] != latest.headers["etag"]
    assert client.get(old_path, headers={"If-None-Match": legacy.headers["etag"]}).status_code == 304

    accepted = {"ttc_subway", "ttc_other", "go_transit", "miway", "brampton", "durham_rt"}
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
    assert {"oakville", "up_express"} <= set(previous["metadata"]["excluded_agencies"])
    assert "artifacts" not in previous["metadata"]
    for revision in ("cmhc-transit-20261218", "newer", ""):
        assert client.get(path + "&data_revision=" + revision).content == latest.content
    assert current["metadata"]["coverage_status"] == "complete"
    assert client.get("/api/transit-routes?data_revision=cmhc-transit-20261213").json()["metadata"] == current["metadata"]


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
