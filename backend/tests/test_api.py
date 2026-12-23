def test_health_endpoint(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_cors_allows_dashboard_to_observe_backoff_without_broadening_origins(client):
    from app.core.config import settings

    origin = settings.cors_origins[0]
    response = client.get("/health", headers={"Origin": origin})
    assert response.headers["access-control-allow-origin"] == origin
    assert "retry-after" in response.headers["access-control-expose-headers"].lower().split(", ")
    other = client.get("/health", headers={"Origin": "https://foreign.invalid"})
    assert "access-control-allow-origin" not in other.headers


def test_health_endpoint_returns_503_when_database_is_unavailable(
    client, db_session, monkeypatch
):
    def unavailable(_statement):
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(db_session, "execute", unavailable)
    response = client.get("/health")

    assert response.status_code == 503
    assert response.json()["status"] == "degraded"
    assert response.json()["database"] == "unavailable"


def test_summary_endpoint(client):
    response = client.get("/api/summary")
    assert response.status_code == 200
    payload = response.json()
    assert payload["region_count"] >= 6
    assert payload["population"] > 0
    assert payload["rent_to_income_ratio"] is not None


def test_compare_deduplicates_repeated_identifiers(client):
    payload = client.get("/api/compare?ids=3520005,3520005").json()
    assert [item["geoid"] for item in payload["items"]] == ["3520005"]


def test_map_data_endpoint(client):
    response = client.get("/api/map-data?metric=rent_burden")
    assert response.status_code == 200
    payload = response.json()
    assert payload["type"] == "FeatureCollection"
    assert payload["metadata"]["metric"] == "rent_burden_pct"
    assert payload["metadata"]["geography_type"] == "municipality"
    assert payload["metadata"]["data_quality"]["metric_status"] == "official"
    assert len(payload["features"]) >= 6
    assert "geometry" in payload["features"][0]


def test_map_data_endpoint_supports_census_tracts(client):
    response = client.get("/api/map-data?metric=rent_burden&type=census_tract&detail=display")
    assert response.status_code == 200
    payload = response.json()
    assert payload["metadata"]["geography_type"] == "census_tract"
    # This source snapshot has official or unavailable burden, but no estimated
    # rows. Genuine published zeros must not create a misleading mixed badge.
    assert payload["metadata"]["data_quality"]["metric_status"] == "official"
    assert len(payload["features"]) > 1000
    assert all(feature["properties"]["type"] == "census_tract" for feature in payload["features"])
    # Most tracts carry official income; at least one does.
    assert any(
        feature["properties"]["metrics"]["median_income"] is not None
        for feature in payload["features"]
    )


def test_tract_metrics_expose_field_level_provenance(client):
    response = client.get("/api/map-data?metric=median_income&type=census_tract&detail=display")
    payload = response.json()
    sample = payload["features"][0]["properties"]["metrics"]
    quality = sample["data_quality"]
    expected_keys = {
        "median_income",
        "median_rent",
        "population",
        "previous_population",
        "renter_households",
        "rent_burden_pct",
        "population_growth_pct",
        "affordability_index",
        "transit_score",
        "transit_route_count",
    }
    assert expected_keys <= set(quality)
    for status in quality.values():
        assert status in {"official", "derived", "estimated", "unavailable", "low_confidence"}


def test_map_data_includes_metric_catalog_for_local_repaint(client):
    payload = client.get("/api/map-data?metric=rent_burden&type=census_tract").json()
    catalog = payload["metadata"]["metric_catalog"]

    assert catalog["median_income"]["data_quality"]["metric_status"] == "official"
    assert catalog["rent_burden_pct"]["data_quality"]["metric_status"] == "official"
    assert catalog["transit_score"]["data_quality"]["metric_status"] == "derived"
    assert "GTFS" in catalog["transit_score"]["source"]
    assert payload["metadata"]["transit_snapshot"]["coverage_status"] == "complete"
    assert payload["metadata"]["transit_snapshot"]["missing_agencies"] == []


def test_municipal_transit_is_unavailable_in_both_map_and_repaint_catalog(client):
    for key in ("transit_score", "transit_route_count"):
        result = client.get("/api/map-data", params={"metric": key, "type": "municipality"}).json()
        metadata = result["metadata"]
        assert metadata["data_quality"]["metric_status"] == "unavailable"
        assert metadata["metric_catalog"][key]["data_quality"] == metadata["data_quality"]
        assert result["features"]
        assert all(feature["properties"]["value"] is None for feature in result["features"])


def test_transit_snapshot_discloses_actual_agency_coverage(client, db_session):
    import csv

    from app.services.seed import seed_transit_scores
    from etl.load_transit import CANONICAL_SCORES_PATH

    # The base fixture leaves scores unset for the import/repair tests.
    seed_transit_scores(db_session)
    routes = client.get("/api/transit-routes").json()
    manifest = routes["metadata"]
    assert manifest["coverage_status"] == "complete"
    assert {agency["id"] for agency in manifest["included_agencies"]} == {
        "ttc",
        "miway",
        "go_transit",
        "durham",
        "brampton",
        "up_express",
        "oakville",
        "milton",
        "yrt",
    }
    assert manifest["missing_agencies"] == []
    assert manifest["service_calendar_policy"]["calendar_filtering"] is True
    assert manifest["service_calendar_policy"]["days"] == 7
    assert {feature["properties"]["agency_id"] for feature in routes["features"]} == {
        agency["id"] for agency in manifest["included_agencies"]
    }

    map_payload = client.get(
        "/api/map-data?metric=transit_score&type=census_tract"
    ).json()
    assert map_payload["metadata"]["data_quality"]["metric_status"] == "derived"
    assert map_payload["metadata"]["transit_snapshot"] == manifest
    assert "Brampton Transit" in map_payload["metadata"]["data_quality"]["description"]
    assert "UP Express" in map_payload["metadata"]["data_quality"]["description"]
    assert "Oakville Transit" in map_payload["metadata"]["data_quality"]["description"]
    assert "Milton Transit" in map_payload["metadata"]["data_quality"]["description"]
    assert "York Region Transit" in map_payload["metadata"]["data_quality"]["description"]
    assert "Burlington Transit" not in map_payload["metadata"]["data_quality"]["description"]

    # A new overlay must not mask old or missing scores in the seeded database.
    with CANONICAL_SCORES_PATH.open(encoding="utf-8", newline="") as handle:
        expected = {
            row["geoid"]: (int(row["transit_route_count"]), float(row["transit_score"]))
            for row in csv.DictReader(handle)
        }
    observed = {
        props["geoid"]: (props["metrics"]["transit_route_count"], props["metrics"]["transit_score"])
        for props in (feature["properties"] for feature in map_payload["features"])
    }
    assert len(map_payload["features"]) == len(observed) == manifest["artifacts"]["transit_scores.csv"]["tract_count"]
    assert observed == expected


def test_tract_missing_value_is_unavailable_not_fabricated(client):
    response = client.get("/api/map-data?metric=median_rent&type=census_tract&detail=display")
    features = response.json()["features"]
    missing = [
        f for f in features if f["properties"]["metrics"]["median_rent"] is None
    ]
    assert missing, "expected at least one tract with suppressed median rent"
    for feature in missing:
        assert feature["properties"]["metrics"]["data_quality"]["median_rent"] == "unavailable"


def test_tract_rent_burden_estimate_is_distinguishable_from_official(client, db_session):
    from app.models import Metric
    # Exercise the fallback deliberately, independently of changing real source
    # coverage. Genuine unflagged zeros in the real extract remain official.
    row = db_session.query(Metric).filter(Metric.geoid == "5350403.16", Metric.year == 2021).one()
    row.rent_burden_pct = None
    row.median_rent = 2000
    row.median_income = 100000
    db_session.commit()
    response = client.get("/api/map-data?metric=rent_burden&type=census_tract&detail=display")
    assert response.json()["metadata"]["data_quality"]["metric_status"] == "mixed"
    assert response.json()["metadata"]["metric_catalog"]["rent_burden_pct"]["data_quality"]["metric_status"] == "mixed"
    metrics = [f["properties"]["metrics"] for f in response.json()["features"]]

    official = [m for m in metrics if m["data_quality"]["rent_burden_pct"] == "official"]
    estimated = [m for m in metrics if m["data_quality"]["rent_burden_pct"] == "estimated"]
    unavailable = [m for m in metrics if m["data_quality"]["rent_burden_pct"] == "unavailable"]

    assert official and estimated, "both official and estimated rent burden must exist"
    # Estimated rows still carry a usable value computed from rent and income.
    for m in estimated:
        assert m["rent_burden_pct"] is not None
        assert m["median_rent"] is not None and m["median_income"] is not None
    # Unavailable rows must not fabricate a number.
    for m in unavailable:
        assert m["rent_burden_pct"] is None


def test_tract_low_denominator_growth_is_flagged(client):
    response = client.get("/api/map-data?metric=population&type=census_tract&detail=display")
    metrics = [f["properties"]["metrics"] for f in response.json()["features"]]
    flagged = [m for m in metrics if m["data_quality"]["population_growth_pct"] == "low_confidence"]
    assert flagged, "tracts with tiny previous populations must be flagged low_confidence"
    for m in flagged:
        assert m["previous_population"] is not None and m["previous_population"] < 100


def test_compare_tract_cmhc_count_matches_map_data_allocation(client):
    # CMHC count metrics must be allocated by each tract's share of ALL its
    # municipality's tracts. The comparison endpoint must not hand a single
    # selected tract the full municipal total (regression: shares were computed
    # over only the selected subset, so one tract got share == 1.0).
    map_payload = client.get(
        "/api/map-data?metric=housing_starts_total&type=census_tract&detail=display"
    ).json()
    target = next(
        f
        for f in map_payload["features"]
        if (f["properties"].get("cmhc_metrics") or {}).get("housing_starts_total")
    )
    geoid = target["properties"]["geoid"]
    map_value = target["properties"]["cmhc_metrics"]["housing_starts_total"]

    compare_payload = client.get(f"/api/compare?type=census_tract&ids={geoid}").json()
    compare_value = compare_payload["items"][0]["cmhc_metrics"]["housing_starts_total"]

    assert compare_value == map_value


def test_census_map_data_ignores_year_param(client):
    # Census data is a single 2021 vintage. Passing a non-2021 year to a census
    # metric must NOT return an empty map; it should fall back to the latest
    # census year so direct API callers always get data.
    base = client.get("/api/map-data?metric=median_income&type=census_tract&detail=display")
    future = client.get(
        "/api/map-data?metric=median_income&type=census_tract&detail=display&year=2025"
    )
    assert base.status_code == 200 and future.status_code == 200
    assert len(future.json()["features"]) == len(base.json()["features"]) > 1000
    assert future.json()["metadata"]["year"] == base.json()["metadata"]["year"]


def test_growth_map_domain_excludes_low_denominator_outliers(client):
    # Tracts with a tiny 2016 base produce absurd growth percentages; they must
    # not define the map's color scale (they are still shown, flagged, on click).
    payload = client.get(
        "/api/map-data?metric=population_growth_pct&type=census_tract&detail=display"
    ).json()
    domain = payload["metadata"]["domain"]
    features = payload["features"]

    reliable = [
        f["properties"]["metrics"]["population_growth_pct"]
        for f in features
        if f["properties"]["metrics"]["data_quality"]["population_growth_pct"] != "low_confidence"
        and f["properties"]["metrics"]["population_growth_pct"] is not None
    ]
    outliers = [
        f["properties"]["metrics"]["population_growth_pct"]
        for f in features
        if f["properties"]["metrics"]["data_quality"]["population_growth_pct"] == "low_confidence"
    ]
    assert domain["max"] == max(reliable)
    # The outliers still carry their real (larger) value for the detail panel.
    assert outliers and max(outliers) > domain["max"]


def test_cmhc_starts_on_tracts_is_mixed_official_and_estimated(client):
    response = client.get(
        "/api/map-data?metric=housing_starts_total&type=census_tract&detail=display&year=2022"
    )
    payload = response.json()
    assert payload["metadata"]["data_quality"]["metric_status"] == "mixed"
    sources = {
        f["properties"]["cmhc_metrics"]["starts_source"]
        for f in payload["features"]
        if f["properties"].get("cmhc_metrics")
    }
    # Both provenance kinds occur across the GTA tracts.
    assert "official" in sources
    assert "estimated_parent" in sources


def test_recent_starts_match_published_counts_in_each_cma(client):
    for year in (2023, 2024, 2025):
        payload = client.get(
            f"/api/map-data?metric=housing_starts_total&type=census_tract&detail=display&year={year}"
        ).json()
        assert payload["metadata"]["data_quality"]["metric_status"] == "official"
        rows = {f["properties"]["geoid"]: f["properties"] for f in payload["features"]}
        assert len(rows) == 1338
        for row in rows.values():
            assert row["cmhc_metrics"]["starts_source"] == "official"
            assert row["value"] is not None
            assert row["value"] == row["cmhc_metrics"]["housing_starts_total"]
        if year == 2025:
            for geoid, starts, rent, vacancy in (
                ("5320001.00", 6, 1743, 4.7),
                ("5370201.00", 0, 1977, 2.0),
            ):
                metrics = rows[geoid]["cmhc_metrics"]
                assert rows[geoid]["value"] == starts
                assert metrics["average_rent_total"] == rent
                assert metrics["vacancy_rate"] == vacancy
                assert metrics["average_rent_total_source"] == metrics["vacancy_rate_source"] == "survey_zone"
            assert rows["5350017.01"]["value"] == 0


def test_map_data_display_detail_compacts_geometry(client):
    full_response = client.get("/api/map-data?metric=rent_burden&detail=full")
    display_response = client.get("/api/map-data?metric=rent_burden&detail=display")
    assert full_response.status_code == 200
    assert display_response.status_code == 200
    assert len(display_response.content) < len(full_response.content)


def test_geography_endpoint_accepts_numeric_geoid(client):
    response = client.get("/api/geographies/3520005")
    assert response.status_code == 200
    payload = response.json()
    assert payload["geoid"] == "3520005"
    assert "geometry" in payload
    assert payload["metrics"]["median_income"] is not None
    # Field-level provenance survives the response model on the detail endpoint.
    assert payload["metrics"]["data_quality"]["median_income"] == "official"


def test_compare_endpoint_preserves_requested_ids(client):
    response = client.get("/api/compare?ids=3520005,3521005")
    assert response.status_code == 200
    payload = response.json()
    assert payload["cmhc_year"] >= 2021
    items = payload["items"]
    assert [item["geoid"] for item in items] == ["3520005", "3521005"]


def test_summary_endpoint_filters_to_census_tracts(client):
    response = client.get("/api/summary?type=census_tract&year=2025")
    assert response.status_code == 200
    payload = response.json()
    assert payload["region_count"] == 1338
    assert payload["population"] == 6677837
    assert len({g["county"] for g in payload["selected_geographies"]}) == 23
    assert "Brock and Scugog" in payload["notes"][-1]
    municipal = client.get("/api/summary?type=municipality&year=2025").json()
    omitted = client.get("/api/summary?type=municipality&ids=3518039,3518020&year=2025").json()
    for field in ("population", "housing_starts_total", "housing_completions"):
        assert payload[field] + omitted[field] == municipal[field]
    # Two tracts in a municipality still refer to one municipal survey.
    two = client.get("/api/summary?type=census_tract&ids=5350003.00,5350200.01&year=2025").json()
    assert two["housing_starts_total"] == 10561


def test_invalid_metric_returns_400(client):
    response = client.get("/api/map-data?metric=not_a_metric")
    assert response.status_code == 400


def test_geographies_list_defaults_to_municipalities(client):
    response = client.get("/api/geographies")
    assert response.status_code == 200
    payload = response.json()
    assert payload["year"] == 2021
    assert len(payload["items"]) == 25
    assert all(item["type"] == "municipality" for item in payload["items"])


def test_geographies_list_excludes_full_geometry(client):
    response = client.get("/api/geographies")
    assert response.status_code == 200
    items = response.json()["items"]
    for item in items:
        assert item["geoid"]
        assert item["name"]
        assert "geometry" not in item


def test_geographies_search_filters_by_name(client):
    response = client.get("/api/geographies?search=Toronto")
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) >= 1
    assert any("Toronto" in item["name"] for item in items)


def test_geographies_search_returns_empty_for_no_match(client):
    response = client.get("/api/geographies?search=Nonexistent999")
    assert response.status_code == 200
    assert response.json()["items"] == []


def test_geographies_search_is_literal_and_trims_whitespace(client):
    for term in ("%", "_", "Tor%to", "Tor_nto", "   "):
        response = client.get("/api/geographies", params={"search": term})
        assert response.status_code == 200
        assert response.json()["items"] == [], term

    for term in ("  tOrOnTo ", "3520005"):
        response = client.get("/api/geographies", params={"search": term})
        assert [item["geoid"] for item in response.json()["items"]] == ["3520005"]


def test_geography_not_found_returns_404(client):
    response = client.get("/api/geographies/9999999")
    assert response.status_code == 404


def test_compare_defaults_to_top_by_population(client):
    response = client.get("/api/compare")
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) <= 6
    assert len(items) >= 1
    populations = [item["metrics"]["population"] for item in items]
    assert populations == sorted(populations, reverse=True)


def test_compare_with_census_tracts(client):
    response = client.get("/api/compare?type=census_tract")
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) >= 1
    assert all(item["type"] == "census_tract" for item in items)


def test_summary_with_selected_geography(client):
    response = client.get("/api/summary?ids=3520005")
    assert response.status_code == 200
    payload = response.json()
    assert payload["region_count"] == 1
    assert payload["selected_geographies"][0]["name"] == "Toronto"


def test_summary_nonexistent_ids_returns_404(client):
    response = client.get("/api/summary?ids=9999999")
    assert response.status_code == 404


def test_invalid_geography_type_returns_400(client):
    response = client.get("/api/geographies?type=invalid_type")
    assert response.status_code == 400


def test_health_reports_database_status(client):
    response = client.get("/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["database"] == "ok"
    assert payload["service"] == "civicscope-api"


def test_health_supports_head(client):
    response = client.head("/health")
    assert response.status_code == 200
    assert response.content == b""


def test_openapi_operation_ids_are_unique(client):
    schema = client.get("/openapi.json").json()
    operation_ids = [
        operation["operationId"]
        for path in schema["paths"].values()
        for operation in path.values()
        if isinstance(operation, dict) and "operationId" in operation
    ]

    assert operation_ids
    assert len(operation_ids) == len(set(operation_ids))
    assert schema["paths"]["/health"]["get"]["operationId"] == "health_check"
    assert "head" not in schema["paths"]["/health"]


def test_api_responses_include_security_headers(client):
    response = client.get("/health")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert response.headers["X-Frame-Options"] == "DENY"


def test_api_security_headers_on_data_endpoints(client):
    response = client.get("/api/summary")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
