"""Guard geometry, cache validation and network-size improvements."""

from copy import deepcopy

from app.services.geojson import compact_geometry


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
