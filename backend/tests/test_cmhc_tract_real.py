"""Step 2: real CMHC census-tract SCSS values are served (labeled official)
where CMHC publishes them, and the labeled allocation estimate is kept elsewhere.
"""


def _feature(payload, geoid):
    return next(
        (f for f in payload["features"] if f["properties"]["geoid"] == geoid), None
    )


def test_seed_cmhc_tract_reseeds_when_a_value_changed(db_session):
    # A regenerated CSV (corrected value) must reseed even though the row count
    # is unchanged — same stale-volume guard as the demo/CMHC seeders.
    from app.models import CmhcTractMetric
    from app.services.seed import seed_cmhc_tract_data

    row = (
        db_session.query(CmhcTractMetric)
        .filter(CmhcTractMetric.geoid == "5350017.01", CmhcTractMetric.year == 2023)
        .one()
    )
    official = row.housing_starts_total
    row.housing_starts_total = official + 999
    db_session.commit()

    reseeded = seed_cmhc_tract_data(db_session)  # no force
    assert reseeded > 0
    restored = (
        db_session.query(CmhcTractMetric)
        .filter(CmhcTractMetric.geoid == "5350017.01", CmhcTractMetric.year == 2023)
        .one()
    )
    assert restored.housing_starts_total == official


def test_seed_cmhc_tract_is_idempotent_when_unchanged(db_session):
    from app.services.seed import seed_cmhc_tract_data

    assert seed_cmhc_tract_data(db_session) == 0


def test_seed_loads_real_cmhc_tract_rows(db_session):
    from app.models import CmhcTractMetric

    assert db_session.query(CmhcTractMetric).count() > 5000
    # Known real value: Toronto tract 5350017.01 starts 2023 == 2304.
    row = (
        db_session.query(CmhcTractMetric)
        .filter(CmhcTractMetric.geoid == "5350017.01", CmhcTractMetric.year == 2023)
        .one()
    )
    assert row.housing_starts_total == 2304


def test_covered_tract_serves_real_starts_labeled_official(client):
    payload = client.get(
        "/api/map-data?metric=housing_starts_total&type=census_tract&detail=display&year=2023"
    ).json()
    f = _feature(payload, "5350017.01")
    assert f is not None
    assert f["properties"]["value"] == 2304
    cmhc = f["properties"]["cmhc_metrics"]
    assert cmhc["housing_starts_total"] == 2304
    assert cmhc["starts_source"] == "official"
    # A wider-area rent can coexist with entirely published counts.
    assert cmhc["allocated"] is False


def test_previously_mismatched_tract_reverts_to_estimate_when_unsupported(client):
    payload = client.get(
        "/api/map-data?metric=housing_starts_total&type=census_tract&detail=display&year=2018"
    ).json()
    f = _feature(payload, "5320008.08")
    assert f is not None
    cmhc = f["properties"]["cmhc_metrics"]
    assert cmhc["starts_source"] == "estimated"
    assert cmhc["allocated"] is True


def test_zero_parent_tract_is_served_as_official_zero(client):
    # Toronto's parent tract 0044.00 recorded zero starts in 2018.
    payload = client.get(
        "/api/map-data?metric=housing_starts_total&type=census_tract&detail=display&year=2018"
    ).json()
    f = _feature(payload, "5350044.01")
    assert f is not None
    cmhc = f["properties"]["cmhc_metrics"]
    assert cmhc["housing_starts_total"] == 0
    assert cmhc["starts_source"] == "official"


def test_nonzero_parent_tract_is_labeled_estimated_parent(client):
    # 5350011.01/.02/.03 split from CMHC parent 0011.00 (437 starts in 2018). Their
    # allocated values are a distinct "estimated_parent" provenance and must sum
    # back to the real parent total.
    payload = client.get(
        "/api/map-data?metric=housing_starts_total&type=census_tract&detail=display&year=2018"
    ).json()
    children = [_feature(payload, g) for g in ("5350011.01", "5350011.02", "5350011.03")]
    assert all(c is not None for c in children)
    sources = {c["properties"]["cmhc_metrics"]["starts_source"] for c in children}
    assert sources == {"estimated_parent"}
    assert sum(c["properties"]["cmhc_metrics"]["housing_starts_total"] for c in children) == 437


def test_badge_is_mixed_for_count_metric_in_tract_mode(client):
    payload = client.get(
        "/api/map-data?metric=housing_starts_total&type=census_tract&detail=display&year=2018"
    ).json()
    dq = payload["metadata"]["data_quality"]
    # Some tracts real, some estimated -> mixed provenance.
    assert dq["metric_status"] == "mixed"
    assert "official" in dq["description"].lower() and "estimat" in dq["description"].lower()


def test_correct_metro_area_is_used_for_construction_and_rent(client):
    ids = "5320001.00,5370206.00"
    historical = client.get(f"/api/compare?type=census_tract&ids={ids}&year=2018").json()
    current = client.get(f"/api/compare?type=census_tract&ids={ids}&year=2025").json()
    for item in historical["items"]:
        metric = item["cmhc_metrics"]
        assert (metric["housing_starts_total"], metric["housing_completions"]) == {
            "5320001.00": (33, 19), "5370206.00": (62, 1),
        }[item["geoid"]]
        assert metric["starts_source"] == metric["completions_source"] == "official"
    assert len(historical["items"]) == len(current["items"]) == 2
    for item in current["items"]:
        metric = item["cmhc_metrics"]
        assert (metric["housing_starts_total"], metric["average_rent_total"], metric["vacancy_rate"]) == {
            "5320001.00": (6, 1743, 4.7), "5370206.00": (3, 1751, 0.7),
        }[item["geoid"]]
        assert metric["housing_completions"] == {"5320001.00": 6, "5370206.00": 0}[item["geoid"]]
        assert metric["starts_source"] == metric["completions_source"] == "official"
        expected_source = {"5320001.00": "survey_zone", "5370206.00": "official"}[item["geoid"]]
        assert metric["average_rent_total_source"] == metric["vacancy_rate_source"] == expected_source
        if expected_source == "official":
            assert metric["rms_grades"]["average_rent_total"] == metric["rms_grades"]["vacancy_rate"] == "B"
        else:
            assert {"average_rent_total", "vacancy_rate"}.issubset(metric["rms_suppressed"])


def test_compare_serves_real_tract_value_consistent_with_map(client):
    # Regression: /api/compare must show the SAME real CMHC value as the map for
    # a covered tract, not the allocation estimate (they diverged before fix).
    map_payload = client.get(
        "/api/map-data?metric=housing_starts_total&type=census_tract&detail=display&year=2023"
    ).json()
    f = _feature(map_payload, "5350017.01")
    map_value = f["properties"]["cmhc_metrics"]["housing_starts_total"]
    assert map_value == 2304

    compare = client.get("/api/compare?type=census_tract&ids=5350017.01&year=2023").json()
    cm = compare["items"][0]["cmhc_metrics"]
    assert cm["housing_starts_total"] == map_value
    assert cm["starts_source"] == "official"


def test_detail_panel_starts_stays_official_regardless_of_mapped_metric(client):
    # Regression: the cmhc_metrics panel must reflect the tract's REAL starts
    # provenance even when the map is colored by a different CMHC metric
    # (rental_universe). Previously real_tract data was only loaded for the
    # mapped metric, so starts was mislabeled "estimated" here.
    payload = client.get(
        "/api/map-data?metric=rental_universe&type=census_tract&detail=display&year=2023"
    ).json()
    f = _feature(payload, "5350017.01")
    cmhc = f["properties"]["cmhc_metrics"]
    assert cmhc["housing_starts_total"] == 2304
    assert cmhc["starts_source"] == "official"


def test_real_value_replaces_allocation_not_adds_to_it(client):
    # The covered tract's served value equals the real CMHC value exactly,
    # never the renter-share allocation of the municipal total.
    payload = client.get(
        "/api/map-data?metric=housing_completions&type=census_tract&detail=display&year=2022"
    ).json()
    # 5350016.00 completions 2022 == 1011 (real published value); assert it is
    # used verbatim (source official) rather than allocated.
    f = _feature(payload, "5350016.00")
    assert f is not None
    assert f["properties"]["value"] == 1011
    assert f["properties"]["cmhc_metrics"]["housing_completions"] == 1011
    assert f["properties"]["cmhc_metrics"]["completions_source"] == "official"
