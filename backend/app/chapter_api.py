from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Header, Path

from .chapter_store import ChapterStore
from .schemas import (
    Accept,
    Approve,
    ChapterConsent,
    Failure,
    ManualEdit,
    Progress,
    Retry,
    Version,
)
from .services.chapters import authorize, process

Number = Annotated[int, Path(ge=1, le=9)]


def chapter_router(repo, users=None):
    def permission(report, data):
        if repo.internal_text:
            if not (
                report.internal_text
                and report.mode == "real"
                and data.consent
                and not (
                    data.allow_cross_border
                    or data.authorized_hub_chapters
                    or report.workspace_hub
                    or data.local_sources
                    or report.source_ids
                    or getattr(data, "simulate_failure", False)
                )
                and data.revision == report.revision
                and (not isinstance(data, Retry) or data.version is not None)
            ):
                raise Failure("SCOPE", "请确认当前大纲和本机生成范围。", 403)
            return None
        if report.source_ids or data.local_sources:
            if not (
                users
                and report.mode == "real"
                and report.source_ids
                and report.source_ids == data.local_sources
                and data.consent
                and not data.allow_cross_border
                and not data.authorized_hub_chapters
                and data.revision == report.revision
                and not getattr(data, "simulate_failure", False)
                and (not isinstance(data, Retry) or data.version is not None)
            ):
                raise Failure("SCOPE", "请确认本机生成和选定的参考资料。", 409)
            return None
        if users is not None:
            if report.mode != "demo" and not (
                report.workspace_hub
                and report.mode == "real"
                and users[repo.owner].get("outline_provider") == "aihubmix"
                and not users[repo.owner].get("verification")
            ):
                raise Failure("PROVIDER", "此报告不支持工作台正文生成，未外发。", 403)
            if getattr(data, "simulate_failure", False) and not users[repo.owner].get(
                "verification"
            ):
                raise Failure("DEMO_ONLY", "正式工作台不接受模拟参数。", 403)
            if data.revision != report.revision:
                raise Failure("CONFLICT", "大纲版本已变化，请重新核对。", 409)
            if isinstance(data, Retry) and data.version is None:
                raise Failure("VERSION", "请核对当前章节版本。", 409)
        return authorize(report, data, workspace=users is not None)

    router = APIRouter(prefix="/api/v1/reports/{rid}/chapters")

    @router.get("")
    def get(rid: str) -> Progress:
        return ChapterStore(repo, rid).progress()

    @router.get("/{n}/versions")
    def history(rid: str, n: Number) -> list[Version]:
        return ChapterStore(repo, rid).versions(n)

    @router.post("/confirm", status_code=202)
    def confirm(rid: str, data: Approve, tasks: BackgroundTasks) -> Progress:
        store = ChapterStore(repo, rid)
        report = store.ready()
        if data.revision != report.revision:
            raise Failure("CONFLICT", "大纲已变化，请刷新后重新确认。", 409)
        if not data.confirmed:
            raise Failure("CONFIRM", "请先确认当前大纲。", 403)
        if data.simulate_failure and report.mode != "demo":
            raise Failure("DEMO_ONLY", "只有离线演示允许模拟失败。", 403)
        cfg = permission(report, data)
        numbers = store.approve(report, data)
        tasks.add_task(process, store, report, cfg, numbers, data.simulate_failure)
        return store.progress()

    @router.post("/resume", status_code=202)
    def resume(rid: str, data: ChapterConsent, tasks: BackgroundTasks) -> Progress:
        store = ChapterStore(repo, rid)
        report = store.ready()
        cfg = permission(report, data)
        numbers = store.queue(report, data=data)
        tasks.add_task(process, store, report, cfg, numbers)
        return store.progress()

    @router.post("/{n}/retry", status_code=202)
    def retry(rid: str, n: Number, data: Retry, tasks: BackgroundTasks) -> Progress:
        store = ChapterStore(repo, rid)
        report = store.ready()
        cfg = permission(report, data)
        numbers = store.queue(report, n, data)
        tasks.add_task(process, store, report, cfg, numbers)
        return store.progress()

    @router.post("/{n}/accept")
    def accept(rid: str, n: Number, data: Accept) -> Progress:
        store = ChapterStore(repo, rid)
        store.accept(n, data)
        return store.progress()

    if users is not None:

        @router.put("/{n}")
        def edit(
            rid: str,
            n: Number,
            data: ManualEdit,
            idempotency_key: str = Header(pattern=r"^[A-Za-z0-9-]{16,64}$"),
        ) -> Progress:
            store = ChapterStore(repo, rid)
            store.edit(n, data, idempotency_key)
            return store.progress()

    return router
