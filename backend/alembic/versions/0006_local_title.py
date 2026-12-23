"""Optional local display name, independent of project information."""

from alembic import op

revision = "0006"
down_revision = "0005"


def upgrade():
    op.execute("ALTER TABLE reports ADD COLUMN local_title TEXT")
