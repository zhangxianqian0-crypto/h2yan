import json
from contextvars import ContextVar
from datetime import datetime
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

from alembic import command
from alembic.config import Config
from sqlalchemy import URL, create_engine, text

from .config import ROOT
from .schemas import EditedOutline, Failure, Outline, Report


def now():
    return datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d %H:%M:%S")


# Input is bounded to a short prompt and 2000 chars. Reserve at the full
# first tariff tier (128K input and 4096 output), rounded up to 0.12 RMB.
RESERVE = 120_000
HUB_RESERVE = 200_000
# Budget rate, not a live currency quote. USD per million tokens times 10,000.
HUB_USD_CNY = 8


def estimated_amount(provider, incoming, outgoing):
    if provider == "aihubmix":
        return ((incoming * 1126 + outgoing * 11260) * HUB_USD_CNY + 9999) // 10000
    return (incoming * 8 + 9) // 10 + outgoing * 2


def public_report(row):
    data = dict(row)
    if title := data.pop("local_title", None):
        data["name"] = title
    workspace_hub = data.pop("hub_consent_at", None) is not None
    provider = data.pop("provider")
    data["workspace_hub"] = workspace_hub and provider == "aihubmix"
    if provider == "aihubmix" and not workspace_hub:
        data["mode"] = "aihubmix"
    return data


class Repo:
    def __init__(self, path: Path, owner="local", *, internal_text=False):
        self.internal_text = internal_text
        path.parent.mkdir(exist_ok=True, parents=True)
        self.engine = create_engine(
            URL.create("sqlite", database=str(path)), hide_parameters=True
        )
        self.context = ContextVar("report_owner", default=owner)

    @property
    def owner(self):
        return self.context.get()

    def initialize(self, owners=None):
        with self.engine.begin() as c:
            cfg = Config()
            cfg.set_main_option(
                "script_location", str(ROOT / "alembic").replace("%", "%%")
            )
            cfg.attributes["connection"] = c
            command.upgrade(cfg, "head")
            from .chapter_store import recover

            for owner in [self.owner] if owners is None else owners:
                recover(c, owner)
                c.execute(
                    text(
                        "UPDATE reports SET status='failed',error='INTERRUPTED' WHERE status='running' AND owner_id=:o"
                    ),
                    {"o": owner},
                )
                c.execute(
                    text(
                        "UPDATE calls SET outcome='INTERRUPTED' WHERE outcome='pending' AND owner_id=:o"
                    ),
                    {"o": owner},
                )

    def create(self, data, request_id=None, *, local_title=None):
        if self.internal_text and data.mode != "real":
            raise Failure("SCOPE", "当前工作台仅支持本机生成。", 403)
        if local_title is not None and (self.owner != "local" or data.mode != "demo"):
            raise Failure("LOCAL_ONLY", "自填项目仅支持本机保存。", 403)
        rid = uuid4().hex
        with self.engine.begin() as c:
            if request_id:
                c.exec_driver_sql("BEGIN IMMEDIATE")
                previous = c.exec_driver_sql(
                    "SELECT report_id FROM submissions WHERE owner_id=? AND request_id=?",
                    (self.owner, request_id),
                ).scalar()
                if previous:
                    report = self.get(previous)
                    if (local_title is not None and report.name != local_title) or (
                        report.description,
                        report.mode,
                    ) != (
                        data.description,
                        data.mode,
                    ):
                        raise Failure("CONFLICT", "此报告已创建，请返回列表核对。", 409)
                    return report
                if local_title is None:
                    draft = c.exec_driver_sql(
                        "SELECT description, sample,source_ids FROM drafts WHERE owner_id=? AND request_id=?",
                        (self.owner, request_id),
                    ).first()
                    if not draft or draft[0].strip() != data.description:
                        raise Failure(
                            "STALE", "需求已变更，请返回工作台重新核对。", 409
                        )
                    if data.mode == "aihubmix" and draft[1] is None:
                        raise Failure(
                            "SAMPLE_ONLY", "请从工作台选择内置虚构样例。", 403
                        )
                    # Reuse only the same owner's identical unstarted business draft.
                    # A retry, a different project, or a completed report is never merged.
                    if data.mode == "real" and self.owner != "local":
                        match = c.exec_driver_sql(
                            """SELECT id FROM reports WHERE owner_id=? AND status='draft'
                               AND provider='bailian' AND mode='real' AND description=? AND source_ids=?
                               ORDER BY rowid DESC LIMIT 1""",
                            (self.owner, data.description, draft[2]),
                        ).scalar()
                        if match:
                            c.exec_driver_sql(
                                "INSERT INTO submissions VALUES(?,?,?)",
                                (self.owner, request_id, match),
                            )
                            c.exec_driver_sql(
                                "DELETE FROM drafts WHERE owner_id=? AND request_id=?",
                                (self.owner, request_id),
                            )
                            return self.get(match)
            c.execute(
                text("""INSERT INTO reports(id,owner_id,description,created,mode,status,provider,local_title)
            VALUES (:id,:o,:description,:time,:mode,'draft',:provider,:local_title)"""),
                {
                    "id": rid,
                    "o": self.owner,
                    "time": now(),
                    "local_title": local_title,
                    "description": data.description,
                    "mode": "demo" if data.mode == "demo" else "real",
                    "provider": "aihubmix" if data.mode == "aihubmix" else "bailian",
                },
            )
            if request_id:
                c.exec_driver_sql(
                    "INSERT INTO submissions VALUES(?,?,?)",
                    (self.owner, request_id, rid),
                )
                if local_title is None:
                    if draft[2] != "[]":
                        if data.mode != "real":
                            raise Failure("SOURCE", "关联资料只允许本机处理。", 403)
                        c.exec_driver_sql(
                            "UPDATE reports SET source_ids=? WHERE id=? AND owner_id=?",
                            (draft[2], rid, self.owner),
                        )
                    c.exec_driver_sql(
                        "DELETE FROM drafts WHERE owner_id=? AND request_id=?",
                        (self.owner, request_id),
                    )
        return self.get(rid)

    def get(self, rid):
        with self.engine.connect() as c:
            row = (
                c.execute(
                    text("""SELECT r.*,coalesce((SELECT max(revision) FROM outline_edits
                        WHERE report_id=r.id AND owner_id=r.owner_id),0) AS revision,
                        EXISTS(SELECT 1 FROM approvals WHERE report_id=r.id AND owner_id=r.owner_id) AS outline_locked
                        FROM reports r WHERE id=:id AND owner_id=:o"""),
                    {"id": rid, "o": self.owner},
                )
                .mappings()
                .first()
            )
        if not row:
            raise Failure("NOT_FOUND", "未找到这份报告。", 404)
        data = public_report(row)
        data["internal_text"] = self.internal_text
        data["source_ids"] = json.loads(data["source_ids"])
        if data["result"]:
            schema = EditedOutline if data["revision"] else Outline
            data["result"] = schema.model_validate_json(data["result"])
        return Report.model_validate(data)

    def recent(self, limit=50, offset=0):
        with self.engine.connect() as c:
            rows = (
                c.execute(
                    text("""SELECT r.id,r.local_title,coalesce(nullif(json_extract(r.result,'$.info.name'),'待补充'),'未命名报告') AS name,description,created,mode,status,provider,hub_consent_at,
               EXISTS(SELECT 1 FROM approvals a WHERE a.report_id=r.id AND a.owner_id=r.owner_id) AS outline_locked,
               CASE WHEN stats.done=9 AND r.optimized=1 THEN '已优化' WHEN stats.done=9 THEN '内容已生成'
                    WHEN stats.failed>0 THEN '内容生成中（'||stats.failed||'章失败）'
                    WHEN stats.done IS NOT NULL THEN '内容生成中' END AS writing
               FROM reports r LEFT JOIN
                  (SELECT report_id,sum(state='done') AS done,sum(state='failed') AS failed
                   FROM chapters WHERE owner_id=:o GROUP BY report_id) stats ON stats.report_id=r.id
            WHERE owner_id=:o ORDER BY r.rowid DESC LIMIT :lim OFFSET :off"""),
                    {"o": self.owner, "lim": limit, "off": offset},
                )
                .mappings()
                .all()
            )

        return [public_report(row) for row in rows]

    def update_requirements(self, rid, previous, description):
        with self.engine.begin() as c:
            c.exec_driver_sql("BEGIN IMMEDIATE")
            report = self.get(rid)
            if report.mode != "real" or report.status != "draft":
                raise Failure("CONFLICT", "只能修改待生成报告的项目需求。", 409)
            if report.description == description:
                return report
            if report.description != previous:
                raise Failure(
                    "CONFLICT", "其他页面已修改需求，请保留输入并核对最新版本。", 409
                )
            c.exec_driver_sql(
                "UPDATE reports SET description=? WHERE id=? AND owner_id=? AND status='draft'",
                (description, rid, self.owner),
            )
            return report.model_copy(update={"description": description})

    def claim(
        self, rid, expected_description=None, *, workspace_hub=False, local_sources=None
    ):
        if self.internal_text and (workspace_hub or local_sources):
            raise Failure("SCOPE", "请填写项目描述后再生成。", 403)
        with self.engine.begin() as c:
            n = c.execute(
                text("""UPDATE reports SET status='running', error=NULL,
              provider=CASE WHEN :stamp IS NULL THEN provider ELSE 'aihubmix' END,
              hub_consent_at=coalesce(:stamp,hub_consent_at),local_outline=CASE WHEN :links='[]' THEN 0 ELSE 1 END
              WHERE (:stamp IS NOT NULL OR hub_consent_at IS NULL OR :links!='[]') AND source_ids=:links AND (:stamp IS NULL OR :links='[]')
              AND owner_id=:o AND id=:id AND status IN ('draft','failed')
              AND (:expected IS NULL OR description=:expected)"""),
                {
                    "o": self.owner,
                    "id": rid,
                    "expected": expected_description,
                    "links": json.dumps(local_sources or []),
                    "stamp": now() if workspace_hub else None,
                },
            ).rowcount
            if not n:
                raise Failure("CONFLICT", "任务正在运行或已完成，请刷新查看。", 409)

    def finish(self, rid, result=None, error=None):
        with self.engine.begin() as c:
            c.execute(
                text("""UPDATE reports SET status=:s,result=:r,error=:err
              WHERE id=:id AND owner_id=:o AND status='running'"""),
                {
                    "s": "ready" if result else "failed",
                    "r": result.model_dump_json() if result else None,
                    "err": error,
                    "id": rid,
                    "o": self.owner,
                },
            )

    def check_budget(self, c, rid, reserve):
        args = {"id": rid, "o": self.owner, "month": now()[:7]}
        uncertain = c.execute(
            text("""SELECT 1 FROM calls
            WHERE report_id=:id AND owner_id=:o
            AND (input_tokens IS NULL OR output_tokens IS NULL)
            AND (outcome IN ('INTERRUPTED','INCOMPLETE','TIMEOUT','ok','FORMAT','QUALITY','CHAPTERS','UNGROUNDED')
                OR (chapter_no IS NOT NULL AND EXISTS (
                  SELECT 1 FROM reports WHERE id=:id AND owner_id=:o AND hub_consent_at IS NOT NULL
                )))
            LIMIT 1"""),
            args,
        ).scalar()
        if uncertain:
            raise Failure("UNSETTLED", "上一笔调用用量待核对，已暂停此报告的付费请求。")
        spend, month = c.execute(
            text("""SELECT
          coalesce(sum(CASE WHEN report_id=:id THEN amount ELSE 0 END),0),
          coalesce(sum(CASE WHEN month=:month THEN amount ELSE 0 END),0)
          FROM calls"""),
            args,
        ).one()
        if spend + reserve > 5_000_000 or month + reserve > 100_000_000:
            raise Failure("BUDGET", "预计超出单份或月度预算，已暂停。")

    def reserve(self, rid, model, attempt, chapter_no=None):
        if self.internal_text:
            raise Failure("SCOPE", "当前工作台仅支持本机生成。", 403)
        cid = uuid4().hex
        stamp = now()
        with self.engine.begin() as c:
            c.exec_driver_sql("BEGIN IMMEDIATE")
            args = {"id": rid, "o": self.owner, "month": stamp[:7]}
            args.update(chapter=chapter_no, attempt=attempt)
            provider = c.execute(
                text("""SELECT provider FROM reports WHERE id=:id AND owner_id=:o
            AND mode='real' AND ((:chapter IS NULL AND status='running') OR
            (status='ready' AND EXISTS (SELECT 1 FROM chapters ch WHERE ch.report_id=:id
            AND ch.owner_id=:o AND ch.state='running' AND ch.n=:chapter AND ch.attempt=:attempt+1)))"""),
                args,
            ).scalar()
            if not provider:
                raise Failure("CONFLICT", "任务状态已变化。", 409)
            reserve = HUB_RESERVE if provider == "aihubmix" else RESERVE
            self.check_budget(c, rid, reserve)
            c.execute(
                text("""INSERT INTO calls(id,owner_id,report_id,month,started,model,attempt,amount,outcome,provider,chapter_no)
               VALUES(:cid,:o,:id,:month,:stamp,:model,:attempt,:amount,'pending',:provider,:chapter)"""),
                dict(
                    **args,
                    cid=cid,
                    stamp=stamp,
                    model=model,
                    amount=reserve,
                    provider=provider,
                ),
            )
        return cid

    def settle(self, cid, stats, outcome):
        with self.engine.begin() as c:
            provider, amount = c.execute(
                text(
                    "SELECT provider, amount FROM calls WHERE id=:id AND owner_id=:o AND outcome='pending'"
                ),
                {"id": cid, "o": self.owner},
            ).one()
            if (
                stats.get("input_tokens") is not None
                and stats.get("output_tokens") is not None
            ):
                amount = estimated_amount(
                    provider, stats["input_tokens"], stats["output_tokens"]
                )
            c.execute(
                text("""UPDATE calls SET amount=:amount,outcome=:outcome,request_id=:request_id,
              input_tokens=:input_tokens,output_tokens=:output_tokens,first_ms=:first_ms,total_ms=:total_ms
              WHERE id=:id AND owner_id=:o AND outcome='pending'"""),
                dict(**stats, amount=amount, outcome=outcome, id=cid, o=self.owner),
            )

    def attempts(self, rid):
        with self.engine.connect() as c:
            return (
                c.execute(
                    text("""SELECT * FROM calls WHERE report_id=:id AND owner_id=:o
            ORDER BY rowid"""),
                    {"id": rid, "o": self.owner},
                )
                .mappings()
                .all()
            )
