"""Replace municipal zone proxies with published municipal observations.

Also restore the reviewed quarterly completion and inventory series for Brock
and Scugog. Only rows on the original boundaries matching the previous release
are eligible. Fresh installations load the packaged seed after migration.
"""
import csv
import hashlib
from pathlib import Path

from alembic import op
from sqlalchemy import text

from app.db import revision_rows

revision = "0015_cmhc_rental_zones"
down_revision = "0014_cmhc_tract_codes"
branch_labels = None
depends_on = None

SNAPSHOT = Path(__file__).resolve().parents[2] / "app/data/cmhc_municipal_20261218.csv"
SHA256 = "e75622e7cda2bf5baf88e5dd3c3f5ea0e9ae586107cbc047c99e0f09daa481e9"
BOUNDARY = (
    "Statistics Canada 2021 cartographic census subdivision boundary, "
    "filtered to GTA municipalities."
)
FIELDS = (
    "vacancy_rate", "average_rent_total", "average_rent_bachelor", "average_rent_1br",
    "average_rent_2br", "average_rent_3br_plus", "rental_universe", "rms_surveyed",
    "housing_completions", "units_under_construction",
)
# Identifiers are fixed above. Compare the original values, including nulls,
# at write time to preserve overrides and avoid an intervening update race.
UPDATE = text(f"""
    UPDATE cmhc_metrics SET {', '.join(f'{field} = :new_{field}' for field in FIELDS)}
    WHERE geoid = :geoid AND year = :year
      AND EXISTS (SELECT 1 FROM geographies g WHERE g.geoid = :geoid
                  AND g.type = 'municipality' AND g.geometry_source = :boundary)
      AND {' AND '.join(f'{field} IS NOT DISTINCT FROM :old_{field}' for field in FIELDS)}
""")


def _value(field, raw):
    if field == "rms_surveyed":
        return bool(int(raw))
    if not raw:
        return None
    return float(raw) if field == "vacancy_rate" else int(raw)


def apply_snapshot(connection, *, reverse=False, journal=None):
    content = SNAPSHOT.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(content).hexdigest() != SHA256:
        raise ValueError("CMHC municipal migration data differs from the audited snapshot")
    if not connection.execute(text("SELECT 1 FROM cmhc_metrics LIMIT 1")).first():
        return
    params = []
    for row in csv.DictReader(content.decode("ascii").splitlines()):
        values = {"geoid": row["geoid"], "year": int(row["year"]), "boundary": BOUNDARY}
        for field in FIELDS:
            old, new = _value(field, row[f"old_{field}"]), _value(field, row[f"new_{field}"])
            values[f"old_{field}"], values[f"new_{field}"] = (new, old) if reverse else (old, new)
        params.append(values)
    revision_rows.update_rows(connection, UPDATE, params, revision=journal, reverse=reverse)


def upgrade():
    connection = op.get_bind()
    revision_rows.rows.create(connection)
    apply_snapshot(connection, journal=revision)


def downgrade():
    connection = op.get_bind()
    apply_snapshot(connection, journal=revision, reverse=True)
    revision_rows.rows.drop(connection)
