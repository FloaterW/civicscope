from types import SimpleNamespace

import pytest

from app.models import Geography, Metric
from app.services.seed import load_transit_scores, seed_transit_scores
from etl.load_transit import normalize_route_counts


def test_normalize_route_counts_keeps_zero_service_tracts():
    scores = normalize_route_counts({"zero": 0, "low": 2, "high": 20})

    assert set(scores) == {"zero", "low", "high"}
    assert scores["zero"] == (0, 0.0)
    assert scores["high"][1] == 100.0


def test_seed_transit_scores_fills_unlisted_tracts_with_zero(db_session, monkeypatch):
    # Simulate a legacy positive-only CSV independently of current coverage.
    legacy = [row for row in load_transit_scores() if row["transit_route_count"]]
    monkeypatch.setattr("app.services.seed.load_transit_scores", lambda: legacy)
    packaged_geoids = {row["geoid"] for row in legacy}
    missing = (
        db_session.query(Metric)
        .join(Geography, Geography.geoid == Metric.geoid)
        .filter(Geography.type == "census_tract", ~Metric.geoid.in_(packaged_geoids))
        .first()
    )
    assert missing is not None, "fixture should include at least one zero-service tract"

    updated = seed_transit_scores(db_session)
    db_session.refresh(missing)

    assert updated == 1338
    assert missing.transit_route_count == 0
    assert missing.transit_score == 0.0


def test_packaged_transit_scores_include_zeroes_and_match_all_tracts(db_session):
    rows = load_transit_scores()
    tracts = {row.geoid for row in db_session.query(Geography).filter(Geography.type == "census_tract")}
    counts = {row["geoid"]: row["transit_route_count"] for row in rows}
    assert set(counts) == tracts
    assert len(rows) == len(tracts) == 1338
    assert 0 in counts.values()
    normalized = normalize_route_counts(counts)
    for row in rows:
        assert normalized[row["geoid"]][1] == row["transit_score"]


def test_production_transit_only_initializes_blank_observations(db_session, monkeypatch):
    monkeypatch.setattr("app.services.seed.settings", SimpleNamespace(app_env="production"))
    assert seed_transit_scores(db_session) == 1338
    assert seed_transit_scores(db_session) == 0
    row = db_session.query(Metric).filter_by(geoid="5350528.31", year=2021).one()
    row.transit_score = 11.1
    db_session.commit()
    with pytest.raises(RuntimeError, match="Production transit"):
        seed_transit_scores(db_session)
    assert row.transit_score == 11.1


def test_duplicate_transit_records_are_not_silently_overwritten(db_session, monkeypatch):
    data = load_transit_scores()
    monkeypatch.setattr("app.services.seed.load_transit_scores", lambda: [*data, data[0]])
    with pytest.raises(ValueError, match="Duplicate transit"):
        seed_transit_scores(db_session)


def test_seed_transit_scores_repairs_stale_values(db_session):
    seed_transit_scores(db_session)
    target = db_session.query(Metric).filter(Metric.transit_route_count.isnot(None)).first()
    assert target is not None
    expected_count = target.transit_route_count
    expected_score = target.transit_score
    target.transit_route_count = 999
    target.transit_score = 99.9
    db_session.commit()

    updated = seed_transit_scores(db_session)
    db_session.refresh(target)

    assert updated == 1338
    assert target.transit_route_count == expected_count
    assert target.transit_score == expected_score


def test_seed_transit_skips_other_census_years(db_session):
    geoid = load_transit_scores()[0]["geoid"]
    legacy = Metric(geoid=geoid, year=2016, transit_score=93.2, transit_route_count=501)
    db_session.add(legacy)
    db_session.commit()
    assert seed_transit_scores(db_session, force=True) == 1338
    db_session.refresh(legacy)
    assert (legacy.transit_route_count, legacy.transit_score) == (501, 93.2)


def test_direct_transit_update_skips_other_years_and_municipalities(tmp_path):
    from sqlalchemy import create_engine, text
    from etl.load_transit import update_db

    url = f"sqlite:///{tmp_path / 'transit.db'}"
    engine = create_engine(url)
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE geographies (geoid TEXT PRIMARY KEY, type TEXT)"))
        connection.execute(text("CREATE TABLE metrics (geoid TEXT, year INT, transit_route_count INT, transit_score FLOAT)"))
        connection.execute(text("INSERT INTO geographies VALUES ('tract', 'census_tract'), ('city', 'municipality')"))
        connection.execute(text("INSERT INTO metrics VALUES ('tract', 2016, 2, 3), ('tract', 2021, 4, 5), ('city', 2021, 6, 7)"))
    assert update_db({"tract": (10, 90), "city": (20, 75)}, url) == 1
    with engine.connect() as connection:
        assert set(connection.execute(text("SELECT * FROM metrics"))) == {
            ("tract", 2016, 2, 3), ("tract", 2021, 10, 90), ("city", 2021, 6, 7),
        }
    engine.dispose()
