"""Read current versions, archive on explicit approval, and owner-check every download."""

import json
import re
from hashlib import sha256
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

from fastapi import APIRouter, Response
from pydantic import Field, PositiveInt
from sqlalchemy import text

from .chapter_store import ChapterStore, conflict
from .repository import now
from .schemas import Body, Failure, LocalBody, Strict
from .services import word

MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class RequestExport(Strict):
    confirmed: bool
    versions: list[PositiveInt] = Field(min_length=9, max_length=9)


class Export(Strict):
    id: str
    created: str
    filename: str
    characters: int
    versions: list[int]


def snapshot(store):
    report = store.ready()
    progress = store.progress()
    if not progress.confirmed or progress.completed != 9 or len(progress.chapters) != 9:
        conflict("九章全部生成成功后才可汇总，请先检查进度。")
    from .library import citations

    refs = citations(store.repo, report.id) if report.source_ids else []
    chapters = []
    for n, (ch, outline) in enumerate(
        zip(progress.chapters, report.result.chapters, strict=True), 1
    ):
        if ch.n != n or ch.version < 1 or len(ch.paragraphs) != len(outline.items):
            conflict("正文与大纲不匹配，请检查章节。")
        validator = LocalBody if report.mode == "demo" or report.revision else Body
        validator(paragraphs=ch.paragraphs)
        chapters.append(
            word.Section(
                n=n,
                title=outline.title,
                version=ch.version,
                items=outline.items,
                paragraphs=ch.paragraphs,
                references={
                    r.section: f"{r.name} · {'第' if r.kind == 'pdf' else '预览第'}{r.page}页"
                    for r in refs
                    if r.n == n and r.version == ch.version
                },
            )
        )
    label = {"demo": "离线演示", "aihubmix": "虚构样例", "real": "待审核"}[report.mode]
    return word.FullText(
        linked=bool(report.source_ids),
        report_title=report.name
        if report.mode == "demo" and report.name != "未命名报告"
        else "",
        info=report.result.info,
        chapters=chapters,
        label=label + "初稿",
        characters=sum(len(p) for ch in chapters for p in ch.paragraphs),
    )


def archive(store, request):
    if not request.confirmed:
        raise Failure("CONFIRM", "请先确认导出当前版本。", 403)
    data = snapshot(store)
    if request.versions != [ch.version for ch in data.chapters]:
        conflict("章节版本已更新，请刷新后核对。")
    eid = uuid4().hex
    name = (
        re.sub(r"[^\w\u4e00-\u9fff-]+", "_", data.report_title or data.info.name).strip(
            "_-"
        )[:40]
        or "项目"
    )
    prefix = name if data.report_title else f"{name}-可行性研究报告"
    filename = f"{prefix}-{data.label}-{eid[:8]}.docx"
    meta = Export(
        id=eid,
        created=now(),
        filename=filename,
        characters=data.characters,
        versions=request.versions,
    )
    path = folder(store) / f"{eid}.docx"
    created = False
    report = store.ready()
    try:
        payload = word.render(data)
        path.parent.mkdir(exist_ok=True, mode=0o700)
        if path.parent.is_symlink():
            raise OSError
        with store.write() as c:
            store.check_snapshot(c, report)
            current = list(
                c.execute(
                    text("""SELECT version FROM chapters WHERE owner_id=:o
                AND report_id=:r AND state='done' ORDER BY n"""),
                    store.params,
                ).scalars()
            )
            if current != request.versions:
                conflict("章节已变化，请刷新并重新确认导出。")
            with path.open("xb") as f:
                created = True
                path.chmod(0o600)
                f.write(payload)
            c.execute(
                text("""INSERT INTO exports(id,owner_id,report_id,created,versions,filename,path,status,digest,characters)
                VALUES(:id,:o,:r,:created,:versions,:filename,:path,'ready',:digest,:characters)"""),
                {
                    **store.params,
                    **meta.model_dump(),
                    "versions": json.dumps(meta.versions),
                    "path": path.name,
                    "digest": sha256(payload).hexdigest(),
                },
            )
            store.event(
                c,
                "report_export",
                action=json.dumps(
                    {"format": "docx", "characters": meta.characters, "id": eid}
                ),
            )
        return meta
    except Exception as exc:
        if created:
            path.unlink(missing_ok=True)
        if isinstance(exc, Failure):
            raise
        raise Failure("EXPORT", "导出失败，请检查正文及本机存储后重试。", 500) from None


def folder(store):
    return Path(store.repo.engine.url.database).parent / "exports"


def download(store, eid):
    with store.repo.engine.connect() as c:
        row = c.execute(
            text("""SELECT path,filename,digest FROM exports WHERE owner_id=:o
            AND report_id=:r AND id=:id AND status='ready'"""),
            {**store.params, "id": eid},
        ).first()
    if not row or not re.fullmatch(r"[0-9a-f]{32}", eid) or row.path != eid + ".docx":
        raise Failure("NOT_FOUND", "未找到该文件。", 404)
    path = folder(store) / row.path
    try:
        if path.is_symlink() or path.parent.is_symlink():
            raise OSError
        payload = path.read_bytes()
    except OSError:
        raise Failure("MISSING", "文件不可用，请重新导出。", 410) from None
    if sha256(payload).hexdigest() != row.digest:
        raise Failure("DAMAGED", "文件校验失败，请重新导出。", 410)
    return Response(
        payload,
        media_type=MIME,
        headers={
            "Content-Disposition": "attachment; filename*=UTF-8''"
            + quote(row.filename, safe="")
        },
    )


def export_router(repo):
    router = APIRouter(prefix="/api/v1/reports/{rid}")

    @router.get("/fulltext")
    def fulltext(rid: str) -> word.FullText:
        return snapshot(ChapterStore(repo, rid))

    @router.post("/exports", status_code=201)
    def create(rid: str, request: RequestExport) -> Export:
        return archive(ChapterStore(repo, rid), request)

    @router.get("/exports")
    def history(rid: str) -> list[Export]:
        store = ChapterStore(repo, rid)
        repo.get(rid)
        with repo.engine.connect() as c:
            rows = c.execute(
                text("""SELECT id,created,filename,characters,versions FROM exports
                WHERE owner_id=:o AND report_id=:r AND status='ready' ORDER BY rowid DESC"""),
                store.params,
            )
            return [
                Export(**{**r, "versions": json.loads(r["versions"])})
                for r in rows.mappings()
            ]

    @router.get(
        "/exports/{eid}",
        response_class=Response,
        responses={200: {"content": {MIME: {}}}},
    )
    def get_export(rid: str, eid: str) -> Response:
        return download(ChapterStore(repo, rid), eid)

    return router
