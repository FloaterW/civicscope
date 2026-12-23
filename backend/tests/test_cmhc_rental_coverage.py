"""Check the actual shoreline assignments, RMS gaps, direct counts and provenance."""

import csv
import json
from collections import Counter
from pathlib import Path

import pytest

from app.services.cmhc_rentals import (
    TRACT_RENTAL_PATH, load_tract_rentals, load_tract_zone_crosswalk, load_zone_rms, reconcile_zone_counts,
)
from etl import load_tracts
from etl.verify_cmhc_zones import validate_rental_files

DATA = Path(__file__).resolve().parents[1] / "app/data"
SHORELINE = {
    "5350003.00": ("Toronto", "Toronto (West)"),
    "5350200.01": ("Toronto", "Etobicoke (South)"),
    "5350210.04": ("Toronto", "Etobicoke (South)"),
    "5350476.02": ("Georgina", "Aurora, Newmkt, Whit-St."),
}


@pytest.mark.parametrize("reader", [load_tract_rentals, load_tract_zone_crosswalk, load_zone_rms])
def test_missing_or_empty_rental_files_never_fall_back_silently(tmp_path, reader):
    path = tmp_path / "missing.csv"
    with pytest.raises(FileNotFoundError):
        reader(path)
    path.write_text("", encoding="utf-8")
    with pytest.raises(ValueError):
        reader(path)


@pytest.mark.parametrize("record", [
    "5350001.00,01,South,direct", "5350002.00,01,North,direct",
    "5350002.00,02,South,direct", "5320001.00,01,South,direct",
    "bad-id,02,North,direct", "5350002.00,02,North,guess",
])
def test_conflicting_zone_keys_or_unsupported_assignments_are_rejected(tmp_path, record):
    path = tmp_path / "assignments.csv"
    path.write_text("geoid,zone_code,zone_name,match_type\n5350001.00,01,South,direct\n"
                    f"{record}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="tract assignment"):
        load_tract_zone_crosswalk(path)


@pytest.mark.parametrize("record", [
    "South,2023,1.0,1000,2", "North,2022,1.0,1000,2", "North,2023,NaN,1000,2",
    "North,2023,101,1000,2", "North,2023,0,1.5,2", "North,2023,,1000,-1",
    "North,2023,,1000,", "North,2023,2.5," + "9" * 400 + ",1",
])
def test_bad_zone_observations_are_distinct_from_suppression(tmp_path, record):
    path = tmp_path / "zones.csv"
    path.write_text("zone_name,year,vacancy_rate,average_rent_total,rental_universe\n"
                    f"South,2023,0,,2\n{record}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="zone observation"):
        load_zone_rms(path)


def test_zone_observations_cover_each_year_and_reconcile_to_stock(tmp_path):
    path = tmp_path / "zones.csv"
    path.write_text("zone_name,year,vacancy_rate,average_rent_total,rental_universe\n"
                    "South,2023,0,,2\nSouth,2024,,1175,3\nSouth,2025,,,4\n", encoding="utf-8")
    rates = load_zone_rms(path)
    assert rates["South", 2023] == {"vacancy_rate": 0.0, "average_rent_total": None, "rental_universe": 2.0}
    assignments = {"5350001.00": "South"}
    counts = {("5350001.00", year): year - 2021 for year in (2023, 2024, 2025)}
    reconcile_zone_counts(assignments, rates, counts)
    with pytest.raises(ValueError, match="do not reconcile"):
        reconcile_zone_counts(assignments, rates, {**counts, ("5350001.00", 2023): 1})
    rates.pop(("South", 2024))
    with pytest.raises(ValueError, match="Incomplete"):
        reconcile_zone_counts(assignments, rates, counts)


def test_2021_shoreline_tracts_use_an_interior_point_and_match_the_verified_zones():
    geographies = json.loads((DATA / "demo_seed.json").read_bytes())["geographies"]
    parents = {g["name"]: g for g in geographies if g["type"] == "municipality"}
    tracts = {g["geoid"]: g for g in geographies if g["type"] == "census_tract"}
    assert len(tracts) == 1338
    counts = Counter(g["county"] for g in tracts.values())
    assert counts["Toronto"] == 585
    assert counts["Georgina"] == 9
    with (DATA / "cmhc_tract_zone_crosswalk.csv").open(encoding="utf-8", newline="") as stream:
        zones = {row["geoid"]: row["zone_name"] for row in csv.DictReader(stream)}
    features = []
    for geoid, (city, zone) in SHORELINE.items():
        row = tracts[geoid]
        assert row["county"] == city and zones[geoid] == zone
        assert row["geometry_source"] == load_tracts.INTERIOR_GEOMETRY_SOURCE + load_tracts.OFFICIAL_METRICS_SUFFIX
        centroid, point = load_tracts._assignment_points(row["geometry"])
        assert not load_tracts.point_in_geometry(centroid, parents[city]["geometry"])
        assert load_tracts.point_in_geometry(point, row["geometry"])
        assert load_tracts.point_in_geometry(point, parents[city]["geometry"])
        features.append({"properties": {"CTUID": geoid}, "geometry": row["geometry"]})

    regenerated = load_tracts.build_tract_rows(list(parents.values()), features)
    assert {r["geoid"]: r["county"] for r in regenerated} == {k: v[0] for k, v in SHORELINE.items()}
    assert all(r["geometry_source"] == load_tracts.INTERIOR_GEOMETRY_SOURCE for r in regenerated)
    with pytest.raises(ValueError, match="duplicate"):
        load_tracts.build_tract_rows(list(parents.values()), [*features, features[0]])


def test_interior_point_avoids_a_hole_in_the_largest_polygon():
    polygon = [
        [[0, 0], [8, 0], [8, 8], [0, 8], [0, 0]],
        [[1, 1], [1, 7], [7, 7], [7, 1], [1, 1]],
    ]
    island = [[[9, 0], [10, 0], [10, 1], [9, 1], [9, 0]]]
    geometry = {"type": "MultiPolygon", "coordinates": [island, polygon]}
    assert not load_tracts.point_in_polygon((4, 4), polygon)
    assert load_tracts.point_in_polygon(load_tracts.representative_point(geometry), polygon)


def test_boundary_assignments_normalize_lowercase_keys_and_reject_ambiguous_parents():
    geometry = {"type": "Polygon", "coordinates": [[[0, 0], [2, 0], [2, 2], [0, 2], [0, 0]]]}
    city = {"type": "municipality", "name": "Toronto", "geoid": "3520005",
            "geometry": geometry, "metrics": [{"population": 1500}]}
    tract = {"properties": {"ctuid": "5350001.00", "ctname": "0001.00"}, "geometry": geometry}
    row, = load_tracts.build_tract_rows([city], [tract])
    assert row["name"] == "Toronto census tract 0001.00"
    assert row["geoid"] == "5350001.00"
    with pytest.raises(ValueError, match="Ambiguous parent"):
        load_tracts.build_tract_rows([city, {**city, "name": "Another city", "geoid": "3520006"}], [tract])
    with pytest.raises(ValueError, match="closed"):
        load_tracts.representative_point({"type": "Polygon", "coordinates": [geometry["coordinates"][0][:-1]]})


def test_each_annual_tract_stock_reconciles_to_the_direct_municipal_total():
    geographies = json.loads((DATA / "demo_seed.json").read_bytes())["geographies"]
    metrics = json.loads((DATA / "cmhc_seed.json").read_bytes())["metrics"]
    counts = validate_rental_files(DATA, geographies, metrics)
    assert Counter(year for _, year in counts) == {2023: 716, 2024: 722, 2025: 725}
    assert counts["5350200.01", 2025] == 1492
    assert ("5350003.00", 2025) not in counts
    assert ("5350017.01", 2023) not in counts
    assert counts["5350017.01", 2024] == 770


@pytest.mark.parametrize("bad", [
    "5350200.01,2025,1492", "5350200.01,2022,2", "5350200.01,2025,**",
    "5350200.01,2025,-1", "5350200.01,2025,", "9990000.00,2024,2",
])
def test_duplicate_or_invalid_tract_stock_stops_import(tmp_path, bad):
    path = tmp_path / "sample.csv"
    path.write_text(TRACT_RENTAL_PATH.read_text(encoding="utf-8") + bad + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="CMHC tract rental"):
        load_tract_rentals(path)


@pytest.mark.parametrize("year,count", [(2023, 716), (2024, 722), (2025, 725), (2026, 727)])
def test_selected_tract_rental_count_is_either_published_or_missing(client, year, count):
    params = {"metric": "rental_universe", "type": "census_tract", "detail": "display", "year": year}
    payload = client.get("/api/map-data", params=params).json()
    assert payload["metadata"]["data_quality"]["metric_status"] == "official"
    if year == 2026:
        with (DATA / "cmhc_rms_observations.csv").open(encoding="utf-8", newline="") as f:
            source = {(r["area"], int(r["year"])): int(r["rental_universe"])
                      for r in csv.DictReader(f) if r["level"] == "census_tract"}
    else:
        source = load_tract_rentals()
    seen = 0
    features = {row["properties"]["geoid"]: row["properties"] for row in payload["features"]}
    assert len(features) == 1338
    for geoid, feature in features.items():
        metrics = feature["cmhc_metrics"]
        expected = source.get((geoid, year))
        assert feature["value"] == metrics["rental_universe"] == expected
        assert metrics["rental_universe_source"] == ("official" if expected is not None else None)
        seen += int(expected is not None)
    assert seen == count
    compare = client.get("/api/compare", params={
        "type": "census_tract", "year": year, "ids": ",".join(SHORELINE),
    }).json()
    assert len(compare["items"]) == len(SHORELINE)
    for row in compare["items"]:
        assert row["cmhc_metrics"] == features[row["geoid"]]["cmhc_metrics"]


def test_earlier_tract_stocks_remain_labelled_and_municipal_survey_gaps_stay_empty(client):
    tract = client.get("/api/compare?type=census_tract&ids=5350200.01&year=2022").json()["items"][0]
    assert tract["cmhc_metrics"]["allocated"] is True
    assert tract["cmhc_metrics"]["rental_universe_source"] == "estimated"
    municipal = client.get("/api/compare?ids=3519049,3520005&year=2025").json()["items"]
    by_id = {row["geoid"]: row["cmhc_metrics"] for row in municipal}
    assert by_id["3519049"]["rental_universe"] is by_id["3519049"]["rental_universe_source"] is None
    assert by_id["3520005"]["rental_universe_source"] == "official"


@pytest.mark.parametrize("year,metric,direct,zone,municipal", [
    (2022, "average_rent_total", 0, 0, 1256),
    (2023, "average_rent_total", 198, 1127, 0),
    (2023, "vacancy_rate", 174, 1099, 38),
    (2024, "vacancy_rate", 163, 1138, 0),
    (2025, "average_rent_total", 187, 1138, 0),
    (2025, "vacancy_rate", 170, 1094, 0),
    (2025, "availability_rate", 0, 0, 0),
    (2026, "average_rent_total", 197, 1128, 0),
    (2026, "vacancy_rate", 164, 1161, 0),
    (2026, "average_rent_3br_plus", 79, 1150, 96),
])
def test_actual_observations_determine_the_survey_badge_and_domain(client, year, metric, direct, zone, municipal):
    response = client.get("/api/map-data", params={
        "type": "census_tract", "year": year, "metric": metric, "detail": "display",
    })
    assert response.status_code == 200
    payload = response.json()
    quality = payload["metadata"]["data_quality"]
    assert payload["metadata"]["metric_catalog"][metric]["data_quality"] == quality
    status, label = (
        ("mixed", "Tract and wider-area survey data") if direct
        else ("estimated", "CMHC municipal value (inherited)") if municipal
        else ("unavailable", "No CMHC tract values")
    )
    assert (quality["metric_status"], quality["label"]) == (status, label)
    properties = [f["properties"] for f in payload["features"]]
    values = [p["value"] for p in properties if p["value"] is not None]
    assert len(properties) == 1338
    assert len(values) == direct + zone + municipal
    assert payload["metadata"]["domain"] == {"min": min(values, default=None), "max": max(values, default=None)}
    assert all(p["value"] == p["cmhc_metrics"][metric] for p in properties)
    sources = Counter(p["cmhc_metrics"][metric + "_source"] for p in properties if p["value"] is not None)
    assert sources == Counter(official=direct, survey_zone=zone, inherited_municipality=municipal)
    for p in properties:
        row = p["cmhc_metrics"]
        assert (metric in row["rms_grades"]) == (p["value"] is not None)
        assert (metric in row["rms_cautions"]) == (row["rms_grades"].get(metric) == "D")


@pytest.mark.parametrize("level", ["census_tract", "municipality"])
def test_absent_year_has_no_official_or_estimated_counts(client, level):
    payload = client.get("/api/map-data", params={
        "type": level, "year": 2017, "metric": "rental_universe", "detail": "display",
    }).json()
    assert payload["metadata"]["data_quality"]["metric_status"] == "unavailable"
    catalog = payload["metadata"]["metric_catalog"]
    for metric in ("vacancy_rate", "average_rent_total", "rental_universe",
                   "housing_starts_total", "housing_completions", "units_under_construction"):
        assert catalog[metric]["data_quality"]["metric_status"] == "unavailable"
    assert all(row["properties"]["value"] is None for row in payload["features"])
