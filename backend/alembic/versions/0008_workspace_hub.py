"""Distinguish authorized workspace outlines from isolated verification samples."""

from alembic import op

revision = "0008"
down_revision = "0007"


def upgrade():
    op.execute("""ALTER TABLE reports ADD COLUMN hub_consent_at TEXT
        CHECK(hub_consent_at IS NULL OR (mode='real' AND provider='aihubmix'))""")
