"""Add the confirmed snapshot, chapter work queue and immutable version history."""

from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade():
    op.execute("ALTER TABLE calls ADD COLUMN chapter_no INTEGER")
    op.execute("""CREATE TABLE approvals (
        report_id TEXT PRIMARY KEY REFERENCES reports(id),owner_id TEXT NOT NULL,
        confirmed TEXT NOT NULL,outline TEXT NOT NULL,mode TEXT NOT NULL)""")
    op.execute("""CREATE TABLE chapters (
        report_id TEXT NOT NULL REFERENCES approvals(report_id),owner_id TEXT NOT NULL,
        n INTEGER NOT NULL CHECK(n BETWEEN 1 AND 9),
        state TEXT NOT NULL CHECK(state IN ('queued','running','done','failed')),
        attempt INTEGER NOT NULL DEFAULT 0,version INTEGER NOT NULL DEFAULT 0,
        accepted INTEGER,error TEXT, PRIMARY KEY(report_id,n))""")
    op.execute("""CREATE TABLE chapter_versions (
        report_id TEXT NOT NULL, owner_id TEXT NOT NULL,n INTEGER NOT NULL,
        version INTEGER NOT NULL, paragraphs TEXT NOT NULL,created TEXT NOT NULL,
        PRIMARY KEY(report_id,n,version),FOREIGN KEY(report_id,n) REFERENCES chapters(report_id,n))""")
    op.execute("""CREATE TABLE chapter_events (
        report_id TEXT NOT NULL, owner_id TEXT NOT NULL,n INTEGER,
        version INTEGER,event TEXT NOT NULL,action TEXT,created TEXT NOT NULL)""")
