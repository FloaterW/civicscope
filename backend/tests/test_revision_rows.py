"""Exercise the actual Alembic entry points, including a partially refreshed DB."""

import csv
from itertools import islice

from alembic import op
import sqlalchemy as sa

from app.db.base import Base
from app.db.revision_rows import rows as revision_rows
from app.models import CmhcMetric, CmhcTractMetric, ETLRun, Geography, Metric
from test_cmhc_corrections import municipal
from test_cmhc_tract_migration import annual
from test_transit_migration import load_migration

transit = load_migration("0016_transit_up_express")


def _sample(snapshot):
    with snapshot.open(encoding="ascii") as stream:
        return list(islice(csv.DictReader(stream), 3))


def check_mixed_upgrade(connection, monkeypatch):
    monkeypatch.setattr(op, "get_bind", lambda: connection)
    tables = [CmhcMetric.__table__, Metric.__table__, CmhcTractMetric.__table__]
    Base.metadata.create_all(connection, tables=[Geography.__table__, ETLRun.__table__, *tables])
    areas = {}
    city, routes, tracts = (_sample(m.SNAPSHOT) for m in (municipal, transit, annual))
    for record in city + routes + tracts:
        key = record["geoid"]
        municipality = "." not in key
        areas[key] = dict(
            geoid=key, name=key, type="municipality" if municipality else "census_tract",
            geometry={}, bbox=[], geometry_source=municipal.BOUNDARY if municipality else transit.BOUNDARY,
        )
    connection.execute(Geography.__table__.insert(), list(areas.values()))

    # The same primary key occurs in all three tables. Row 2 already equals
    # the target release. Row 3 will receive a later, independent edit.
    for i, (rental, route, tract) in enumerate(zip(city, routes, tracts, strict=True), 1):
        prefix = "new" if i == 2 else "old"
        connection.execute(tables[0].insert().values(
            id=i, geoid=rental["geoid"], year=int(rental["year"]),
            **{field: municipal._value(field, rental[f"{prefix}_{field}"]) for field in municipal.FIELDS},
        ))
        connection.execute(tables[1].insert().values(
            id=i, geoid=route["geoid"], year=2021, transit_score=float(route[prefix + "_score"]),
            transit_route_count=int(route[prefix + "_count"]),
        ))
        connection.execute(tables[2].insert().values(
            id=i, geoid=tract["geoid"], year=int(tract["year"]), housing_starts_total=int(tract["starts"]),
            housing_starts_total_source="official", housing_completions=int(tract["completions"]) if i == 2 else None,
            housing_completions_source="official" if i == 2 else None,
        ))

    def contents():
        return [connection.execute(sa.select(t).order_by(t.c.id)).all() for t in tables]

    revisions = (municipal, transit, annual)
    before = contents()
    for migration in revisions:
        migration.upgrade()
    upgraded = contents()
    for old, new in zip(before, upgraded, strict=True):
        assert old[0] != new[0] and old[1] == new[1] and old[2] != new[2]
    assert set(connection.execute(sa.select(revision_rows))) == {
        (migration.revision, i) for migration in revisions for i in (1, 3)
    }

    for table, key in zip(tables, ("average_rent_total", "transit_route_count", "housing_completions"), strict=True):
        connection.execute(table.update().where(table.c.id == 3).values({key: 654321}))
    edited = contents()
    for migration in reversed(revisions):
        migration.downgrade()
        if migration is not municipal:
            assert not connection.scalar(sa.select(sa.func.count()).select_from(revision_rows).where(
                revision_rows.c.revision == migration.revision
            ))
    for prior, later, restored in zip(before, edited, contents(), strict=True):
        assert restored == [prior[0], prior[1], later[2]]
    assert not sa.inspect(connection).has_table(revision_rows.name)


def test_sqlite_mixed_upgrade_and_rollback(monkeypatch):
    with sa.create_engine("sqlite://").begin() as connection:
        check_mixed_upgrade(connection, monkeypatch)
