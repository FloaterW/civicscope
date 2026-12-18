"""Synchronize passenger access for seven agencies for December 13–19.

Preserve custom metrics, non-2021 observations and other boundary vintages.
Fresh installs populate the current seed after migrations finish.
"""
import csv
import hashlib
from pathlib import Path

from alembic import op
from sqlalchemy import text

from app.db import revision_rows

revision = "0016_transit_up_express"
down_revision = "0015_cmhc_rental_zones"
branch_labels = None
depends_on = None

SNAPSHOT = Path(__file__).with_name("0016_transit_20261213.csv")
SHA256 = "348a08514667e53989ea42e1b79395d97e471ad7b306db6572f45d183a93e813"
BOUNDARY = (
    "Statistics Canada 2021 cartographic census tract boundary; filtered to GTA "
    "municipalities by tract centroid. Metrics are official 2021 Census Profile values."
)


def apply_snapshot(connection, *, reverse=False, journal=None):
    content = SNAPSHOT.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(content).hexdigest() != SHA256:
        raise ValueError("Transit migration data does not match the audited change set")
    source, target = ("new", "old") if reverse else ("old", "new")
    changes = [
        {
            "geoid": row["geoid"], "boundary": BOUNDARY,
            "old_count": int(row[f"{source}_count"]), "old_score": float(row[f"{source}_score"]),
            "new_count": int(row[f"{target}_count"]), "new_score": float(row[f"{target}_score"]),
        }
        for row in csv.DictReader(content.decode("ascii").splitlines())
    ]
    statement = text("""
        UPDATE metrics
           SET transit_route_count = :new_count, transit_score = :new_score
         WHERE geoid = :geoid AND year = 2021
           AND transit_route_count = :old_count AND transit_score = :old_score
           AND EXISTS (
               SELECT 1 FROM geographies g WHERE g.geoid = metrics.geoid
                 AND g.type = 'census_tract' AND g.geometry_source = :boundary
           )
    """)
    revision_rows.update_rows(connection, statement, changes, revision=journal, reverse=reverse)


def upgrade():
    apply_snapshot(op.get_bind(), journal=revision)


def downgrade():
    apply_snapshot(op.get_bind(), journal=revision, reverse=True)
