"""Immutable, owner-scoped Word snapshots."""

from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade():
    op.execute("""CREATE TABLE exports (
        id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, report_id TEXT NOT NULL REFERENCES reports(id),
        created TEXT NOT NULL, versions TEXT NOT NULL, filename TEXT NOT NULL, path TEXT NOT NULL UNIQUE,
        status TEXT NOT NULL CHECK(status='ready'), digest TEXT NOT NULL, characters INTEGER NOT NULL)""")
    op.execute("CREATE INDEX exports_report ON exports(owner_id,report_id)")
