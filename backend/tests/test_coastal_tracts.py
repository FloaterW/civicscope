"""Regression tests for the four non-convex shoreline Census boundaries."""
import csv
import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import delete, select

from app.models import CmhcTractMetric, ETLRun, Geography, Metric
from app.services.metric_calculations import calculate_affordability_index
from app.services.seed import load_demo_seed

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("coast", ROOT / "alembic/versions/0017_add_coastal_tracts.py")
coast = importlib.util.module_from_spec(spec)
spec.loader.exec_module(coast)
IDS = ("5350003.00", "5350200.01", "5350210.04", "5350476.02")


def test_shoreline_snapshot_matches_census_and_transit_and_reconciles_both_cities():
    seed = {g["geoid"]: g for g in load_demo_seed()["geographies"]}
    with (ROOT / "app/data/transit_scores.csv").open(encoding="utf8") as f:
        scores = {r["geoid"]: r for r in csv.DictReader(f)}
    # The shoreline migration is immutable. Check its original scores against
    # the before side of 0019 and check today's published values separately.
    with (ROOT / "alembic/versions/0019_transit_20261213.csv").open(encoding="utf-8") as f:
        changed = {r["geoid"]: r for r in csv.DictReader(f) if r["geoid"] in IDS}
    assert set(changed) == set(IDS[:3])
    records = coast.snapshot()
    assert sorted(row["geoid"] for row in records) == list(IDS)
    for row in records:
        geo = seed[row["geoid"]]
        m = geo["metrics"][0]
        t = scores[row["geoid"]]
        count, score = int(t["transit_route_count"]), float(t["transit_score"])
        update = changed.get(row["geoid"])
        if update:
            assert update["location"] == "interior"
            assert (count, score) == (int(update["new_count"]), float(update["new_score"]))
            count, score = int(update["old_count"]), float(update["old_score"])
        assert row.pop("metric") == {
            **m, "transit_score": score, "transit_route_count": count,
            "affordability_index": calculate_affordability_index(m["median_rent"], m["median_income"]),
        }
        assert row == {k: v for k, v in geo.items() if k != "metrics"}
        assert "tract interior point" in geo["geometry_source"]
    groups = {}
    for row in seed.values():
        if row["type"] == "census_tract":
            groups.setdefault(row["county"], []).append(row)
    municipal = {row["name"]: row for row in seed.values() if row["type"] == "municipality"}
    assert set(groups) == set(municipal) - {"Brock", "Scugog"}
    assert len(groups["Toronto"]) == 585 and len(groups["Georgina"]) == 9
    for city, cells in groups.items():
        assert sum(g["metrics"][0]["population"] for g in cells) == municipal[city]["metrics"][0]["population"]


def test_upgrade_skips_existing_tracts_preserves_custom_fields_and_is_reversible(db_session):
    db = db_session
    db.execute(delete(Geography).where(Geography.geoid.in_(IDS[1:])))
    db.flush()
    conn = db.connection()
    for _ in range(2):
        coast.apply_tracts(conn)
    added = db.scalars(select(ETLRun).where(ETLRun.source.startswith(coast.revision))).all()
    assert len(added) == 3
    assert db.query(Geography).count() == 1363
    for record in coast.snapshot()[1:]:
        got = db.query(Metric).filter_by(geoid=record["geoid"]).one()
        assert all(getattr(got, key) == value for key, value in record["metric"].items())
    db.query(Metric).filter_by(geoid=IDS[1]).one().population = 42
    db.add(CmhcTractMetric(geoid=IDS[2], year=2030, housing_starts_total=11))
    db.flush()
    for _ in range(2):
        coast.revert_tracts(conn)
    assert set(db.scalars(select(Geography.geoid).where(Geography.geoid.in_(IDS)))) == set(IDS[:3])
    assert db.query(Metric).filter_by(geoid=IDS[1]).one().population == 42
    assert db.query(CmhcTractMetric).filter_by(geoid=IDS[2], year=2030).one().housing_starts_total == 11
    assert not db.query(Metric).filter_by(geoid=IDS[-1]).count()
    db.query(Geography).filter_by(geoid="3519070").one().geometry_source = "Custom"
    db.flush()
    coast.apply_tracts(conn)
    assert not db.query(Geography).filter_by(geoid=IDS[-1]).count()


def test_invalid_migration_payload_fails_closed(tmp_path, monkeypatch):
    bad = tmp_path / "bad.json"
    bad.write_bytes(b"[]")
    monkeypatch.setattr(coast, "SNAPSHOT", bad)
    with pytest.raises(ValueError, match="reviewed migration"):
        coast.snapshot()


def test_tract_refresh_keeps_both_geometry_attributions(tmp_path):
    from etl.load_tract_census import TractMetric, update_seed_with_official_metrics
    import json
    selected = [g for g in load_demo_seed()["geographies"] if g["geoid"] in (*IDS, "5350403.16")]
    path = tmp_path / "sample.json"
    path.write_text(json.dumps({"metadata": {}, "geographies": selected}))
    metrics = [TractMetric(geoid=g["geoid"], **g["metrics"][0]) for g in selected]
    assert update_seed_with_official_metrics(path, metrics) == 5
    assert json.loads(path.read_bytes())["geographies"] == selected
