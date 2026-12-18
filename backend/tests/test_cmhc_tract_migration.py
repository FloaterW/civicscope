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
spec = importlib.util.spec_from_file_location(
    "cmhc_completion_migration", ROOT / "alembic/versions/0018_cmhc_tract_completions.py",
)
annual = importlib.util.module_from_spec(spec)
spec.loader.exec_module(annual)

# The pre-0018 release contained neither these shoreline rows nor any tract
# completions after 2022. Its full serialized digest is verified below before
# applying either migration, including every genuine zero and source flag.
COASTAL = {"5350003.00", "5350200.01", "5350210.04", "5350476.02"}
FIELDS = ("geoid, year, housing_starts_total, housing_starts_total_source, "
          "housing_completions, housing_completions_source")


def prior_release(rows):
    result = []
    for row in rows:
        if row["geoid"] in COASTAL:
            continue
        prior = row.copy()
        if prior["year"] >= 2023:
            prior["housing_completions"] = prior["housing_completions_source"] = None
        result.append(prior)
    return result


def check_completion_overrides(connection):
    """Preserve previous custom data, changes after upgrade, and unreviewed boundaries."""
    savepoint = connection.begin_nested()
    connection.execute(text("""
        UPDATE cmhc_tract_metrics SET housing_completions = 777, housing_completions_source = 'custom'
        WHERE geoid = '5320001.00' AND year = 2025
    """))
    connection.execute(text("""
        UPDATE cmhc_tract_metrics SET housing_starts_total = 888
        WHERE geoid = '5350017.01' AND year = 2025
    """))
    connection.execute(text("DELETE FROM cmhc_tract_metrics WHERE geoid = '5370206.00' AND year = 2025"))
    connection.execute(text("""
        UPDATE geographies SET geometry_source = 'custom' WHERE geoid IN ('5350476.02', '5320002.01')
    """))
    connection.execute(text(f"""
        INSERT INTO cmhc_tract_metrics ({FIELDS}) VALUES ('5350200.01', 2025, 999, 'custom', 444, 'custom'),
            ('5350210.04', 2025, 0, 'official', 602, 'official')
    """))

    def values(geoid):
        return connection.execute(text("""
            SELECT housing_starts_total, housing_starts_total_source, housing_completions, housing_completions_source
            FROM cmhc_tract_metrics WHERE geoid = :geoid AND year = 2025
        """), {"geoid": geoid}).first()

    annual.apply_snapshot(connection)
    assert values("5320001.00")[2:] == (777, "custom")
    assert values("5350017.01") == (888, "official", None, None)
    assert values("5370206.00") is None and values("5350476.02") is None
    assert values("5320002.01")[2:] == (None, None)
    assert values("5350200.01") == (999, "custom", 444, "custom")
    assert values("5350003.00")[3] == "official"
    connection.execute(text("""
        UPDATE cmhc_tract_metrics SET housing_completions = 555
        WHERE geoid IN ('5350003.00', '5350001.00') AND year = 2025
    """))
    annual.apply_snapshot(connection, reverse=True)
    assert values("5350003.00")[2:] == (555, "official")
    # This exact match was already present. It was never inserted by 0018.
    assert values("5350210.04") == (0, "official", 602, "official")
    assert values("5350001.00")[2:] == (555, "official")
    assert values("5320001.00")[2:] == (777, "custom")
    assert values("5350200.01") == (999, "custom", 444, "custom")
    savepoint.rollback()


def check_tract_migration(connection):
    connection.execute(text("""
        CREATE TEMP TABLE geographies (geoid VARCHAR(20) PRIMARY KEY, type VARCHAR(40), geometry_source VARCHAR(240))
    """))
    identity = "SERIAL" if connection.dialect.name == "postgresql" else "INTEGER"
    connection.execute(text(f"""
        CREATE TEMP TABLE cmhc_tract_metrics (
            id {identity} PRIMARY KEY,
            geoid VARCHAR(20), year INTEGER, housing_starts_total INTEGER, housing_starts_total_source TEXT,
            housing_completions INTEGER, housing_completions_source TEXT, UNIQUE(geoid, year)
        )
    """))
    connection.execute(text("""
        CREATE TEMP TABLE etl_runs (
            source VARCHAR(120), status TEXT, started_at TIMESTAMP, completed_at TIMESTAMP, row_count INTEGER
        )
    """))

    def snapshot():
        rows = connection.execute(text(f"SELECT {FIELDS} FROM cmhc_tract_metrics ORDER BY geoid, year"))
        content = io.StringIO()
        writer = csv.writer(content, lineterminator="\n")
        writer.writerow(rows.keys())
        writer.writerows(rows)
        return hashlib.sha256(content.getvalue().encode("ascii")).hexdigest()

    # On fresh installs the standard seed step, not a migration, supplies the data.
    migration.apply_snapshot(connection)
    annual.apply_snapshot(connection)
    assert connection.execute(text("SELECT COUNT(*) FROM cmhc_tract_metrics")).scalar() == 0
    with (ROOT / "app/data/cmhc_ct_metrics.csv").open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        for name in ("housing_starts_total", "housing_completions"):
            row[name] = int(row[name]) if row[name] else None
            row[name + "_source"] = row[name + "_source"] or None
        row["year"] = int(row["year"])
    connection.execute(text("INSERT INTO geographies VALUES (:geoid, 'census_tract', :boundary)"), [
        {"geoid": geoid, "boundary": annual.INTERIOR if geoid in COASTAL else migration.BOUNDARY}
        for geoid in {r["geoid"] for r in rows}
    ])
    connection.execute(text(f"""
        INSERT INTO cmhc_tract_metrics ({FIELDS}) VALUES (
            :geoid, :year, :housing_starts_total, :housing_starts_total_source,
            :housing_completions, :housing_completions_source)
    """), prior_release(rows))
    before = "118a34ea6819a6826349e994d0ea9c15f531f71dfec8cb7afe59d4fe4ee496cb"
    after = "49cca9d3c268fe13e4f8a14d296a993e3a444f892de4757f163a5e1a13bc29e5"
    assert snapshot() == after
    released = "8393a9c9a8aab18db1fb652a663db82ee0bd0a5b3c535578570058cae93550bd"
    for reverse in [False, False, True, True, False, True]:
        annual.apply_snapshot(connection, reverse=reverse)
        assert snapshot() == (after if reverse else released)
        assert connection.scalar(text("SELECT COUNT(*) FROM etl_runs")) == (0 if reverse else 27)
    check_completion_overrides(connection)
    assert snapshot() == after
    for reverse in [True, True, False, False, True]:
        migration.apply_snapshot(connection, reverse=reverse)
        assert snapshot() == (before if reverse else after)

    # Protect custom values for each operation (update, delete and add).
    connection.execute(text("""
        UPDATE cmhc_tract_metrics SET housing_completions = 777
        WHERE geoid IN ('5320001.00','5320008.08') AND year = 2018
    """))
    connection.execute(text(f"""
        INSERT INTO cmhc_tract_metrics ({FIELDS}) VALUES ('5320001.00', 2025, 888, 'official', NULL, NULL)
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
    annual.apply_snapshot(db_session.connection(), reverse=True)
    migration.apply_snapshot(db_session.connection(), reverse=True)
    migration.apply_snapshot(db_session.connection())
    annual.apply_snapshot(db_session.connection())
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


@pytest.mark.parametrize("revision,message", [
    (migration, "audited change set"), (annual, "reviewed completion records"),
])
def test_changed_delta_stops_before_database_access(tmp_path, monkeypatch, revision, message):
    corrupt = tmp_path / "corrupted.csv"
    corrupt.write_bytes(revision.SNAPSHOT.read_bytes() + b"\n")
    monkeypatch.setattr(revision, "SNAPSHOT", corrupt)
    with pytest.raises(ValueError, match=message):
        revision.apply_snapshot(None)
