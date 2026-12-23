"""Add York Region Transit and Milton Transit to the December 13–19 scores.

Preserve custom metrics, non-2021 observations and other boundary vintages.
Fresh installs populate the current seed after migrations finish.
"""
import csv
import hashlib
from pathlib import Path

from alembic import op
from sqlalchemy import text

from app.db import revision_rows

revision = "0019_transit_york_milton"
down_revision = "0018_cmhc_tract_completions"
branch_labels = None
depends_on = None

SNAPSHOT = Path(__file__).with_name("0019_transit_20261213.csv")
SHA256 = "bd0274d0c7b17972266661ef39d94c20ee7a6663bf1c38ead2f325bf7ca60ef3"
BOUNDARY = (
    "Statistics Canada 2021 cartographic census tract boundary; filtered to GTA "
    "municipalities by tract centroid. Metrics are official 2021 Census Profile values."
)
BOUNDARIES = {"centroid": BOUNDARY, "interior": BOUNDARY.replace("tract centroid.", "tract interior point.")}


def apply_snapshot(connection, *, reverse=False, journal=None):
    content = SNAPSHOT.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(content).hexdigest() != SHA256:
        raise ValueError("Transit migration data does not match the audited change set")
    source, target = ("new", "old") if reverse else ("old", "new")
    changes = [
        {
            "geoid": row["geoid"], "boundary": BOUNDARIES[row["location"]],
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
