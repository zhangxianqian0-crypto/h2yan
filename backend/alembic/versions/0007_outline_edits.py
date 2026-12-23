"""Version local outline changes without changing the source model report."""

from alembic import op

revision = "0007"
down_revision = "0006"


def upgrade():
    op.execute("""CREATE TABLE outline_edits(
        report_id TEXT NOT NULL REFERENCES reports(id),
        owner_id TEXT NOT NULL,
        revision INTEGER NOT NULL,
        source_id TEXT NOT NULL REFERENCES reports(id),
        request_id TEXT NOT NULL,
        previous_outline TEXT NOT NULL,
        created TEXT NOT NULL,
        PRIMARY KEY(report_id, revision), UNIQUE(owner_id,request_id))""")
