"""Per-user workspace. Existing local rows keep their original owner."""

from alembic import op

revision = "0005"
down_revision = "0004"


def upgrade():
    op.execute("""CREATE TABLE sessions (
        digest TEXT PRIMARY KEY, owner_id TEXT NOT NULL, expires INTEGER NOT NULL)""")
    op.execute(
        """CREATE TABLE login_failures (source TEXT NOT NULL, stamp INTEGER NOT NULL)"""
    )
    op.execute("""CREATE TABLE drafts (owner_id TEXT PRIMARY KEY, description TEXT NOT NULL,
        sample INTEGER, request_id TEXT NOT NULL)""")
    op.execute("""CREATE TABLE submissions (owner_id TEXT NOT NULL, request_id TEXT NOT NULL,
        report_id TEXT NOT NULL REFERENCES reports(id), PRIMARY KEY (owner_id,request_id))""")
