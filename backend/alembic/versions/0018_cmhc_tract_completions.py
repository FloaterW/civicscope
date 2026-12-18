"""Publish audited 2023â€“25 tract completions and extend annual shoreline data.

The new shoreline tracts use reviewed interior points. All other affected
rows must match the previous published starts and have no completion count.
Fresh installations load these records from the current seed after migration.
"""

import csv
import hashlib
from pathlib import Path

from alembic import op
from sqlalchemy import text

from app.db import revision_rows

revision = "0018_cmhc_tract_completions"
down_revision = "0017_add_coastal_tracts"
branch_labels = None
depends_on = None

SNAPSHOT = Path(__file__).with_name("0018_cmhc_20261218.csv")
SHA256 = "20e32547c9dfa6bfddffaa165282c1c99c6fba6d6d71adf3b589028a4df2ece7"
BOUNDARY = (
    "Statistics Canada 2021 cartographic census tract boundary; filtered to GTA "
    "municipalities by tract centroid. Metrics are official 2021 Census Profile values."
)
INTERIOR = BOUNDARY.replace("tract centroid.", "tract interior point.")
COASTAL = {"5350003.00", "5350200.01", "5350210.04", "5350476.02"}
TRACT = """
    FROM geographies
    WHERE geoid = :geoid AND type = 'census_tract' AND geometry_source = :boundary
"""
MATCH = f"""
    WHERE geoid = :geoid AND year = :year AND EXISTS (SELECT 1 {TRACT})
      AND housing_starts_total = :starts AND housing_starts_total_source = 'official'
      AND housing_completions IS NOT DISTINCT FROM :old_completions
      AND housing_completions_source IS NOT DISTINCT FROM :old_source
"""
UPDATE = text(f"""
    UPDATE cmhc_tract_metrics
       SET housing_completions = :new_completions, housing_completions_source = :new_source
    {MATCH}
""")
INSERT = text(f"""
    INSERT INTO cmhc_tract_metrics
        (geoid, year, housing_starts_total, housing_starts_total_source,
         housing_completions, housing_completions_source)
    SELECT geoid, :year, :starts, 'official', :new_completions, :new_source
    {TRACT}
    ON CONFLICT (geoid, year) DO NOTHING RETURNING id
""")
DELETE = text(f"""
    DELETE FROM cmhc_tract_metrics {MATCH}
       AND EXISTS (SELECT 1 FROM etl_runs
                    WHERE source = :prefix || CAST(cmhc_tract_metrics.id AS TEXT))
    RETURNING id
""")


def _shoreline(connection, row, reverse):
    # A manually loaded row can have exactly the published values. Rollback
    # must only remove a record that this migration actually inserted.
    prefix = f"{revision}:{row['geoid']}:{row['year']}:"
    inserted_id = connection.execute(DELETE if reverse else INSERT, {**row, "prefix": prefix}).scalar_one_or_none()
    if inserted_id is None:
        return
    marker = {"source": f"{prefix}{inserted_id}"}
    if reverse:
        connection.execute(text("DELETE FROM etl_runs WHERE source = :source"), marker)
    else:
        connection.execute(text("""
            INSERT INTO etl_runs (source, status, started_at, completed_at, row_count)
            VALUES (:source, 'success', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 1)
        """), marker)


def apply_snapshot(connection, *, reverse=False, journal=None):
    raw = SNAPSHOT.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError("CMHC tract migration differs from the reviewed completion records")
    if not reverse and not connection.execute(text("SELECT 1 FROM cmhc_tract_metrics LIMIT 1")).first():
        return
    updates, coastal = [], []
    for row in csv.DictReader(raw.decode("ascii").splitlines()):
        added = row["geoid"] in COASTAL
        value = int(row["completions"])
        params = {
            "geoid": row["geoid"], "year": int(row["year"]), "starts": int(row["starts"]),
            "boundary": INTERIOR if added else BOUNDARY,
            "old_completions": value if reverse else None,
            "new_completions": None if reverse else value,
            "old_source": "official" if reverse else None,
            "new_source": None if reverse else "official",
        }
        (coastal if added else updates).append(params)
    revision_rows.update_rows(connection, UPDATE, updates, revision=journal, reverse=reverse)
    for row in coastal:
        _shoreline(connection, row, reverse)


def upgrade():
    apply_snapshot(op.get_bind(), journal=revision)


def downgrade():
    apply_snapshot(op.get_bind(), journal=revision, reverse=True)
