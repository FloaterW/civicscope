import pytest
from sqlalchemy.exc import IntegrityError

from app.models import CmhcMetric, Geography
from app.services.seed import load_cmhc_seed, seed_cmhc_data


def test_seed_cmhc_data_reseeds_when_a_value_changed(db_session):
    # The CMHC freshness check must catch value-to-value drift, not only
    # null-to-value. Otherwise a stale Docker volume keeps superseded CMHC
    # values (e.g. an old vacancy rate) until a manual FORCE_RESEED.
    seed = load_cmhc_seed()
    target = next(m for m in seed["metrics"] if m.get("vacancy_rate") is not None)
    row = (
        db_session.query(CmhcMetric)
        .filter(CmhcMetric.geoid == target["geoid"], CmhcMetric.year == target["year"])
        .one()
    )
    official = row.vacancy_rate
    row.vacancy_rate = official + 0.1
    db_session.commit()

    reseeded = seed_cmhc_data(db_session)  # no force
    assert reseeded > 0

    restored = (
        db_session.query(CmhcMetric)
        .filter(CmhcMetric.geoid == target["geoid"], CmhcMetric.year == target["year"])
        .one()
    )
    assert restored.vacancy_rate == official


def test_seed_cmhc_data_reseeds_when_a_value_becomes_null(db_session):
    seed = load_cmhc_seed()
    target = next(m for m in seed["metrics"] if m.get("vacancy_rate") is None)
    row = (
        db_session.query(CmhcMetric)
        .filter(CmhcMetric.geoid == target["geoid"], CmhcMetric.year == target["year"])
        .one()
    )
    row.vacancy_rate = 12.3
    db_session.commit()

    reseeded = seed_cmhc_data(db_session)
    assert reseeded > 0

    restored = (
        db_session.query(CmhcMetric)
        .filter(CmhcMetric.geoid == target["geoid"], CmhcMetric.year == target["year"])
        .one()
    )
    assert restored.vacancy_rate is None


def test_seed_cmhc_data_removes_rows_no_longer_in_seed(db_session):
    geoid = load_cmhc_seed()["metrics"][0]["geoid"]
    db_session.add(CmhcMetric(geoid=geoid, year=2099, rms_surveyed=False))
    db_session.commit()

    reseeded = seed_cmhc_data(db_session)

    assert reseeded > 0
    assert (
        db_session.query(CmhcMetric)
        .filter(CmhcMetric.geoid == geoid, CmhcMetric.year == 2099)
        .one_or_none()
        is None
    )


def test_cmhc_metric_creation(db_session):
    metric = CmhcMetric(
        geoid="3520005",
        year=2010,
        vacancy_rate=2.5,
        average_rent_total=1850.0,
        average_rent_bachelor=1200.0,
        average_rent_1br=1600.0,
        average_rent_2br=1950.0,
        average_rent_3br_plus=2400.0,
        turnover_rate=15.3,
        availability_rate=3.1,
        rental_universe=45000,
        housing_starts_total=3200,
        housing_starts_single=400,
        housing_starts_semi=150,
        housing_starts_row=250,
        housing_starts_apartment=2400,
        housing_completions=2900,
        units_under_construction=8500,
        unabsorbed_units=350,
        rms_surveyed=True,
    )
    db_session.add(metric)
    db_session.flush()

    db_session.expire(metric)
    loaded = db_session.get(CmhcMetric, metric.id)

    assert loaded is not None
    assert loaded.geoid == "3520005"
    assert loaded.year == 2010
    assert loaded.vacancy_rate == pytest.approx(2.5)
    assert loaded.average_rent_total == pytest.approx(1850.0)
    assert loaded.average_rent_bachelor == pytest.approx(1200.0)
    assert loaded.average_rent_1br == pytest.approx(1600.0)
    assert loaded.average_rent_2br == pytest.approx(1950.0)
    assert loaded.average_rent_3br_plus == pytest.approx(2400.0)
    assert loaded.turnover_rate == pytest.approx(15.3)
    assert loaded.availability_rate == pytest.approx(3.1)
    assert loaded.rental_universe == 45000
    assert loaded.housing_starts_total == 3200
    assert loaded.housing_starts_single == 400
    assert loaded.housing_starts_semi == 150
    assert loaded.housing_starts_row == 250
    assert loaded.housing_starts_apartment == 2400
    assert loaded.housing_completions == 2900
    assert loaded.units_under_construction == 8500
    assert loaded.unabsorbed_units == 350
    assert loaded.rms_surveyed is True


def test_cmhc_metric_nullable_fields(db_session):
    metric = CmhcMetric(
        geoid="3520005",
        year=2011,
        vacancy_rate=1.8,
    )
    db_session.add(metric)
    db_session.flush()

    db_session.expire(metric)
    loaded = db_session.get(CmhcMetric, metric.id)

    assert loaded.vacancy_rate == pytest.approx(1.8)
    assert loaded.average_rent_total is None
    assert loaded.average_rent_bachelor is None
    assert loaded.average_rent_1br is None
    assert loaded.average_rent_2br is None
    assert loaded.average_rent_3br_plus is None
    assert loaded.turnover_rate is None
    assert loaded.availability_rate is None
    assert loaded.rental_universe is None
    assert loaded.housing_starts_total is None
    assert loaded.housing_starts_single is None
    assert loaded.housing_starts_semi is None
    assert loaded.housing_starts_row is None
    assert loaded.housing_starts_apartment is None
    assert loaded.housing_completions is None
    assert loaded.units_under_construction is None
    assert loaded.unabsorbed_units is None
    assert loaded.rms_surveyed is False


def test_cmhc_metric_unique_constraint(db_session):
    metric_a = CmhcMetric(geoid="3520005", year=2012, vacancy_rate=3.0)
    metric_b = CmhcMetric(geoid="3520005", year=2012, vacancy_rate=4.0)
    db_session.add(metric_a)
    db_session.flush()

    db_session.add(metric_b)
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_geography_cmhc_metrics_relationship(db_session):
    # Fixture seeds years 2018-2025 (8 rows); add 2 more outside that range
    metric_a = CmhcMetric(geoid="3520005", year=2013, vacancy_rate=3.0)
    metric_b = CmhcMetric(geoid="3520005", year=2014, vacancy_rate=2.8)
    db_session.add_all([metric_a, metric_b])
    db_session.flush()

    geo = db_session.query(Geography).filter(Geography.geoid == "3520005").one()
    # 2 new + 8 from seed (2018-2025) = 10 total
    assert len(geo.cmhc_metrics) == 10


from app.services.metric_calculations import (
    CMHC_METRICS, VALID_METRICS, is_cmhc_metric, metric_value, normalize_metric_name,
)
from app.services.seed import load_cmhc_seed, seed_cmhc_data


def test_cmhc_metrics_are_valid():
    for key in CMHC_METRICS:
        assert key in VALID_METRICS


def test_cmhc_aliases():
    assert normalize_metric_name("vacancy") == "vacancy_rate"
    assert normalize_metric_name("starts") == "housing_starts_total"
    assert normalize_metric_name("completions") == "housing_completions"
    assert normalize_metric_name("rent_cmhc") == "average_rent_total"
    assert normalize_metric_name("turnover") == "turnover_rate"
    assert normalize_metric_name("availability") == "availability_rate"
    assert normalize_metric_name("universe") == "rental_universe"


def test_is_cmhc_metric():
    assert is_cmhc_metric("vacancy_rate") is True
    assert is_cmhc_metric("housing_starts_total") is True
    assert is_cmhc_metric("median_income") is False


def test_metric_value_reads_cmhc_row(db_session):
    from app.models import CmhcMetric
    cmhc = CmhcMetric(geoid="3520005", year=2015, vacancy_rate=2.1, average_rent_total=1850)
    db_session.add(cmhc)
    db_session.flush()
    loaded = db_session.query(CmhcMetric).filter(CmhcMetric.geoid == "3520005", CmhcMetric.year == 2015).one()
    assert metric_value("vacancy_rate", loaded) == 2.1
    assert metric_value("average_rent_total", loaded) == 1850
    assert metric_value("housing_starts_total", loaded) is None


def test_load_cmhc_seed_returns_dict():
    seed = load_cmhc_seed()
    assert "metadata" in seed
    assert "metrics" in seed
    assert isinstance(seed["metrics"], list)


def test_seed_cmhc_data_inserts_rows(db_session):
    # Fixture already seeds CMHC data, so delete first to test insertion
    db_session.query(CmhcMetric).delete()
    db_session.flush()
    count = seed_cmhc_data(db_session)
    assert count > 0
    rows = db_session.query(CmhcMetric).all()
    assert len(rows) > 0


def test_seed_cmhc_data_skips_when_exists(db_session):
    # Fixture already seeds CMHC data, so calling again should skip
    count = seed_cmhc_data(db_session)
    assert count == 0


def test_seed_cmhc_data_force_reloads(db_session):
    # Force reload should work regardless of existing data
    count = seed_cmhc_data(db_session, force=True)
    assert count > 0


# ---------------------------------------------------------------------------
# API endpoint tests for CMHC metrics
# ---------------------------------------------------------------------------


def test_map_data_cmhc_vacancy_rate(client):
    response = client.get("/api/map-data?metric=vacancy_rate")
    assert response.status_code == 200
    payload = response.json()
    assert payload["type"] == "FeatureCollection"
    assert payload["metadata"]["metric"] == "vacancy_rate"
    assert payload["metadata"]["data_quality"]["label"] == "CMHC Rental Market Survey"
    assert payload["metadata"]["year"] == 2026
    assert payload["metadata"]["available_years"] == list(range(2018, 2026))
    assert payload["metadata"]["rental_years"] == list(range(2018, 2027))
    features_with_data = [f for f in payload["features"] if f["properties"]["value"] is not None]
    assert len(features_with_data) == 16
    assert payload["metadata"]["metric_catalog"]["housing_starts_total"]["data_quality"]["metric_status"] == "unavailable"


def test_map_data_cmhc_housing_starts(client):
    response = client.get("/api/map-data?metric=starts")
    assert response.status_code == 200
    payload = response.json()
    assert payload["metadata"]["metric"] == "housing_starts_total"
    assert payload["metadata"]["year"] == 2025


def test_map_data_cmhc_metric_with_non_census_year(client):
    """CMHC metrics should return features even for years with no census data.

    Census data only exists for 2021. The construction series covers 2018–25.
    Requesting year=2022 must still produce features (using census 2021
    geometry with CMHC 2022 values).
    """
    response = client.get("/api/map-data?metric=housing_completions&year=2022")
    assert response.status_code == 200
    payload = response.json()
    assert payload["metadata"]["metric"] == "housing_completions"
    assert payload["metadata"]["year"] == 2022
    assert len(payload["features"]) >= 1
    features_with_data = [f for f in payload["features"] if f["properties"]["value"] is not None]
    assert len(features_with_data) >= 1


def test_map_data_census_metric_unchanged(client):
    response = client.get("/api/map-data?metric=rent_burden")
    assert response.status_code == 200
    payload = response.json()
    assert payload["metadata"]["metric"] == "rent_burden_pct"
    assert payload["metadata"]["data_quality"]["metric_status"] == "official"
    assert len(payload["features"]) >= 6


def test_summary_includes_cmhc_fields(client):
    response = client.get("/api/summary")
    assert response.status_code == 200
    payload = response.json()
    assert "vacancy_rate" in payload
    assert "housing_starts_total" in payload


def test_compare_includes_cmhc_metrics(client):
    response = client.get("/api/compare?ids=3520005,3521005")
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 2
    assert "cmhc_metrics" in items[0]
    assert items[0]["cmhc_metrics"]["vacancy_rate"] is not None


def test_recent_census_tract_completions_use_published_observations(client):
    """The default year must retain zeroes and use the reviewed monthly series."""
    response = client.get("/api/map-data?metric=housing_completions&type=census_tract")
    assert response.status_code == 200
    payload = response.json()
    assert payload["metadata"]["metric"] == "housing_completions"
    assert payload["metadata"]["year"] == 2025
    assert payload["metadata"]["data_quality"]["metric_status"] == "official"
    features_with_value = [f for f in payload["features"] if f["properties"]["value"] is not None]
    assert len(features_with_value) == len(payload["features"]) == 1338
    assert any(feature["properties"]["value"] == 0 for feature in features_with_value)
    for feature in features_with_value:
        metrics = feature["properties"]["cmhc_metrics"]
        assert metrics["completions_source"] == "official"
        assert metrics["housing_completions"] == feature["properties"]["value"]
        assert metrics["starts_source"] == "official"


def test_latest_rental_map_matches_compare_and_retains_separate_construction_dates(client):
    params = {"type": "census_tract", "detail": "display", "metric": "vacancy_rate"}
    response = client.get("/api/map-data", params=params)
    assert response.status_code == 200
    payload = response.json()
    assert payload["metadata"]["year"] == 2026
    uid = "5350004.00"
    tract = next(f["properties"] for f in payload["features"] if f["properties"]["geoid"] == uid)
    assert tract["county"] == "Toronto"
    response = client.get(f"/api/compare?ids={uid}&type=census_tract&year=2026")
    assert response.status_code == 200
    current = response.json()
    assert [item["geoid"] for item in current["items"]] == [uid]
    latest = current["items"][0]["cmhc_metrics"]
    assert latest == tract["cmhc_metrics"]
    assert latest["vacancy_rate"] == tract["value"] == 3.2
    assert latest["average_rent_total"] == 1502
    assert latest["vacancy_rate_source"] == latest["average_rent_total_source"] == "official"
    assert latest["rental_year"] == 2026 and latest["construction_year"] is None
    assert latest["housing_starts_total"] is latest["units_under_construction"] is None
    assert latest["inventory_discrepancies"] == []
    assert latest["allocated"] is False

    previous = client.get(f"/api/compare?ids={uid}&type=census_tract&year=2025").json()["items"][0]["cmhc_metrics"]
    assert previous["rental_year"] == previous["construction_year"] == 2025
    assert previous["average_rent_total"] == 1460
    assert previous["vacancy_rate"] == 1.5
    assert previous["housing_starts_total"] is not None
    pinned = client.get(f"/api/compare?ids={uid}&type=census_tract&year=2025&latest_rentals=true")
    assert pinned.json()["items"][0]["cmhc_metrics"] == previous

    defaults = client.get(f"/api/compare?ids={uid}&type=census_tract&latest_rentals=true").json()
    combined = defaults["items"][0]["cmhc_metrics"]
    assert combined["rental_year"] == 2026
    assert combined["construction_year"] == 2025
    for key in ("average_rent_total", "vacancy_rate", "rental_universe", "rms_grades", "rms_suppressed"):
        assert combined[key] == latest[key]
    for key in ("housing_starts_total", "housing_completions", "units_under_construction", "unabsorbed_units"):
        assert combined[key] == previous[key]


def test_survey_only_summary_uses_published_municipality_once(client):
    city = client.get("/api/summary?type=municipality&ids=3520005&year=2026").json()
    tracts = client.get("/api/summary?type=census_tract&ids=5350004.00,5350017.01&year=2026").json()
    assert (city["region_count"], tracts["region_count"]) == (1, 2)
    for summary in (city, tracts):
        assert (summary["vacancy_rate"], summary["average_rent_total"]) == (3.5, 1906)
        assert summary["housing_starts_total"] is summary["housing_completions"] is summary["unabsorbed_units"] is None


def test_municipality_cmhc_not_allocated(client):
    """Municipality-level CMHC metrics should not have the allocated flag."""
    response = client.get("/api/compare?ids=3520005")
    assert response.status_code == 200
    items = response.json()["items"]
    cmhc = items[0]["cmhc_metrics"]
    assert cmhc["allocated"] is False
    assert cmhc["housing_starts_total"] is not None


@pytest.mark.parametrize(
    "metric_key",
    ["rental_universe", "housing_starts_single", "units_under_construction", "unabsorbed_units"],
)
def test_published_tract_totals_account_for_all_reviewed_municipal_differences(client, metric_key):
    municipal = client.get(
        f"/api/map-data?metric={metric_key}&type=municipality&year=2024"
    ).json()
    tracts = client.get(
        f"/api/map-data?metric={metric_key}&type=census_tract&year=2024"
    ).json()

    parent_totals = {
        feature["properties"]["name"]: feature["properties"]["value"]
        for feature in municipal["features"]
        if feature["properties"]["value"] is not None
    }
    tract_totals: dict[str, int] = {}
    for feature in tracts["features"]:
        county = feature["properties"]["county"]
        value = feature["properties"]["value"]
        if county in parent_totals and value is not None:
            tract_totals[county] = tract_totals.get(county, 0) + value

    assert len(tract_totals) == (22 if metric_key == "rental_universe" else 23)
    differences = {
        county: (total, parent_totals[county])
        for county, total in tract_totals.items()
        if total != parent_totals[county]
    }
    if metric_key in ("rental_universe", "housing_starts_single"):
        assert not differences
        return
    # CMHC publishes some December inventories differently in the municipal
    # and tract tables. Differences must be explicit, including their signs.
    expected = {}
    for feature in municipal["features"]:
        props = feature["properties"]
        for record in props["cmhc_metrics"]["inventory_discrepancies"]:
            if record["metric"] != metric_key:
                continue
            assert record["level"] == "CSD" and record["geoid"] == props["geoid"]
            assert (record["year"], record["month"]) == (2024, 12)
            assert record["difference"] == record["tract_sum"] - record["published_total"]
            assert props["name"] not in expected
            expected[props["name"]] = (record["tract_sum"], record["published_total"])
    assert differences == expected
    if metric_key == "units_under_construction":
        assert expected == {
            "Vaughan": (9188, 9197), "Markham": (3333, 3245),
            "Richmond Hill": (1688, 1776), "Toronto": (60476, 60467),
        }
    else:
        assert not expected


def test_municipalities_use_their_own_counts_and_keep_suppression(client):
    ids = "3519038,3519028,3519049,3518013,3518039,3518020"
    areas = client.get(f"/api/compare?ids={ids}&year=2025").json()["items"]
    results = {item["geoid"]: item["cmhc_metrics"] for item in areas}
    expected = {
        "3519038": (1726, 2.4, 1819),       # Richmond Hill
        "3519028": (None, None, 594),       # Vaughan's rates are suppressed
        "3519049": (None, None, None),      # King has no published CSD row
        "3518013": (1777, 4.0, 10312),      # Oshawa
        "3518039": (1222, 0.0, 102),        # Brock has a measured zero
        "3518020": (1436, None, 147),       # Scugog
    }
    for uid, (rent, vacancy, units) in expected.items():
        row = results[uid]
        assert row["survey_zone"] is None
        assert row["rms_surveyed"] is (uid != "3519049")
        assert (row["average_rent_total"], row["vacancy_rate"], row["rental_universe"]) == (rent, vacancy, units)
        assert row["vacancy_rate_source"] == ("municipality" if vacancy is not None else None)
        assert row["average_rent_total_source"] == ("municipality" if rent is not None else None)
        assert row["other_rms_source"] == "municipality"
    assert results["3518039"]["housing_completions"] == 216
    assert results["3518039"]["unabsorbed_units"] is results["3518020"]["unabsorbed_units"] is None
    assert results["3518020"]["housing_completions"] == 459


def test_suppression_and_published_municipal_rent_match_map_compare_and_history(client):
    ids = "3518017,3518009,3524002"
    expected = {"3518017": (1563, None), "3518009": (1641, 3.6), "3524002": (1929, 1.8)}
    areas = client.get(f"/api/compare?type=municipality&ids={ids}&year=2024").json()["items"]
    history = client.get(f"/api/history?type=municipality&ids={ids}").json()["items"]
    for index, field in enumerate(("average_rent_total", "vacancy_rate")):
        features = client.get(f"/api/map-data?metric={field}&year=2024&type=municipality").json()["features"]
        mapped = {row["properties"]["geoid"]: row["properties"] for row in features}
        for area, series in zip(areas, history, strict=True):
            uid = area["geoid"]
            assert uid == series["geoid"]
            value = expected[uid][index]
            assert mapped[uid]["value"] == area["cmhc_metrics"][field] == value
            row = next(pt for pt in series["observations"] if pt["year"] == 2024)
            assert row[field] == value
            source = f"{field}_source"
            assert row[source] == area["cmhc_metrics"][source] == mapped[uid]["cmhc_metrics"][source]
            assert row[source] == ("municipality" if value is not None else None)


def test_toronto_uses_the_direct_rent_for_each_bedroom(client):
    tor = client.get("/api/compare?ids=3520005&year=2025").json()["items"][0]["cmhc_metrics"]
    assert tor["survey_zone"] is None
    assert tor["vacancy_rate_source"] == "municipality"
    assert (tor["average_rent_1br"], tor["average_rent_total"]) == (1763, 1916)
    assert tor["rental_universe"] == 282820


def test_tract_rms_values_expose_per_field_granularity(client):
    payload = client.get(
        "/api/map-data?metric=vacancy_rate&type=census_tract&detail=display&year=2023"
    ).json()
    cmhc_rows = [
        feature["properties"].get("cmhc_metrics")
        for feature in payload["features"]
        if feature["properties"].get("cmhc_metrics")
    ]

    # In 2023 the rental and vacancy surveys have different suppression.
    # Test genuine municipal fallback separately from missing observations.
    assert len(cmhc_rows) == 1338
    assert sum(row["vacancy_rate_source"] == "inherited_municipality" for row in cmhc_rows) == 38
    assert sum(row["vacancy_rate_source"] == "official" for row in cmhc_rows) == 174
    assert any(row["vacancy_rate_source"] == "survey_zone" for row in cmhc_rows)
    assert any(row["average_rent_total_source"] == "survey_zone" and
               row["vacancy_rate_source"] == "inherited_municipality" for row in cmhc_rows)
    for key in ("average_rent_total", "vacancy_rate"):
        assert any(row[key] is None for row in cmhc_rows)
        assert all((row[key] is None) == (row[f"{key}_source"] is None) for row in cmhc_rows)


def test_summary_no_cmhc_blend_for_unresolvable_tract_parent(client, db_session):
    # If a selected tract's parent municipality cannot be resolved (null county),
    # the summary must NOT silently fall back to ALL-municipality CMHC aggregates
    # (GTA-wide data attributed to one tract). Regression for code-review #7.
    from app.models import Geography

    tract = (
        db_session.query(Geography)
        .filter(Geography.type == "census_tract", Geography.geoid == "5350001.00")
        .one()
    )
    tract.county = None
    db_session.commit()

    payload = client.get("/api/summary?type=census_tract&ids=5350001.00").json()
    assert payload["region_count"] == 1
    assert payload["vacancy_rate"] is None
    assert payload["average_rent_total"] is None


def test_metrics_endpoint_rejects_cmhc_metric(client):
    response = client.get("/api/metrics?metric=vacancy_rate")
    assert response.status_code == 400
    assert "CMHC metric" in response.json()["detail"]
