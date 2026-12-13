"""Apply the audited December 7–13 service week to existing 2021 tracts.

Fresh installs seed the current release after migrations. Existing deployments
may have seeding disabled. Pin both sides of the change so future refreshes
cannot change the meaning of this migration or its downgrade.
"""

import csv
import hashlib
from pathlib import Path

from alembic import op
from sqlalchemy import text

revision = "0013_transit_service_week"
down_revision = "0012_cmhc_bedroom_weights"
branch_labels = None
depends_on = None

SNAPSHOT = Path(__file__).with_name("0013_transit_20261207.csv")
SHA256 = "aac63ae4a7999fdd24daebdbc83f438d2237084c79a009c81606fc8e50e9b7a3"
BOUNDARY = (
    "Statistics Canada 2021 cartographic census tract boundary; filtered to GTA "
    "municipalities by tract centroid. Metrics are official 2021 Census Profile values."
)


def apply_snapshot(connection, *, reverse=False):
    content = SNAPSHOT.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(content).hexdigest() != SHA256:
        raise ValueError("Transit migration data does not match the audited change set")
    source, target = ("new", "old") if reverse else ("old", "new")
    params = [
        {
            "geoid": row["geoid"],
            "boundary": BOUNDARY,
            "old_count": int(row[f"{source}_count"]),
            "old_score": float(row[f"{source}_score"]),
            "new_count": int(row[f"{target}_count"]),
            "new_score": float(row[f"{target}_score"]),
        }
        for row in csv.DictReader(content.decode("ascii").splitlines())
    ]
    # Match the entire prior pair in the write. A custom value, different
    # boundary, or concurrent modification must not be silently overwritten.
    connection.execute(text("""
        UPDATE metrics
           SET transit_route_count = :new_count, transit_score = :new_score
         WHERE geoid = :geoid AND year = 2021
           AND transit_route_count = :old_count AND transit_score = :old_score
           AND EXISTS (
               SELECT 1 FROM geographies g WHERE g.geoid = metrics.geoid
                 AND g.type = 'census_tract' AND g.geometry_source = :boundary
           )
    """), params)


def upgrade():
    apply_snapshot(op.get_bind())


def downgrade():
    apply_snapshot(op.get_bind(), reverse=True)
