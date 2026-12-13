"""Audit a 0013 database through upgrades, rollback and manual overrides."""

import csv
from dataclasses import replace
import hashlib
import importlib.util
import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import app.main as main
import app.services.seed as seed_service

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "cmhc_tract_migration", ROOT / "alembic/versions/0014_cmhc_tract_codes.py",
)
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)


def check_tract_migration(connection):
    connection.execute(text("""
        CREATE TEMP TABLE geographies (geoid VARCHAR(20) PRIMARY KEY, type VARCHAR(40), geometry_source VARCHAR(240))
    """))
    connection.execute(text("""
        CREATE TEMP TABLE cmhc_tract_metrics (
            geoid VARCHAR(20), year INTEGER, housing_starts_total INTEGER, housing_starts_total_source TEXT,
            housing_completions INTEGER, housing_completions_source TEXT, PRIMARY KEY(geoid, year)
        )
    """))

    def snapshot():
        rows = connection.execute(text("SELECT * FROM cmhc_tract_metrics ORDER BY geoid, year"))
        content = io.StringIO()
        writer = csv.writer(content, lineterminator="\n")
        writer.writerow(rows.keys())
        writer.writerows(rows)
        return hashlib.sha256(content.getvalue().encode("ascii")).hexdigest()

    # On fresh installs the standard seed step, not a migration, supplies the data.
    migration.apply_snapshot(connection)
    assert connection.execute(text("SELECT COUNT(*) FROM cmhc_tract_metrics")).scalar() == 0
    with (ROOT / "app/data/cmhc_ct_metrics.csv").open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        for name in ("housing_starts_total", "housing_completions"):
            row[name] = int(row[name]) if row[name] else None
            row[name + "_source"] = row[name + "_source"] or None
        row["year"] = int(row["year"])
    connection.execute(text("INSERT INTO geographies VALUES (:geoid, 'census_tract', :boundary)"), [
        {"geoid": geoid, "boundary": migration.BOUNDARY} for geoid in {r["geoid"] for r in rows}
    ])
    connection.execute(text("""
        INSERT INTO cmhc_tract_metrics VALUES (
            :geoid, :year, :housing_starts_total, :housing_starts_total_source,
            :housing_completions, :housing_completions_source)
    """), rows)
    before = "118a34ea6819a6826349e994d0ea9c15f531f71dfec8cb7afe59d4fe4ee496cb"
    after = "49cca9d3c268fe13e4f8a14d296a993e3a444f892de4757f163a5e1a13bc29e5"
    assert snapshot() == after
    for reverse in [True, True, False, False, True]:
        migration.apply_snapshot(connection, reverse=reverse)
        assert snapshot() == (before if reverse else after)

    # Protect custom values for each operation (update, delete and add).
    connection.execute(text("""
        UPDATE cmhc_tract_metrics SET housing_completions = 777
        WHERE geoid IN ('5320001.00','5320008.08') AND year = 2018
    """))
    connection.execute(text("""
        INSERT INTO cmhc_tract_metrics VALUES ('5320001.00', 2025, 888, 'official', NULL, NULL)
    """))
    connection.execute(text("UPDATE geographies SET geometry_source = 'custom' WHERE geoid = '5370201.00'"))
    migration.apply_snapshot(connection)
    assert connection.execute(text("SELECT COUNT(*) FROM cmhc_tract_metrics WHERE housing_completions = 777 "
                                   "AND geoid IN ('5320001.00','5320008.08') AND year = 2018")).scalar() == 2
    assert connection.execute(text("SELECT housing_starts_total FROM cmhc_tract_metrics "
                                   "WHERE geoid = '5320001.00' AND year = 2025")).scalar() == 888
    assert connection.execute(text("SELECT COUNT(*) FROM cmhc_tract_metrics "
                                   "WHERE geoid = '5370201.00' AND year = 2025")).scalar() == 0


def test_sqlite_tract_migration():
    with create_engine("sqlite://").begin() as connection:
        check_tract_migration(connection)


def test_production_startup_protects_custom_tract_data(monkeypatch, db_session):
    migration.apply_snapshot(db_session.connection(), reverse=True)
    migration.apply_snapshot(db_session.connection())
    db_session.commit()
    production = replace(main.settings, app_env="production", seed_on_startup=True, force_reseed=False)
    monkeypatch.setattr(main, "settings", production)
    monkeypatch.setattr(seed_service, "settings", production)
    monkeypatch.setattr(main, "validate_environment", lambda: [])
    monkeypatch.setattr(main, "init_db", lambda: None)
    monkeypatch.setattr(main, "SessionLocal", sessionmaker(bind=db_session.get_bind()))
    assert seed_service.seed_cmhc_tract_data(db_session) == 0
    with TestClient(main.create_app()):
        pass
    key = "WHERE geoid = '5320001.00' AND year = 2025"
    db_session.execute(text(f"UPDATE cmhc_tract_metrics SET housing_starts_total = 999 {key}"))
    db_session.commit()
    with pytest.raises(RuntimeError, match="Production CMHC tract data differs"):
        with TestClient(main.create_app()):
            pass
    # Render normally runs with startup seeding disabled.
    monkeypatch.setattr(main, "settings", replace(production, seed_on_startup=False))
    with TestClient(main.create_app()):
        pass
    assert db_session.scalar(text(f"SELECT housing_starts_total FROM cmhc_tract_metrics {key}")) == 999


def test_changed_delta_stops_before_database_access(tmp_path, monkeypatch):
    corrupt = tmp_path / "corrupted.csv"
    corrupt.write_bytes(migration.SNAPSHOT.read_bytes() + b"\n")
    monkeypatch.setattr(migration, "SNAPSHOT", corrupt)
    with pytest.raises(ValueError, match="audited change set"):
        migration.apply_snapshot(None)
