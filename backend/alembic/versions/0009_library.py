"""Owner-scoped library, immutable document links in confirmed reports, local usage."""

from alembic import op

revision = "0009"
down_revision = "0008"


def upgrade():
    op.execute("ALTER TABLE drafts ADD COLUMN source_ids TEXT NOT NULL DEFAULT '[]'")
    op.execute("ALTER TABLE reports ADD COLUMN source_ids TEXT NOT NULL DEFAULT '[]'")
    op.execute(
        "ALTER TABLE reports ADD COLUMN local_outline INTEGER NOT NULL DEFAULT 0"
    )
    op.execute("""CREATE TABLE library(
        id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, name TEXT NOT NULL, kind TEXT NOT NULL,
        created TEXT NOT NULL, size INTEGER NOT NULL, digest TEXT NOT NULL,
        state TEXT NOT NULL, pages INTEGER NOT NULL DEFAULT 0, error TEXT,
        UNIQUE(owner_id,digest))""")
    op.execute("""CREATE TABLE passages(
        id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, doc TEXT NOT NULL,
        page INTEGER NOT NULL, passage TEXT NOT NULL, page_text TEXT NOT NULL)""")
    op.execute("CREATE INDEX passage_doc ON passages(owner_id,doc)")
    op.execute("""CREATE TABLE citations(
        report_id TEXT NOT NULL, owner_id TEXT NOT NULL, n INTEGER NOT NULL,
        version INTEGER NOT NULL, section INTEGER NOT NULL, passage_id TEXT NOT NULL,
        PRIMARY KEY(report_id,owner_id,n,version,section))""")
    op.execute("""CREATE TABLE local_runs(
        id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, subject TEXT NOT NULL,
        started TEXT NOT NULL, model TEXT NOT NULL, task TEXT NOT NULL, outcome TEXT NOT NULL,
        input_tokens INTEGER, output_tokens INTEGER, first_ms INTEGER, total_ms INTEGER)""")
