"""Role assignments and non-destructive library revisions."""

from alembic import op

revision = "0011"
down_revision = "0010"


def upgrade():
    op.execute("""CREATE TABLE members (
        owner_id TEXT PRIMARY KEY, role TEXT NOT NULL CHECK(role IN ('researcher','admin','super')),
        revision INTEGER NOT NULL DEFAULT 1)""")
    op.execute("""CREATE TABLE role_events (
        actor TEXT NOT NULL, target TEXT NOT NULL, previous TEXT NOT NULL, assigned TEXT NOT NULL,
        revision INTEGER NOT NULL, created TEXT NOT NULL, PRIMARY KEY(target,revision))""")
    for field in [
        "trashed INTEGER NOT NULL DEFAULT 0",
        "revision INTEGER NOT NULL DEFAULT 1",
        "replaces TEXT",
        "base_revision INTEGER",
        "actor_revision INTEGER",
    ]:
        op.execute("ALTER TABLE library ADD COLUMN " + field)
    op.execute(
        "CREATE UNIQUE INDEX replacing ON library(owner_id,replaces) WHERE replaces IS NOT NULL AND state IN ('queued','reading','indexing')"
    )
