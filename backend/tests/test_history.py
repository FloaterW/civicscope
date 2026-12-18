"""Regression tests for the batched CMHC history used by the dashboard."""

import pytest
from sqlalchemy import event

from app.models import CmhcMetric

YEARS = list(range(2018, 2026))
SOURCES = {
    "housing_starts_total": "starts_source",
    "housing_completions": "completions_source",
    "average_rent_total": "average_rent_total_source",
    "vacancy_rate": "vacancy_rate_source",
}


@pytest.mark.parametrize("level,ids,query_limit", [
    ("municipality", "3524001,3520005,3519038,3518005,3524015,3518013", 3),
    ("census_tract", "5350400.16,5320001.00,5370201.00,5350017.01,5350403.16,5350403.05", 6),
])
def test_history_matches_compare_and_bounds_database_work(client, db_session, level, ids, query_limit):
    queries = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        queries.append(statement.lower())

    engine = db_session.get_bind()
    params = {"type": level, "ids": ids}
    event.listen(engine, "before_cursor_execute", capture)
    try:
        response = client.get("/api/history", params=params)
    finally:
        event.remove(engine, "before_cursor_execute", capture)

    assert response.status_code == 200, response.text
    assert "public" in response.headers["Cache-Control"]
    assert 0 < len(queries) <= query_limit
    assert not any("geographies.geom" in query or "geographies.bbox" in query for query in queries)
    payload = response.json()
    assert payload["years"] == YEARS
    assert [area["geoid"] for area in payload["items"]] == ids.split(",")
    for area in payload["items"]:
        assert [row["year"] for row in area["observations"]] == YEARS
        assert set(area) == {"name", "geoid", "type", "county", "observations"}
    for index, year in enumerate(YEARS):
        compare = client.get("/api/compare", params={**params, "year": year})
        assert compare.status_code == 200
        for area, expected in zip(payload["items"], compare.json()["items"], strict=True):
            for key in ("name", "geoid", "type", "county"):
                assert area[key] == expected[key]
            cmhc = expected["cmhc_metrics"]
            point = area["observations"][index]
            assert set(point) == {"year", "survey_zone", "rms_cautions", *SOURCES, *SOURCES.values()}
            assert point["rms_cautions"] == [f for f in cmhc["rms_cautions"] if f in SOURCES]
            assert point["survey_zone"] == cmhc["survey_zone"]
            for field, source in SOURCES.items():
                assert point[field] == cmhc[field]
                assert point[source] == (cmhc[source] if cmhc[field] is not None else None)


def test_default_tract_comparison_supplies_history_ids_without_a_map_selection(client):
    comparison = client.get("/api/compare?type=census_tract")
    assert comparison.status_code == 200
    areas = comparison.json()["items"]
    ids = [area["geoid"] for area in areas]
    assert len(ids) == 6
    result = client.get("/api/history", params={"type": "census_tract", "ids": ",".join(ids)})
    assert result.status_code == 200
    assert [item["geoid"] for item in result.json()["items"]] == ids
    for area, item in zip(areas, result.json()["items"], strict=True):
        for field in SOURCES:
            assert item["observations"][-1][field] == area["cmhc_metrics"][field]


def test_tract_source_changes_missing_rental_data_and_measured_zero(client):
    response = client.get("/api/history?type=census_tract&ids=5350017.01,5350400.16")
    assert response.status_code == 200
    toronto, markham = (area["observations"] for area in response.json()["items"])
    assert (toronto[4]["housing_starts_total"], toronto[4]["starts_source"]) == (179, "estimated_parent")
    assert (toronto[5]["housing_starts_total"], toronto[5]["starts_source"]) == (2304, "official")
    assert (toronto[-1]["housing_starts_total"], toronto[-1]["starts_source"]) == (0, "official")
    assert (toronto[-1]["housing_completions"], toronto[-1]["completions_source"]) == (206, "official")
    assert toronto[0]["average_rent_total_source"] == "inherited_municipality"
    assert markham[-1]["survey_zone"] == "Markham"
    assert markham[-1]["average_rent_total_source"] == "survey_zone"
    assert markham[-1]["vacancy_rate"] is markham[-1]["vacancy_rate_source"] is None


def test_missing_year_or_metric_is_a_gap_without_source(client, db_session):
    db_session.query(CmhcMetric).filter_by(year=2020).delete()
    db_session.query(CmhcMetric).filter_by(geoid="3520005", year=2022).update({
        "housing_completions": None, "vacancy_rate": 0,
    })
    db_session.commit()
    for level, geoid in (("municipality", "3520005"), ("census_tract", "5350017.01")):
        response = client.get("/api/history", params={"ids": geoid, "type": level})
        assert response.status_code == 200
        rows = response.json()["items"][0]["observations"]
        assert [row["year"] for row in rows] == YEARS
        assert rows[2]["rms_cautions"] == []
        assert all(value is None for key, value in rows[2].items() if key not in {"year", "rms_cautions"})
        assert rows[4]["vacancy_rate"] == 0
        assert rows[4]["vacancy_rate_source"] == (
            "municipality" if level == "municipality" else "inherited_municipality"
        )
        if level == "municipality":
            assert rows[4]["housing_completions"] is rows[4]["completions_source"] is None
        else:
            assert rows[4]["housing_completions"] == 133
            assert rows[4]["completions_source"] == "estimated_parent"


def test_history_requires_one_level_and_one_to_six_unique_known_ids(client):
    for query in (
        "", "type=municipality", "ids=3520005", "type=county&ids=3520005",
        "type=municipality&ids=", "type=municipality&ids=3520005,",
        "type=municipality&ids=3520005,3520005",
        "type=municipality&ids=3520005&ids=3524001",
        "type=census_tract&type=municipality&ids=3520005",
        "type=census_tract&ids=5350017x01",
        "type=municipality&ids=3524001,3520005,3519038,3518005,3524015,3518013,3518001",
    ):
        assert client.get(f"/api/history?{query}").status_code == 422, query

    for query in ("type=municipality&ids=3520005,9999999", "type=census_tract&ids=5350017.01,3520005"):
        response = client.get(f"/api/history?{query}")
        assert response.status_code == 404
        assert "public" not in response.headers.get("Cache-Control", "")
