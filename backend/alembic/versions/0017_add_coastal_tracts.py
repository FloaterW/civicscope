"""Restore four shoreline tracts excluded by off-land centroids.

Only supplement existing official Census municipalities. A fresh installation
loads all four with the rest of the packaged seed once migrations finish.
"""
import hashlib
import json
from pathlib import Path

import sqlalchemy as sa
from alembic import op

revision = "0017_add_coastal_tracts"
down_revision = "0016_transit_up_express"
branch_labels = None
depends_on = None

SNAPSHOT = Path(__file__).with_name("0017_coastal_tracts.json")
SHA256 = "84efd1956ccd47db639d21fd18b0da07054b9d06fc75b44d9e84dd5e5be845ec"
PARENTS = {"Toronto": "3520005", "Georgina": "3519070"}
CSD_SOURCE = "Statistics Canada 2021 cartographic census subdivision boundary, filtered to GTA municipalities."
GEOM = "ST_SetSRID(ST_MakeValid(ST_GeomFromGeoJSON(geometry::text)), 4326)"


def snapshot():
    raw = SNAPSHOT.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError("Shoreline tract data does not match the reviewed migration")
    return json.loads(raw)


def _table(name, fields):
    # Freeze the original fields here, independent of later ORM changes.
    return sa.table(name, sa.column("id", sa.Integer), *(
        sa.column(key, sa.JSON if key in ("geometry", "bbox") else None) for key in fields
    ))


def _marker(geoid, geo_id, metric_id):
    return f"{revision}:{geoid}:{geo_id}:{metric_id}"


def apply_tracts(connection):
    for row in snapshot():
        metric = {"geoid": row["geoid"], **row.pop("metric")}
        g, m = _table("geographies", row), _table("metrics", metric)
        parent = connection.execute(sa.select(g.c.id).where(
            g.c.geoid == PARENTS[row["county"]], g.c.name == row["county"],
            g.c.type == "municipality", g.c.geometry_source == CSD_SOURCE,
        )).scalar_one_or_none()
        if parent is None or connection.execute(sa.select(g.c.id).where(g.c.geoid == row["geoid"])).first():
            continue
        geo_id = connection.execute(g.insert().values(**row).returning(g.c.id)).scalar_one()
        metric_id = connection.execute(m.insert().values(**metric).returning(m.c.id)).scalar_one()
        if connection.dialect.name == "postgresql":
            connection.execute(sa.text(f"UPDATE geographies SET geom = {GEOM} WHERE id = :id"), {"id": geo_id})
        # Recording both identities means a downgrade cannot remove a matching
        # pre-existing row or one reinserted by a later data load.
        connection.execute(sa.text("""
            INSERT INTO etl_runs (source, status, started_at, completed_at, row_count)
            VALUES (:source, 'success', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 2)
        """), {"source": _marker(row["geoid"], geo_id, metric_id)})


def revert_tracts(connection):
    for row in snapshot():
        geoid = row["geoid"]
        metric = {"geoid": geoid, **row.pop("metric")}
        g, m = _table("geographies", row), _table("metrics", metric)
        found = connection.execute(sa.select(g).where(g.c.geoid == geoid)).mappings().first()
        values = connection.execute(sa.select(m).where(m.c.geoid == geoid)).mappings().all()
        if not found or len(values) != 1:
            continue
        if any(found[k] != v for k, v in row.items()) or any(values[0][k] != v for k, v in metric.items()):
            continue
        source = _marker(geoid, found["id"], values[0]["id"])
        if not connection.execute(sa.text("SELECT 1 FROM etl_runs WHERE source = :source"), {"source": source}).first():
            continue
        # Both child tables have ON DELETE CASCADE. Never drop user additions.
        if connection.execute(sa.text("""
            SELECT 1 FROM cmhc_metrics WHERE geoid = :geoid
            UNION ALL SELECT 1 FROM cmhc_tract_metrics WHERE geoid = :geoid
        """), {"geoid": geoid}).first():
            continue
        if connection.dialect.name == "postgresql" and not connection.execute(
            sa.text(f"SELECT ST_Equals(geom, {GEOM}) FROM geographies WHERE id = :id"), {"id": found["id"]}
        ).scalar():
            continue
        connection.execute(m.delete().where(m.c.id == values[0]["id"]))
        connection.execute(g.delete().where(g.c.id == found["id"]))
        connection.execute(sa.text("DELETE FROM etl_runs WHERE source = :source"), {"source": source})


def upgrade():
    apply_tracts(op.get_bind())


def downgrade():
    revert_tracts(op.get_bind())
