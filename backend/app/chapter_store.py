"""All transitions apply to a single owner, report and expected attempt/version."""

import json
from contextlib import contextmanager, nullcontext
from uuid import uuid4

from sqlalchemy import text

from .repository import HUB_RESERVE, now
from .schemas import EditedOutline, Failure, Progress, Version, WorkItem


def recover(c, owner):
    c.execute(
        text("""UPDATE chapters SET error=CASE WHEN state='queued' THEN 'NOT_STARTED' ELSE 'INTERRUPTED' END,
        state='failed' WHERE owner_id=:owner AND state IN ('running','queued')"""),
        {"owner": owner},
    )


def conflict(message="状态已变化，请刷新后重试。"):
    raise Failure("CONFLICT", message, 409)


class ChapterStore:
    def __init__(self, repo, rid):
        self.repo = repo
        self.rid = rid
        self.params = {"r": rid, "o": repo.owner}

    @contextmanager
    def write(self):
        with self.repo.engine.begin() as c:
            c.exec_driver_sql("BEGIN IMMEDIATE")
            yield c

    def event(self, c, event, n=None, v=None, action=None):
        c.execute(
            text("""INSERT INTO chapter_events(report_id,owner_id,n,version,event,action,created)
             VALUES(:r,:o,:n,:v,:e,:a,:stamp)"""),
            {**self.params, "n": n, "v": v, "e": event, "a": action, "stamp": now()},
        )

    def ready(self):
        report = self.repo.get(self.rid)
        if report.status != "ready" or report.result is None:
            conflict("请先生成符合要求的九章大纲。")
        return report

    def check_snapshot(self, c, report):
        snapshot = c.execute(
            text(
                "SELECT outline,mode FROM approvals WHERE report_id=:r AND owner_id=:o"
            ),
            self.params,
        ).first()
        if (
            not snapshot
            or snapshot.outline != report.result.model_dump_json()
            or snapshot.mode != report.mode
        ):
            conflict("未确认大纲或确认内容已变化。")

    def save_outline(self, edit, request_id, *, workspace=False):
        # Serialize with approval. The workspace revisions preserve every previous
        # snapshot. The legacy trial keeps its copy-on-edit policy for model reports.
        with self.write() as c:
            source = self.ready()
            if workspace and source.mode == "aihubmix":
                raise Failure("READ_ONLY", "示例报告仅供查阅。", 403)
            outline = EditedOutline(info=source.result.info, chapters=edit.chapters)
            if len({ch.title for ch in outline.chapters}) != 9:
                raise Failure("DUPLICATE", "章名不能重复，请修改后保存。", 422)
            for n, ch in enumerate(outline.chapters, 1):
                if len(set(ch.items)) != len(ch.items):
                    raise Failure("DUPLICATE", f"第 {n} 章的小节标题重复。", 422)
            previous = c.exec_driver_sql(
                "SELECT report_id,source_id,revision FROM outline_edits WHERE owner_id=? AND request_id=?",
                (self.repo.owner, request_id),
            ).first()
            if previous:
                saved = self.repo.get(previous.report_id)
                if (
                    previous.source_id == source.id
                    and edit.revision + 1 == previous.revision
                    and saved.revision == previous.revision
                    and saved.result.model_dump() == outline.model_dump()
                ):
                    return saved
                conflict("此次保存已处理，请刷新核对。")
            if source.revision != edit.revision:
                conflict("大纲已在其他页面修改。请保留你的修改，刷新后核对。")
            if c.execute(
                text("SELECT 1 FROM approvals WHERE report_id=:r"), self.params
            ).scalar():
                conflict("大纲已确认，不能改动已用于正文的版本。")
            if source.result.model_dump() == outline.model_dump():
                return source
            target = source.id
            if not workspace and source.mode != "demo":
                target = uuid4().hex
                title = source.result.info.name
                if title == "待补充":
                    title = "未命名报告"
                c.exec_driver_sql(
                    """INSERT INTO reports(id,owner_id,description,created,mode,status,local_title,result)
                    VALUES (?,?,?,?,'demo','ready',?,?)""",
                    (
                        target,
                        self.repo.owner,
                        source.description,
                        now(),
                        title + " · 本机修订",
                        outline.model_dump_json(),
                    ),
                )
            else:
                changed = c.exec_driver_sql(
                    """UPDATE reports SET result=?
                    WHERE id=? AND owner_id=? AND mode=? AND status='ready'""",
                    (
                        outline.model_dump_json(),
                        source.id,
                        self.repo.owner,
                        source.mode,
                    ),
                ).rowcount
                if changed != 1:
                    conflict()
            c.exec_driver_sql(
                """INSERT INTO outline_edits
                (report_id,owner_id,revision,source_id,request_id,previous_outline,created)
                VALUES(?,?,?,?,?,?,?)""",
                (
                    target,
                    self.repo.owner,
                    source.revision + 1,
                    source.id,
                    request_id,
                    source.result.model_dump_json(),
                    now(),
                ),
            )
            if target == source.id:
                return source.model_copy(
                    update={"revision": source.revision + 1, "result": outline}
                )
        return self.repo.get(target)

    def confirm_scope(self, c, report, authorization, nums):
        if self.repo.internal_text:
            if (
                not authorization
                or not authorization.consent
                or authorization.expected_count != len(nums)
                or authorization.revision != report.revision
            ):
                conflict("生成范围已变化，请重新确认。")
            self.event(
                c, "internal_text_consent", v=report.revision, action=json.dumps(nums)
            )
            return
        if report.source_ids:
            if (
                not authorization
                or authorization.expected_count != len(nums)
                or authorization.local_sources != report.source_ids
            ):
                conflict("资料或章节范围有变化，请重新确认。")
            self.event(
                c, "local_sources_consent", v=report.revision, action=json.dumps(nums)
            )
            return
        if not report.workspace_hub:
            return
        if not authorization or not (
            authorization.consent
            and authorization.allow_cross_border
            and authorization.authorized_hub_chapters
        ):
            raise Failure("CONSENT", "请确认正文外发和费用。", 403)
        if (
            authorization.expected_count != len(nums)
            or authorization.revision != report.revision
        ):
            conflict("生成范围已变化，请刷新并重新确认。")
        self.repo.check_budget(c, report.id, len(nums) * HUB_RESERVE)
        self.event(
            c,
            "hub_chapter_consent",
            v=report.revision,
            action=json.dumps({"chapters": nums, "reserve": len(nums) * HUB_RESERVE}),
        )

    def approve(self, report, authorization=None):
        with self.write() as c:
            latest = self.ready()
            if (
                latest.revision != report.revision
                or latest.source_ids != report.source_ids
            ):
                conflict("大纲已变化，请刷新后重新确认。")
            if c.execute(
                text("SELECT 1 FROM approvals WHERE report_id=:r"), self.params
            ).scalar():
                conflict("已确认该大纲，请查看生成进度。")
            self.confirm_scope(c, report, authorization, list(range(1, 10)))
            c.execute(
                text("""INSERT INTO approvals VALUES(:r,:o,:stamp,:outline,:mode)"""),
                {
                    **self.params,
                    "stamp": now(),
                    "outline": report.result.model_dump_json(),
                    "mode": report.mode,
                },
            )
            c.execute(
                text("""INSERT INTO chapters(report_id,owner_id,n,state)
                  VALUES(:r,:o,:n,'queued')"""),
                [{**self.params, "n": n} for n in range(1, 10)],
            )
            self.event(c, "outline_confirm")
        return list(range(1, 10))

    def queue(self, report, n=None, data=None):
        with self.write() as c:
            self.check_snapshot(c, report)
            if c.execute(
                text("""SELECT 1 FROM chapters WHERE report_id=:r AND owner_id=:o
               AND state IN ('queued','running') LIMIT 1"""),
                self.params,
            ).scalar():
                conflict("请等待本轮结束再操作。")
            if n is None:
                nums = list(
                    c.execute(
                        text("""SELECT n FROM chapters WHERE report_id=:r AND owner_id=:o
                      AND state='failed' AND error='NOT_STARTED' ORDER BY n"""),
                        self.params,
                    ).scalars()
                )
                if not nums:
                    conflict("没有尚未开始的章节。")
            else:
                row = c.execute(
                    text(
                        """SELECT * FROM chapters WHERE report_id=:r AND owner_id=:o AND n=:n"""
                    ),
                    {**self.params, "n": n},
                ).first()
                if not row or row.attempt != data.attempt or row.error == "NOT_STARTED":
                    conflict()
                if data.version is not None and data.version != row.version:
                    conflict("章节版本已变化，请刷新后重新确认。")
                if row.version and not data.rewrite:
                    raise Failure("REWRITE", "请先确认重写当前版本。", 403)
                nums = [n]
                self.event(c, "chapter_regenerate", n, row.version)
            self.confirm_scope(c, report, data, nums)
            c.execute(
                text("""UPDATE chapters SET state='queued',error=NULL WHERE report_id=:r
                AND owner_id=:o AND n=:n"""),
                [{**self.params, "n": i} for i in nums],
            )
            return nums

    def begin(self, report, n):
        with self.write() as c:
            self.check_snapshot(c, report)
            args = {**self.params, "n": n}
            attempt = c.execute(
                text("""UPDATE chapters SET state='running',attempt=attempt+1
                WHERE report_id=:r AND owner_id=:o AND n=:n AND state='queued' RETURNING attempt"""),
                args,
            ).scalar()
            if not attempt:
                conflict()
            self.event(c, "chapter_generate", n, action=str(attempt))
            done = c.execute(
                text("""SELECT n FROM chapters WHERE report_id=:r AND owner_id=:o
                AND n!=:n AND version>0 ORDER BY n"""),
                args,
            ).scalars()
            return attempt, [report.result.chapters[i - 1].title for i in done]

    def finish(self, n, attempt, body=None, error=None, refs=None):
        with self.write() as c:
            args = {**self.params, "n": n, "a": attempt}
            if error:
                result = c.execute(
                    text("""UPDATE chapters SET state='failed',error=:err WHERE report_id=:r
                   AND owner_id=:o AND n=:n AND attempt=:a AND state='running'"""),
                    {**args, "err": error},
                )
                if result.rowcount:
                    self.event(c, "chapter_failed", n, action=error)
                return
            v = c.execute(
                text("""UPDATE chapters SET state='done',error=NULL,version=version+1,accepted=NULL
                WHERE report_id=:r AND owner_id=:o AND n=:n AND attempt=:a AND state='running' RETURNING version"""),
                args,
            ).scalar()
            if not v:
                conflict()
            c.execute(
                text(
                    """INSERT INTO chapter_versions VALUES(:r,:o,:n,:v,:body,:created)"""
                ),
                {
                    **args,
                    "v": v,
                    "body": json.dumps(body.paragraphs, ensure_ascii=False),
                    "created": now(),
                },
            )
            for section, pid in (refs or {}).items():
                c.exec_driver_sql(
                    "INSERT INTO citations VALUES(?,?,?,?,?,?)",
                    (self.rid, self.repo.owner, n, v, section, pid),
                )
            self.event(c, "chapter_complete", n, v)

    def edit(self, n, data, key, *, connection=None):
        report = self.ready()
        if report.mode == "aihubmix":
            raise Failure("READ_ONLY", "示例报告仅供查阅。", 403)
        if len(data.paragraphs) != len(report.result.chapters[n - 1].items) or any(
            any(
                (ord(char) < 32 and char not in "\r\n\t") or char in "\ufffe\uffff"
                for char in paragraph
            )
            for paragraph in data.paragraphs
        ):
            raise Failure("FORMAT", "请按大纲逐节填写有效正文。", 422)
        body = json.dumps(data.paragraphs, ensure_ascii=False)
        args = {
            **self.params,
            "n": n,
            "base": data.version,
            "v": data.version + 1,
            "key": key,
            "body": body,
            "time": now(),
        }
        with self.write() if connection is None else nullcontext(connection) as c:
            self.check_snapshot(c, report)
            prior = c.execute(
                text("""SELECT e.n,e.version,v.paragraphs FROM chapter_events e
                JOIN chapter_versions v USING(report_id,owner_id,n,version)
                WHERE e.report_id=:r AND e.owner_id=:o AND e.event='chapter_edit' AND e.action=:key"""),
                args,
            ).first()
            if prior:
                if (prior.n, prior.version, prior.paragraphs) == (
                    n,
                    data.version + 1,
                    body,
                ):
                    return
                conflict("保存请求已处理，请核对当前版本。")
            changed = c.execute(
                text("""UPDATE chapters SET version=:v,accepted=NULL,state='done',error=NULL
                WHERE report_id=:r AND owner_id=:o AND n=:n AND version=:base AND state IN ('done','failed')"""),
                args,
            ).rowcount
            if not changed:
                conflict("章节正在生成或已被修改。请保留输入并核对最新版本。")
            c.execute(
                text("""INSERT INTO chapter_versions(report_id,owner_id,n,version,paragraphs,created)
                VALUES(:r,:o,:n,:v,:body,:time)"""),
                args,
            )
            if report.source_ids:
                original = c.exec_driver_sql(
                    "SELECT paragraphs FROM chapter_versions WHERE report_id=? AND owner_id=? AND n=? AND version=?",
                    (self.rid, self.repo.owner, n, data.version),
                ).scalar_one()
                for i, (a, b) in enumerate(
                    zip(json.loads(original), data.paragraphs, strict=True), 1
                ):
                    if a == b:
                        c.exec_driver_sql(
                            """INSERT INTO citations SELECT report_id,owner_id,n,version+1,section,passage_id FROM citations
                        WHERE report_id=? AND owner_id=? AND n=? AND version=? AND section=?""",
                            (self.rid, self.repo.owner, n, data.version, i),
                        )
            self.event(c, "chapter_edit", n, data.version + 1, key)

    def accept(self, n, data):
        self.ready()
        with self.write() as c:
            args = {**self.params, "n": n, "v": data.version}
            row = c.execute(
                text("""SELECT accepted,state FROM chapters WHERE report_id=:r AND owner_id=:o
                AND n=:n AND version=:v"""),
                args,
            ).first()
            if not row or row.state not in ("done", "failed"):
                conflict("请确认当前有效版本。")
            if (
                data.action == "next"
                and c.execute(
                    text("""SELECT 1 FROM chapter_events WHERE
                report_id=:r AND owner_id=:o AND n=:n AND version=:v AND event='chapter_edit'"""),
                    args,
                ).scalar()
            ):
                conflict("手动修改后请明确点击确认采纳。")
            if row.accepted != data.version:
                c.execute(
                    text(
                        """UPDATE chapters SET accepted=:v WHERE report_id=:r AND owner_id=:o AND n=:n"""
                    ),
                    args,
                )
                self.event(c, "chapter_confirm", n, data.version, data.action)

    def versions(self, n):
        self.ready()
        with self.repo.engine.connect() as c:
            rows = c.execute(
                text("""SELECT version,created,paragraphs,EXISTS(SELECT 1 FROM chapter_events e WHERE
                e.report_id=:r AND e.owner_id=:o AND e.n=:n AND e.version=v.version AND e.event='chapter_edit') AS edited
                FROM chapter_versions v WHERE report_id=:r
                AND owner_id=:o AND n=:n ORDER BY version DESC"""),
                {**self.params, "n": n},
            )
            return [
                Version(
                    edited=bool(r.edited),
                    version=r.version,
                    created=r.created,
                    paragraphs=json.loads(r.paragraphs),
                )
                for r in rows
            ]

    def progress(self):
        report = self.ready()
        with self.repo.engine.connect() as c:
            rows = c.execute(
                text("""SELECT a.confirmed,ch.*,v.paragraphs,EXISTS(SELECT 1 FROM chapter_events e WHERE
               e.report_id=:r AND e.owner_id=:o AND e.n=ch.n AND e.version=ch.version AND e.event='chapter_edit') AS edited FROM chapters ch
               JOIN approvals a USING(report_id,owner_id)
               LEFT JOIN chapter_versions v USING(report_id,owner_id,n,version)
               WHERE ch.report_id=:r AND ch.owner_id=:o ORDER BY ch.n"""),
                self.params,
            ).all()
        items = [
            WorkItem(
                n=r.n,
                title=report.result.chapters[r.n - 1].title,
                edited=bool(r.edited),
                state=r.state,
                attempt=r.attempt,
                version=r.version,
                accepted=r.accepted == r.version,
                error=r.error,
                paragraphs=json.loads(r.paragraphs) if r.paragraphs else [],
            )
            for r in rows
        ]
        adopted = sum(i.accepted for i in items)
        completed = sum(i.state == "done" for i in items)
        return Progress(
            confirmed=rows[0].confirmed if rows else None,
            state="unconfirmed"
            if not rows
            else ("complete" if completed == 9 else "generating"),
            completed=completed,
            failed=sum(i.state == "failed" for i in items),
            adopted=adopted,
            rate=round(adopted / 9, 4) if completed == 9 else None,
            chapters=items,
        )
