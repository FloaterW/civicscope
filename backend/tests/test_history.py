"""Regression tests for the batched CMHC history used by the dashboard."""

import pytest
from sqlalchemy import event

from app.models import CmhcMetric

YEARS = list(range(2018, 2027))
CONSTRUCTION_YEARS = YEARS[:-1]
RENTAL_FIELDS = {"average_rent_total", "vacancy_rate", "same_sample_rent_change_pct"}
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
    assert payload["construction_years"] == CONSTRUCTION_YEARS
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
            assert set(point) == {
                "year", "survey_zone", "rms_cautions", "rms_suppressed", "rms_grades",
                "same_sample_rent_change_pct", "same_sample_rent_change_status",
                "construction_boundary_match", *SOURCES, *SOURCES.values(),
            }
            for key in ("rms_cautions", "rms_suppressed"):
                assert point[key] == [f for f in cmhc[key] if f in RENTAL_FIELDS]
            assert point["rms_grades"] == {
                f: grade for f, grade in cmhc["rms_grades"].items() if f in RENTAL_FIELDS
            }
            for key in ("survey_zone", "same_sample_rent_change_status", "same_sample_rent_change_pct"):
                assert point[key] == cmhc[key]
            assert point["construction_boundary_match"] == cmhc.get("construction_boundary_match")
            if year == 2026:
                assert point["housing_starts_total"] is point["housing_completions"] is None
                assert point["starts_source"] is point["completions_source"] is None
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
        metrics = area["cmhc_metrics"]
        by_year = {r["year"]: r for r in item["observations"]}
        assert metrics["construction_year"] == 2025
        for field in SOURCES:
            period = metrics["rental_year" if field in RENTAL_FIELDS else "construction_year"]
            assert by_year[period][field] == metrics[field]


def test_tract_source_changes_missing_rental_data_and_measured_zero(client):
    response = client.get("/api/history?type=census_tract&ids=5350017.01,5350400.16")
    assert response.status_code == 200
    toronto, markham = (area["observations"] for area in response.json()["items"])
    assert (toronto[4]["housing_starts_total"], toronto[4]["starts_source"]) == (179, "estimated_parent")
    assert (toronto[5]["housing_starts_total"], toronto[5]["starts_source"]) == (2304, "official")
    assert (toronto[-2]["housing_starts_total"], toronto[-2]["starts_source"]) == (0, "official")
    assert (toronto[-2]["housing_completions"], toronto[-2]["completions_source"]) == (206, "official")
    assert toronto[0]["average_rent_total_source"] == "inherited_municipality"
    assert markham[-1]["survey_zone"] == "Markham"
    assert markham[-1]["average_rent_total_source"] == "survey_zone"
    assert markham[-2]["vacancy_rate"] is markham[-2]["vacancy_rate_source"] is None
    assert markham[-1]["vacancy_rate"] == 3.2
    assert markham[-1]["rms_grades"]["vacancy_rate"] == "D"
    assert markham[-1]["rms_cautions"] == ["vacancy_rate"]
    assert toronto[-1]["average_rent_total"] == 2138
    assert toronto[-1]["rms_suppressed"] == ["average_rent_total", "vacancy_rate"]
    assert toronto[-1]["housing_starts_total"] is toronto[-1]["starts_source"] is None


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
        assert rows[2]["rms_cautions"] == rows[2]["rms_suppressed"] == []
        assert rows[2]["rms_grades"] == {}
        metadata = {"year", "rms_cautions", "rms_suppressed", "rms_grades"}
        assert all(value is None for key, value in rows[2].items() if key not in metadata)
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


def test_same_sample_series_uses_cmhc_publication_status_and_separate_survey_year(client):
    ids = "3520005,3519036,3518013,3519049,3519038"
    response = client.get(f"/api/history?type=municipality&ids={ids}")
    assert response.status_code == 200
    cities = [item["observations"] for item in response.json()["items"]]
    toronto, markham, oshawa, king, richmond_hill = (rows[-1] for rows in cities)
    change = "same_sample_rent_change_pct"
    status = "same_sample_rent_change_status"
    assert all(rows[-1]["year"] == 2026 and rows[-1]["starts_source"] is None for rows in cities)
    assert (cities[0][-2]["average_rent_total"], toronto["average_rent_total"]) == (1916, 1906)
    assert toronto[change] == 1.0 and toronto[status] == "published"
    assert toronto["rms_grades"][change] == "A"
    assert markham[status] == "not_significant" and markham[change] is None
    assert oshawa[status] == "suppressed" and oshawa[change] is None
    assert king[status] is king[change] is None
    assert richmond_hill[change] == 3.1 and richmond_hill["rms_grades"][change] == "D"
    assert richmond_hill["rms_cautions"] == [change]


@pytest.mark.parametrize("revision", ["shared-boundaries-20261218", "cmhc-transit-20261213"])
def test_previous_dashboard_still_receives_its_exact_cmhc_years(client, revision):
    response = client.get("/api/history", params={
        "type": "municipality", "ids": "3520005", "data_revision": revision,
    })
    assert response.status_code == 200
    assert response.json()["years"] == CONSTRUCTION_YEARS
    rows = response.json()["items"][0]["observations"]
    assert [row["year"] for row in rows] == CONSTRUCTION_YEARS
    assert rows[-1]["average_rent_total"] == 1916
