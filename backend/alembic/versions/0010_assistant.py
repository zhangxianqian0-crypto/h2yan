"""Persist editing decisions and knowledge answers per report."""

from alembic import op

revision = "0010"
down_revision = "0009"


def upgrade():
    op.execute("ALTER TABLE reports ADD COLUMN optimized INTEGER NOT NULL DEFAULT 0")
    op.execute("""CREATE TRIGGER dirty_report AFTER UPDATE OF version ON chapters
        WHEN NEW.version!=OLD.version BEGIN
            UPDATE reports SET optimized=0 WHERE id=NEW.report_id AND owner_id=NEW.owner_id;
        END""")
    op.execute("""CREATE TABLE assistant_jobs (
        id TEXT PRIMARY KEY,owner_id TEXT NOT NULL,report_id TEXT NOT NULL REFERENCES reports(id),
        request_key TEXT NOT NULL,created TEXT NOT NULL,action TEXT NOT NULL,state TEXT NOT NULL,
        payload TEXT NOT NULL,output TEXT,error TEXT,
        UNIQUE(owner_id,report_id,request_key))""")
    op.execute(
        "CREATE INDEX assistant_scope ON assistant_jobs(owner_id,report_id,state)"
    )
