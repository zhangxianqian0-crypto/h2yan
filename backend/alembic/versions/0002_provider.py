"""Keep the original real/demo constraint and bind each paid task to its provider."""

from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade():
    for table in ("reports", "calls"):
        op.execute(f"""ALTER TABLE {table} ADD COLUMN provider TEXT NOT NULL
            DEFAULT 'bailian' CHECK(provider IN ('bailian','aihubmix'))""")
