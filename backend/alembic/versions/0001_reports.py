"""Local outline tasks and per-attempt expenditure in millionths of RMB."""

from alembic import op

revision = "0001"
down_revision = None


def upgrade():
    op.execute("""CREATE TABLE reports(
    id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, description TEXT NOT NULL,
    created TEXT NOT NULL, mode TEXT NOT NULL CHECK(mode IN ('demo','real')),
    status TEXT NOT NULL CHECK(status IN ('draft','running','ready','failed')),
    result TEXT, error TEXT)""")
    op.execute("""CREATE TABLE calls(
    id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, report_id TEXT NOT NULL REFERENCES reports(id),
    month TEXT NOT NULL, started TEXT NOT NULL, model TEXT NOT NULL, attempt INTEGER NOT NULL,
    amount INTEGER NOT NULL, outcome TEXT NOT NULL, request_id TEXT,
    input_tokens INTEGER, output_tokens INTEGER, first_ms INTEGER, total_ms INTEGER)""")
    op.execute("CREATE INDEX calls_report ON calls(report_id)")
    op.execute("CREATE INDEX calls_month ON calls(month)")
