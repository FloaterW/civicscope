"""Record row identities for the reversible December 2026 data migrations.

Keep these definitions independent of changing application models. Each
revision updates a single table. The snapshots hold the original values.
"""
import sqlalchemy as sa
from sqlalchemy.engine import Connection
from sqlalchemy.sql.elements import TextClause

rows = sa.Table(
    "data_revision_rows",
    sa.MetaData(),
    sa.Column("revision", sa.String(32), primary_key=True),
    sa.Column("row_id", sa.Integer, primary_key=True),
)


def update_rows(
    connection: Connection,
    statement: TextClause,
    parameters: list[dict],
    *,
    revision: str | None,
    reverse: bool,
) -> None:
    """Apply a fixed UPDATE with its original-value checks in both directions."""
    if revision is None:
        # Raw snapshot conversions in isolated fixtures have no Alembic history.
        connection.execute(statement, parameters)
        return

    if reverse:
        # A matching new value alone does not prove that we wrote it. Keep the
        # snapshot's predicate as well, so later edits are never overwritten.
        revert = sa.text(statement.text + """
            AND id IN (SELECT row_id FROM data_revision_rows WHERE revision = :_revision)
        """).bindparams(_revision=revision)
        connection.execute(revert, parameters)
        connection.execute(rows.delete().where(rows.c.revision == revision))
    elif connection.dialect.name == "postgresql":
        # Capture precisely the rows the database changed, in the same statement.
        # psycopg can still pipeline the entire batch.
        record = sa.text(f"""
            WITH changed AS ({statement.text} RETURNING id)
            INSERT INTO data_revision_rows (revision, row_id)
            SELECT :_revision, id FROM changed
        """).bindparams(_revision=revision)
        connection.execute(record, parameters)
    else:
        # SQLite supports RETURNING but cannot nest a write inside a CTE.
        returning = sa.text(statement.text + " RETURNING id")
        changed = [
            {"revision": revision, "row_id": row_id}
            for params in parameters
            for row_id in connection.execute(returning, params).scalars()
        ]
        if changed:
            connection.execute(rows.insert(), changed)
