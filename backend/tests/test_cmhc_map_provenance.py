"""Construction banners must describe the selected field's served observations."""

from collections import Counter

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.session import get_db
from app.main import create_app
from app.models import CmhcMetric, CmhcTractMetric, Geography, Metric


DWELLING_TYPES = ("housing_starts_single", "housing_starts_semi", "housing_starts_row", "housing_starts_apartment")
INVENTORY = ("units_under_construction", "unabsorbed_units")
SOURCE_FIELDS = {
    "housing_starts_total": "starts_source",
    "housing_completions": "completions_source",
}


@pytest.mark.parametrize("metric,year,status", [
    ("housing_starts_total", 2022, "mixed"),
    ("housing_starts_total", 2023, "official"),
    ("housing_starts_total", 2024, "official"),
    ("housing_starts_total", 2025, "official"),
    ("housing_completions", 2022, "mixed"),
    ("housing_completions", 2023, "official"),
    ("housing_completions", 2024, "official"),
    ("housing_completions", 2025, "official"),
])
def test_packaged_construction_quality_tracks_selected_year(client, metric, year, status):
    response = client.get("/api/map-data", params={
        "metric": metric, "type": "census_tract", "detail": "display", "year": year,
    })
    assert response.status_code == 200
    payload = response.json()
    assert payload["metadata"]["year"] == year
    quality = payload["metadata"]["data_quality"]
    assert quality["metric_status"] == status
    assert payload["metadata"]["metric_catalog"][metric]["data_quality"] == quality
    sources = Counter()
    for feature in payload["features"]:
        properties = feature["properties"]
        counts = properties.get("cmhc_metrics", {})
        assert properties["value"] == counts.get(metric)
        if counts.get(metric) is not None:
            sources[counts[SOURCE_FIELDS[metric]]] += 1
    assert sum(sources.values()) == 1338
    if status == "mixed":
        assert set(sources) == {"official", "estimated", "estimated_parent"}
    else:
        assert sources == {status: 1338}
    if metric == "housing_starts_total":
        _check_breakdowns(payload, year)


def _check_breakdowns(payload, year):
    matched = exact = 0
    for feature in payload["features"]:
        row = feature["properties"]["cmhc_metrics"]
        parts = [row[field] for field in DWELLING_TYPES]
        if None in parts:
            assert year < 2023
            assert all(row[f"{field}_source"] is row[field] is None for field in (*DWELLING_TYPES, *INVENTORY))
        else:
            assert all(row[f"{field}_source"] == "official" for field in DWELLING_TYPES)
            assert row["starts_source"] == "official"
            assert all(row[field] is not None and row[f"{field}_source"] == "official" for field in INVENTORY)
            assert sum(parts) == row["housing_starts_total"]
            matched += 1
        if year < 2023:
            exact += int(row["construction_boundary_match"])
    assert matched == (1338 if year >= 2023 else 1194)
    if year < 2023:
        assert exact == 340


def test_census_map_catalog_uses_latest_construction_coverage(client):
    payload = client.get("/api/map-data", params={
        "metric": "population", "type": "census_tract", "detail": "display",
    }).json()
    assert payload["metadata"]["year"] == 2021
    assert payload["metadata"]["cmhc_year"] == 2025
    assert payload["metadata"]["data_quality"]["metric_status"] == "official"
    catalog = payload["metadata"]["metric_catalog"]
    assert catalog["housing_starts_total"]["data_quality"]["metric_status"] == "official"
    assert catalog["housing_completions"]["data_quality"]["metric_status"] == "official"


@pytest.fixture()
def construction_db():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        geometry = {"type": "Polygon", "coordinates": [[
            [-79.5, 43.6], [-79.4, 43.6], [-79.4, 43.7], [-79.5, 43.6],
        ]]}
        for geoid, kind, name, county in [
            ("3520005", "municipality", "Toronto", None),
            ("5350001.00", "census_tract", "First tract", "Toronto"),
            ("5350002.00", "census_tract", "Second tract", "Toronto"),
        ]:
            db.add(Geography(
                geoid=geoid, name=name, type=kind, county=county,
                geometry=geometry, bbox=[-79.5, 43.6, -79.4, 43.7],
            ))
            db.add(Metric(geoid=geoid, year=2021, population=1000, renter_households=100))
        db.commit()
        yield db
    engine.dispose()


def test_census_catalog_reports_unavailable_when_cmhc_is_absent(construction_db):
    app = create_app(auto_initialize=False)
    app.dependency_overrides[get_db] = lambda: construction_db
    with TestClient(app) as client:
        response = client.get("/api/map-data", params={
            "metric": "population", "type": "census_tract",
        })
    assert response.status_code == 200
    payload = response.json()
    assert payload["metadata"]["data_quality"]["metric_status"] == "official"
    assert payload["metadata"]["cmhc_year"] is None
    for metric in SOURCE_FIELDS:
        assert payload["metadata"]["metric_catalog"][metric]["data_quality"]["metric_status"] == "unavailable"
    assert all("cmhc_metrics" not in feature["properties"] for feature in payload["features"])


@pytest.mark.parametrize("metric", SOURCE_FIELDS)
def test_missing_construction_year_does_not_use_another_years_sources(construction_db, metric):
    construction_db.add(CmhcMetric(geoid="3520005", year=2025, **{metric: 20}))
    construction_db.add(CmhcTractMetric(
        geoid="5350001.00", year=2025, **{metric: 10, f"{metric}_source": "official"},
    ))
    construction_db.commit()
    app = create_app(auto_initialize=False)
    app.dependency_overrides[get_db] = lambda: construction_db
    with TestClient(app) as client:
        response = client.get("/api/map-data", params={
            "metric": metric, "type": "census_tract", "year": 2024,
        })
    assert response.status_code == 200
    payload = response.json()
    assert payload["metadata"]["year"] == 2024
    assert payload["metadata"]["available_years"] == [2025]
    assert payload["metadata"]["domain"] == {"min": None, "max": None}
    quality = payload["metadata"]["data_quality"]
    assert quality["metric_status"] == "unavailable"
    assert payload["metadata"]["metric_catalog"][metric]["data_quality"] == quality
    assert all(feature["properties"]["value"] is None for feature in payload["features"])


def test_municipal_survey_attribution_distinguishes_rental_construction_and_absorption(client):
    expected = {
        "housing_starts_total": "CMHC Starts & Completions Survey",
        "housing_starts_single": "CMHC Starts & Completions Survey",
        "housing_starts_semi": "CMHC Starts & Completions Survey",
        "housing_starts_row": "CMHC Starts & Completions Survey",
        "housing_starts_apartment": "CMHC Starts & Completions Survey",
        "housing_completions": "CMHC Starts & Completions Survey",
        "units_under_construction": "CMHC Starts & Completions Survey",
        "unabsorbed_units": "CMHC Market Absorption Survey",
        "rental_universe": "CMHC Rental Market Survey",
        "average_rent_total": "CMHC Rental Market Survey",
        "vacancy_rate": "CMHC Rental Market Survey",
    }
    response = client.get("/api/map-data", params={
        "metric": "housing_completions", "type": "municipality", "year": 2018,
    })
    assert response.status_code == 200
    payload = response.json()
    assert payload["metadata"]["year"] == 2018
    for metric, survey in expected.items():
        metadata = payload["metadata"]["metric_catalog"][metric]
        assert metadata["data_quality"]["label"] == survey
        assert metadata["data_quality"]["metric_status"] == "official"
        assert metadata["data_quality"]["description"].startswith(f"{survey} data ")
        assert metadata["source"].startswith(f"{survey} data ")
    assert payload["metadata"]["data_quality"] == payload["metadata"]["metric_catalog"]["housing_completions"]["data_quality"]
    mississauga = next(feature["properties"] for feature in payload["features"] if feature["properties"]["geoid"] == "3521005")
    assert mississauga["value"] == mississauga["cmhc_metrics"]["housing_completions"]


@pytest.mark.parametrize("metric", SOURCE_FIELDS)
@pytest.mark.parametrize("total,observations,status,expected", [
    (None, [(None, "official"), (None, "official")], "unavailable", [None, None]),
    (None, [(0, "official"), (None, "official")], "official", [0, None]),
    (0, [(None, "official"), (None, "official")], "estimated", [0, 0]),
    (8, [(0, "official"), (None, "official")], "mixed", [0, 8]),
    (6, [(4, "estimated_parent"), (2, "estimated_parent")], "estimated", [4, 2]),
    (6, [(4, "official"), (2, "estimated_parent")], "mixed", [4, 2]),
    (6, [(4, "official"), (2, "official")], "official", [4, 2]),
])
def test_quality_uses_non_null_field_provenance(
    construction_db, metric, total, observations, status, expected,
):
    other_metric = next(candidate for candidate in SOURCE_FIELDS if candidate != metric)
    construction_db.add(CmhcMetric(
        geoid="3520005", year=2025, **{metric: total, other_metric: 18},
    ))
    for geoid, (value, source) in zip(["5350001.00", "5350002.00"], observations):
        construction_db.add(CmhcTractMetric(
            geoid=geoid, year=2025, **{
                metric: value, f"{metric}_source": source,
                other_metric: 9, f"{other_metric}_source": "official",
            },
        ))
    construction_db.commit()
    app = create_app(auto_initialize=False)
    app.dependency_overrides[get_db] = lambda: construction_db
    with TestClient(app) as client:
        response = client.get("/api/map-data", params={
            "metric": metric, "type": "census_tract", "year": 2025,
        })
    assert response.status_code == 200
    payload = response.json()
    quality = payload["metadata"]["data_quality"]
    assert quality["metric_status"] == status
    assert payload["metadata"]["metric_catalog"][metric]["data_quality"] == quality
    assert payload["metadata"]["metric_catalog"][other_metric]["data_quality"]["metric_status"] == "official"
    features = sorted(payload["features"], key=lambda feature: feature["properties"]["geoid"])
    assert [feature["properties"]["value"] for feature in features] == expected
    assert [feature["properties"]["cmhc_metrics"][metric] for feature in features] == expected
    if status == "unavailable":
        assert quality["label"] == "No CMHC tract values"
        assert payload["metadata"]["domain"] == {"min": None, "max": None}


def test_year_end_inventory_and_housing_starts_are_distinct_and_keep_zeroes(client):
    ids = "5350017.01,5350400.16,5320001.00"
    response = client.get(f"/api/compare?type=census_tract&year=2025&ids={ids}")
    assert response.status_code == 200
    toronto, markham, oshawa = [item["cmhc_metrics"] for item in response.json()["items"]]
    for row, under, unsold in ((toronto, 3272, 17), (markham, 0, 0), (oshawa, 0, 0)):
        assert (row["units_under_construction"], row["unabsorbed_units"]) == (under, unsold)
        assert row["units_under_construction_source"] == row["unabsorbed_units_source"] == "official"
    assert toronto["housing_starts_total"] == markham["housing_starts_total"] == 0
    assert all(markham[field] == toronto[field] == 0 for field in DWELLING_TYPES)


def test_earlier_geography_match_is_separate_from_the_reported_identifier(client):
    ids = "5350065.01,5350004.00,5350194.01,5350017.01"
    response = client.get(f"/api/compare?type=census_tract&year=2022&ids={ids}")
    assert response.status_code == 200
    same, different, adjusted, split = [item["cmhc_metrics"] for item in response.json()["items"]]
    assert same["construction_boundary_match"] is True
    assert sum(same[f] for f in DWELLING_TYPES) == same["housing_starts_total"] == 1261
    assert (same["units_under_construction"], same["unabsorbed_units"]) == (1261, 0)
    assert different["construction_boundary_match"] is False
    assert all(different[f] == 0 for f in (*DWELLING_TYPES, *INVENTORY))
    for row in (same, different):
        assert all(row[f"{f}_source"] == "official" for f in (*DWELLING_TYPES, *INVENTORY))
    assert adjusted["housing_starts_total"] == 0
    assert split["starts_source"] == "estimated_parent"
    for row in (adjusted, split):
        assert row["construction_boundary_match"] is False
        assert all(row[f] is row[f"{f}_source"] is None for f in (*DWELLING_TYPES, *INVENTORY))


def test_edited_headline_cannot_be_paired_with_stale_published_types(client, db_session):
    uid = "5350017.01"
    db_session.query(CmhcTractMetric).filter_by(geoid=uid, year=2025).update({"housing_starts_total": 99})
    db_session.commit()
    response = client.get(f"/api/compare?type=census_tract&year=2025&ids={uid}")
    assert response.status_code == 200
    row = response.json()["items"][0]["cmhc_metrics"]
    assert row["housing_starts_total"] == 99
    assert all(row[f] is row[f"{f}_source"] is None for f in DWELLING_TYPES)
    assert row["units_under_construction"] == 3272


def test_municipal_inventory_differences_keep_both_published_values_and_year(client):
    expected = {"3519036": (3481, 3369, 112), "3519038": (2287, 2399, -112)}
    for year in (2023, 2025):
        response = client.get("/api/compare", params={
            "type": "municipality", "year": year, "ids": ",".join(expected),
        })
        assert response.status_code == 200
        items = response.json()["items"]
        assert [item["geoid"] for item in items] == list(expected)
        for item in items:
            uid = item["geoid"]
            row = item["cmhc_metrics"]
            differences = row["inventory_discrepancies"]
            if year == 2025:
                assert differences == []
                continue
            total, published, difference = expected[uid]
            assert row["units_under_construction"] == published
            assert row["units_under_construction_source"] == "official"
            assert [d for d in differences if d["metric"] == "units_under_construction"] == [{
                "level": "CSD", "geoid": uid, "year": 2023, "month": 12,
                "metric": "units_under_construction", "tract_sum": total,
                "published_total": published, "difference": difference,
            }]
