"""Contract, provenance and performance checks for opt-in CMHC history."""

import math

import pytest
from pydantic import ValidationError
from sqlalchemy import event

from app.api.history import ExtendedHistoryObservation
from app.models import CmhcMetric, CmhcTractMetric

YEARS = list(range(2018, 2027))
BEDROOMS = ("average_rent_bachelor", "average_rent_1br", "average_rent_2br", "average_rent_3br_plus")
TYPES = ("housing_starts_single", "housing_starts_semi", "housing_starts_row", "housing_starts_apartment")
INVENTORY = ("units_under_construction", "unabsorbed_units")
EXTRA = ("rental_universe", *BEDROOMS, *TYPES, *INVENTORY)
ADDITIONS = {*EXTRA, *(f"{key}_source" for key in EXTRA), "inventory_discrepancies"}
TRACTS = "5350401.18,5350017.01,5350004.00,5350065.01,5320001.00,5370201.00"
CITIES = "3519036,3519038,3519049,3520005,3518013,3524001"


def _get(client, **params):
    response = client.get("/api/history", params={"detail": "extended", **params})
    assert response.status_code == 200, response.text[:500]
    assert "public" in response.headers["Cache-Control"]
    return response.json()


@pytest.mark.parametrize("level,ids,budget", [("municipality", CITIES, 3), ("census_tract", TRACTS, 6)])
def test_every_period_matches_compare_without_extra_queries_or_shape_changes(client, db_session, level, ids, budget):
    queries = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        queries.append(statement.lower())

    engine = db_session.get_bind()
    params = {"type": level, "ids": ids}
    event.listen(engine, "before_cursor_execute", capture)
    try:
        extended = _get(client, **params)
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert 0 < len(queries) <= budget
    assert not any("geographies.geom" in q or "geographies.bbox" in q for q in queries)
    standard = _get(client, **params, detail="standard")
    assert standard == client.get("/api/history", params=params).json()
    assert extended["years"] == standard["years"] == YEARS
    assert extended["construction_years"] == standard["construction_years"] == YEARS[:-1]
    assert [area["geoid"] for area in extended["items"]] == ids.split(",")
    for i, year in enumerate(YEARS):
        comparison = client.get("/api/compare", params={**params, "year": year})
        assert comparison.status_code == 200
        for area, compact, expected in zip(extended["items"], standard["items"],
                                           comparison.json()["items"], strict=True):
            for key in ("name", "type", "geoid", "county"):
                assert area[key] == compact[key] == expected[key]
            point = area["observations"][i]
            short = compact["observations"][i]
            assert point["year"] == short["year"] == year
            assert set(point) == set(short) | ADDITIONS
            assert set(short).isdisjoint(ADDITIONS)
            assert point == {k: expected["cmhc_metrics"][k] for k in point}
            for field in EXTRA:
                assert (point[field] is None) == (point[f"{field}_source"] is None)
            if year == 2026:
                assert not point["inventory_discrepancies"]
                assert all(point[k] is None for k in (*TYPES, *INVENTORY, "housing_starts_total",
                                                       "housing_completions", "construction_boundary_match"))


def test_tract_publications_suppression_and_different_boundaries(client):
    areas = _get(client, type="census_tract", ids=TRACTS)["items"]
    markham, toronto, revised, identical, *_ = [
        {r["year"]: r for r in item["observations"]} for item in areas
    ]
    assert markham[2022]["rental_universe"] == 170
    assert markham[2022]["rental_universe_source"] == "estimated"
    assert markham[2022]["units_under_construction"] == 0
    assert markham[2022]["units_under_construction_source"] == "official"
    assert markham[2022]["construction_boundary_match"] is False
    assert markham[2023]["units_under_construction"] == 512
    assert markham[2023]["inventory_discrepancies"] == [{
        "level": "CSD", "geoid": "3519036", "year": 2023, "month": 12,
        "metric": "units_under_construction", "tract_sum": 3481, "published_total": 3369,
        "difference": 112,
    }]
    assert not markham[2025]["inventory_discrepancies"]
    assert markham[2026]["rental_universe"] is markham[2026]["rental_universe_source"] is None
    assert markham[2026]["average_rent_1br"] == 1624
    assert markham[2026]["average_rent_1br_source"] == "survey_zone"
    assert toronto[2022]["starts_source"] == "estimated_parent"
    for field in (*TYPES, *INVENTORY):
        assert toronto[2022][field] is toronto[2022][f"{field}_source"] is None
    assert toronto[2023]["housing_starts_apartment"] == 2304
    assert toronto[2025]["units_under_construction"] == 3272
    assert toronto[2025]["unabsorbed_units"] == 17
    assert toronto[2026]["rental_universe"] == 770
    assert toronto[2026]["rental_universe_source"] == "official"
    assert set(BEDROOMS).issubset(toronto[2026]["rms_suppressed"])
    assert revised[2026]["average_rent_1br"] == 1470
    assert revised[2026]["average_rent_1br_source"] == "official"
    assert revised[2022]["construction_boundary_match"] is False
    assert identical[2022]["construction_boundary_match"] is True
    assert identical[2022]["housing_starts_apartment"] == 1261


def test_clipped_legacy_periods_and_invalid_detail_are_explicit(client):
    params = {"type": "municipality", "ids": "3519038"}
    for revision in ("shared-boundaries-20261218", "cmhc-transit-20261213"):
        result = _get(client, **params, data_revision=revision)
        assert result["years"] == YEARS[:-1]
        points = result["items"][0]["observations"]
        assert [row["year"] for row in points] == YEARS[:-1]
        assert set(points[0]).issuperset(ADDITIONS)
    current = _get(client, **params)["items"][0]["observations"][-1]
    assert current["same_sample_rent_change_pct"] == 3.1
    assert current["rms_grades"]["same_sample_rent_change_pct"] == "D"
    assert "same_sample_rent_change_pct" in current["rms_cautions"]
    for detail in ("", "full", "EXTENDED", ["standard", "extended"], ["extended", "extended"]):
        result = client.get("/api/history", params={**params, "detail": detail})
        assert result.status_code == 422
        assert "public" not in result.headers.get("Cache-Control", "")


def test_early_stock_uses_all_siblings_even_when_only_one_tract_requested(client, db_session):
    # Only the largest of Toronto's 585 sibling weights can receive the single unit.
    db_session.query(CmhcMetric).filter_by(geoid="3520005", year=2018).update({"rental_universe": 1})
    db_session.query(CmhcMetric).filter_by(geoid="3520005", year=2019).delete()
    # A stray incomplete-year database row cannot manufacture a 2026 completion.
    db_session.add(CmhcTractMetric(geoid="5350017.01", year=2026, housing_completions=42,
                                   housing_completions_source="official"))
    db_session.commit()
    gap = _get(client, type="census_tract", ids="5350017.01")["items"][0]["observations"]
    assert gap[0]["rental_universe"] == 0
    assert gap[0]["rental_universe_source"] == "estimated"
    assert not gap[1]["inventory_discrepancies"] and not gap[1]["rms_grades"]
    assert all(gap[1][field] is gap[1][f"{field}_source"] is None for field in EXTRA)
    assert gap[-1]["housing_completions"] is gap[-1]["completions_source"] is None
    pair = _get(client, type="census_tract", ids="5350065.02,5350017.01")["items"]
    assert [item["observations"][0]["rental_universe"] for item in pair] == [1, 0]
    assert pair[1]["observations"] == gap


@pytest.mark.parametrize("change", [
    {"year": "2025"}, {"year": 2027}, {"rental_universe": -1}, {"rental_universe": True},
    {"rental_universe": 3.5}, {"rental_universe_source": "estimated_parent"},
    {"average_rent_2br": math.inf, "average_rent_2br_source": "municipality"},
    {"vacancy_rate": 101, "vacancy_rate_source": "official"},
    {"average_rent_1br": 1300, "average_rent_1br_source": "estimated"},
    {"units_under_construction": 0}, {"unabsorbed_units_source": "official"},
    {"housing_starts_single": 2, "housing_starts_single_source": "official"},
    {"year": 2026, "unabsorbed_units": 0, "unabsorbed_units_source": "official"},
    {"rms_suppressed": ["rental_universe"]}, {"rms_grades": {"unknown": "A"}},
    {"rms_grades": {"average_rent_1br": "E"}}, {"rms_cautions": ["vacancy_rate"]},
    {"rms_grades": {"vacancy_rate": "A"}}, {"same_sample_rent_change_status": "published"},
    {"inventory_discrepancies": ["wrong"]}, {"construction_boundary_match": "false"},
    {"unknown_field": 10},
])
def test_history_rejects_invalid_counts_periods_grades_and_provenance(change):
    with pytest.raises(ValidationError):
        ExtendedHistoryObservation.model_validate({"year": 2025, **change})


@pytest.mark.parametrize("change", [
    {"geoid": "535"}, {"year": 2024}, {"month": 10}, {"metric": "housing_starts_total"},
    {"tract_sum": "3481"}, {"published_total": -1}, {"difference": -112}, {"level": "city"},
])
def test_disclosure_must_be_same_period_with_signed_difference(change):
    disclosure = {
        "level": "CSD", "geoid": "3519036", "year": 2023, "month": 12,
        "metric": "units_under_construction", "tract_sum": 3481,
        "published_total": 3369, "difference": 112, **change,
    }
    with pytest.raises(ValidationError):
        ExtendedHistoryObservation(year=2023, inventory_discrepancies=[disclosure])
