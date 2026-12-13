"""Correct Oshawa and Burlington SCSS records and add 2025 starts.

The frozen delta covers 257 replacements, 30 unsupported records to withdraw
and 1,884 additions. Fresh databases receive the current CSV during seeding.
Downgrade replays the prior package, including its known geographic errors,
and should only be used for a coordinated application rollback.
"""

import csv
import hashlib
from pathlib import Path

from alembic import op
from sqlalchemy import text

revision = "0014_cmhc_tract_codes"
down_revision = "0013_transit_service_week"
branch_labels = None
depends_on = None

SNAPSHOT = Path(__file__).with_name("0014_cmhc_20261213.csv")
SHA256 = "c6ee076677f3c83798820710441129d3bff0556c04d13b4a83f71594154a8663"
BOUNDARY = (
    "Statistics Canada 2021 cartographic census tract boundary; filtered to GTA "
    "municipalities by tract centroid. Metrics are official 2021 Census Profile values."
)
TRACT = """
    FROM geographies
    WHERE geoid = :geoid AND type = 'census_tract' AND geometry_source = :boundary
"""
# Compare all four fields, including nullable completions, at write time.
# Preserve any manual overrides, subsequent revisions and custom geometries.
MATCH = f"""
    WHERE geoid = :geoid AND year = :year AND EXISTS (SELECT 1 {TRACT})
      AND housing_starts_total IS NOT DISTINCT FROM :old_starts
      AND housing_starts_total_source IS NOT DISTINCT FROM :old_starts_source
      AND housing_completions IS NOT DISTINCT FROM :old_completions
      AND housing_completions_source IS NOT DISTINCT FROM :old_completions_source
"""
QUERIES = {
    "insert": text(f"""
        INSERT INTO cmhc_tract_metrics
            (geoid, year, housing_starts_total, housing_starts_total_source,
             housing_completions, housing_completions_source)
        SELECT geoid, :year, :new_starts, :new_starts_source,
               :new_completions, :new_completions_source
        {TRACT}
        ON CONFLICT (geoid, year) DO NOTHING
    """),
    "update": text(f"""
        UPDATE cmhc_tract_metrics
           SET housing_starts_total = :new_starts, housing_starts_total_source = :new_starts_source,
               housing_completions = :new_completions, housing_completions_source = :new_completions_source
        {MATCH}
    """),
    "delete": text(f"DELETE FROM cmhc_tract_metrics {MATCH}"),
}


def apply_snapshot(connection, *, reverse=False):
    content = SNAPSHOT.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(content).hexdigest() != SHA256:
        raise ValueError("CMHC migration data does not match the audited change set")
    if not connection.execute(text("SELECT 1 FROM cmhc_tract_metrics LIMIT 1")).first():
        return
    groups = {key: [] for key in QUERIES}
    for row in csv.DictReader(content.decode("ascii").splitlines()):
        params = {"geoid": row["geoid"], "year": int(row["year"]), "boundary": BOUNDARY}
        for source, target in (("new", "old"), ("old", "new")):
            if not reverse:
                target = source
            for field in ("starts", "completions"):
                value = row[f"{source}_{field}"]
                params[f"{target}_{field}"] = int(value) if value else None
                params[f"{target}_{field}_source"] = row[f"{source}_{field}_source"] or None
        # All rows in this snapshot have starts wherever a row exists.
        if params["old_starts"] is None:
            groups["insert"].append(params)
        elif params["new_starts"] is None:
            groups["delete"].append(params)
        else:
            groups["update"].append(params)
    for operation, query in QUERIES.items():
        connection.execute(query, groups[operation])


def upgrade():
    apply_snapshot(op.get_bind())


def downgrade():
    apply_snapshot(op.get_bind(), reverse=True)
