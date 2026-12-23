"""Prove forward and reverse updates without touching nonstandard records."""

import csv
import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text


def load_migration(name):
    path = Path(__file__).resolve().parents[1] / "alembic/versions" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


MIGRATIONS = [
    ("0013_transit_service_week", 1140),
    ("0016_transit_up_express", 1090),
    ("0019_transit_york_milton", 1194),
]


def check_transit_roundtrip(db):
    db.execute(text("CREATE TEMP TABLE geographies (geoid TEXT PRIMARY KEY, type TEXT, geometry_source TEXT)"))
    db.execute(text("""CREATE TEMP TABLE metrics (
        geoid TEXT, year INTEGER, transit_route_count INTEGER, transit_score DOUBLE PRECISION,
        PRIMARY KEY(geoid, year))"""))
    for name, size in MIGRATIONS:
        with db.begin_nested() as scenario:
            check_snapshot(db, load_migration(name), size)
            scenario.rollback()


def check_snapshot(db, migration, size):
    migration.apply_snapshot(db)
    with migration.SNAPSHOT.open() as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == size
    data = [dict(geoid=r["geoid"], count=int(r["old_count"]), score=float(r["old_score"]),
                 boundary=migration.BOUNDARIES[r["location"]] if "location" in r else migration.BOUNDARY)
            for r in rows]
    db.execute(text("INSERT INTO geographies VALUES (:geoid, 'census_tract', :boundary)"), data)
    db.execute(text("INSERT INTO metrics VALUES (:geoid, 2021, :count, :score)"), data)
    db.execute(text("INSERT INTO metrics VALUES (:geoid, 2016, :count, :score)"), data[:1])
    db.execute(text("UPDATE geographies SET type = 'municipality' WHERE geoid = :geoid"), data[0])
    db.execute(text("UPDATE geographies SET geometry_source = 'custom' WHERE geoid = :geoid"), data[1])
    db.execute(text("UPDATE metrics SET transit_route_count = 500 WHERE geoid = :geoid"), data[2])

    def pairs():
        return {(g, y): (c, s) for g, y, c, s in db.execute(text("SELECT * FROM metrics"))}

    original = pairs()
    expected = {**original, **{
        (r["geoid"], 2021): (int(r["new_count"]), float(r["new_score"])) for r in rows[3:]
    }}
    for _ in range(2):
        migration.apply_snapshot(db)
        assert pairs() == expected
    migration.apply_snapshot(db, reverse=True)
    assert pairs() == original


def test_transit_migration():
    with create_engine("sqlite://").begin() as db:
        check_transit_roundtrip(db)


@pytest.mark.parametrize("name", [name for name, _ in MIGRATIONS])
def test_rejects_changed_transit_snapshot(tmp_path, monkeypatch, name):
    migration = load_migration(name)
    corrupt = tmp_path / "copy.csv"
    corrupt.write_bytes(migration.SNAPSHOT.read_bytes() + b"\n")
    monkeypatch.setattr(migration, "SNAPSHOT", corrupt)
    with pytest.raises(ValueError, match="audited change set"):
        migration.apply_snapshot(None)
