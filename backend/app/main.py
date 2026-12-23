import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Header, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from .assistant import assistant_router
from .chapter_api import chapter_router
from .chapter_store import ChapterStore
from .config import ROOT, settings
from .export_api import export_router
from .library import library_router, restart
from .members import initialize_members, member_router
from .repository import Repo
from .samples import SAMPLES
from .schemas import (
    Create,
    Failure,
    GenerateOutline,
    LocalCreate,
    OutlineEdit,
    Report,
    Summary,
)
from .services.model import generate
from .workspace import COOKIE, digest, identity, workspace_router


def make_app(db=None, *, users=None, proxy_key=None, internal_text=False):
    formal = users is not None
    if formal and (not users or "local" in users or not proxy_key):
        raise ValueError("请配置工作台用户和代理凭据")
    if internal_text and (
        not formal
        or db is None
        or Path(db).name != "internal.db"
        or any(
            u.get("verification") or u.get("outline_provider") for u in users.values()
        )
    ):
        raise ValueError("独立工作台需要隔离账号和独立数据目录")
    repo = Repo(
        db or Path(os.getenv("REPORT_DIR", ROOT.parent / "data")) / "reports.db",
        internal_text=internal_text,
    )

    @asynccontextmanager
    async def lifespan(app):
        repo.initialize(users)
        if formal:
            initialize_members(repo, users)
            restart(repo, users)
        yield
        repo.engine.dispose()

    api = FastAPI(
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        redirect_slashes=False,
    )
    api.state.repo = repo
    if formal:
        api.include_router(workspace_router(repo, users))
        api.include_router(member_router(repo, users))
        if not internal_text:
            api.include_router(library_router(repo))
        api.include_router(assistant_router(repo))
    api.include_router(chapter_router(repo, users))
    api.include_router(export_router(repo))

    @api.middleware("http")
    async def local(request: Request, call_next):
        if request.url.hostname not in ("127.0.0.1", "localhost"):
            return JSONResponse(Failure("HOST", "仅限本机访问。").body(), 403)
        binding = None
        if formal:
            if not secrets.compare_digest(
                request.headers.get("x-proxy-secret", "").encode(), proxy_key.encode()
            ):
                return JSONResponse(Failure("SOURCE", "请从工作台访问。").body(), 403)
            if (request.method, request.url.path) != ("POST", "/api/v1/auth/login"):
                owner = identity(repo, request)
                if owner not in users or (
                    request.url.path != "/api/v1/auth/me"
                    and request.headers.get("x-workspace-view")
                    != digest(request.cookies[COOKIE])[:24]
                ):
                    return JSONResponse(Failure("SESSION", "请重新登录。").body(), 401)
                binding = repo.context.set(owner)
        elif request.method == "POST" and (
            request.headers.get("x-local-ui") != "1"
            or request.headers.get("sec-fetch-site", "same-origin")
            not in ("same-origin", "none")
        ):
            return JSONResponse(
                Failure("FORBIDDEN", "请从工作台操作。").body(), 403
            )
        try:
            response = await call_next(request)
        except Exception:  # noqa: BLE001 - final HTTP boundary, never leak internals
            return JSONResponse(Failure("INTERNAL", "服务暂时不可用。").body(), 500)
        finally:
            if binding is not None:
                repo.context.reset(binding)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @api.exception_handler(Failure)
    async def issue(req, exc):
        return JSONResponse(exc.body(), exc.status)

    @api.exception_handler(RequestValidationError)
    async def invalid(req, exc):
        if "/chapters" in req.url.path:
            return JSONResponse(
                Failure(
                    "INVALID", "请检查章节号、版本、发送确认或每节正文（1–3000 字）。"
                ).body(),
                422,
            )
        if req.url.path.endswith("/outline"):
            return JSONResponse(
                Failure(
                    "INVALID", "保留九章，每章 1–20 个小节，标题须为 1–160 字。"
                ).body(),
                422,
            )
        return JSONResponse(
            Failure(
                "INVALID", "请检查输入、章节号和版本；项目描述为 1–2000 字。"
            ).body(),
            422,
        )

    @api.exception_handler(HTTPException)
    async def http_error(req, exc):
        return JSONResponse(
            Failure("HTTP_ERROR", "路径或请求方法不正确。").body(), exc.status_code
        )

    if not formal:

        @api.post("/api/v1/local-reports", status_code=201)
        def create_local(
            data: LocalCreate,
            idempotency_key: str = Header(pattern=r"^[A-Za-z0-9-]{16,64}$"),
        ) -> Report:
            # The browser cannot select a provider or authorize a model call here.
            return repo.create(
                Create(description=data.description, mode="demo"),
                idempotency_key,
                local_title=data.title(),
            )

        @api.get("/")
        def home():
            return FileResponse(ROOT / "static/index.html")

        api.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")

    @api.post("/api/v1/reports/{rid}/outline")
    def edit_outline(
        rid: str,
        data: OutlineEdit,
        idempotency_key: str = Header(pattern=r"^[A-Za-z0-9-]{16,64}$"),
    ) -> Report:
        return ChapterStore(repo, rid).save_outline(
            data, idempotency_key, workspace=formal
        )

    def verification():
        # Only the isolated verification launchers supply this server-side attribute.
        return formal and users[repo.owner].get("verification") is True

    def workspace_hub():
        return (
            formal
            and not verification()
            and users[repo.owner].get("outline_provider") == "aihubmix"
        )

    def check_mode(mode):
        if formal and mode != "real" and not verification():
            raise Failure("WORKSPACE_MODE", "此记录仅供查阅，请新建正式报告。", 403)

    @api.get("/api/v1/config")
    def config() -> dict[str, bool]:
        if internal_text:
            return {
                "real_available": True,
                "aihubmix_available": False,
                "verification": False,
                "workspace_hub": False,
                "internal_text": True,
            }

        def available(provider):
            try:
                return bool(settings(provider).key.get_secret_value().strip())
            except (ValueError, OSError, KeyError):
                return False

        return {
            "real_available": available("bailian"),
            "aihubmix_available": (not formal or verification() or workspace_hub())
            and available("aihubmix"),
            **(
                {"verification": verification(), "workspace_hub": workspace_hub()}
                if formal
                else {}
            ),
        }

    @api.get("/api/v1/samples")
    def samples() -> list[str]:
        return list(SAMPLES) if not formal or verification() else []

    @api.post("/api/v1/reports", status_code=201)
    def create(
        data: Create,
        idempotency_key: str | None = Header(
            default=None, pattern=r"^[A-Za-z0-9-]{16,64}$"
        ),
    ) -> Report:
        if formal and not idempotency_key:
            raise Failure("KEY", "请从工作台创建报告。", 422)
        check_mode(data.mode)
        if data.mode == "aihubmix" and data.description not in SAMPLES:
            raise Failure("SAMPLE_ONLY", "AIHubMix 仅允许使用内置虚构样例。", 403)
        return repo.create(data, idempotency_key if formal else None)

    @api.get("/api/v1/reports")
    def recent(
        limit: int = Query(50, ge=1, le=50), offset: int = Query(0, ge=0)
    ) -> list[Summary]:
        return repo.recent(limit, offset)

    @api.get("/api/v1/reports/{rid}")
    def get(rid: str) -> Report:
        return repo.get(rid)

    @api.post("/api/v1/reports/{rid}/generate")
    async def run(rid: str, data: GenerateOutline):
        report = repo.get(rid)
        check_mode(report.mode)
        if (
            data.expected_description is not None
            and data.expected_description != report.description
        ):
            raise Failure("CONFLICT", "项目需求已变化，请重新核对后再生成。", 409)
        if internal_text:
            from .services.grounded import outline_stream

            if (
                not data.consent
                or data.allow_cross_border
                or data.authorized_hub_text
                or data.local_sources
                or report.source_ids
                or report.workspace_hub
                or data.expected_description != report.description
            ):
                raise Failure("SCOPE", "请确认本次仅在 Mac 处理当前项目文字。", 403)
            repo.claim(rid, report.description)
            return StreamingResponse(
                outline_stream(repo, report),
                media_type="text/event-stream",
                headers={"X-Accel-Buffering": "no"},
            )
        if report.source_ids or data.local_sources:
            from .services.grounded import outline_stream

            if not (
                formal
                and report.mode == "real"
                and data.consent
                and not data.allow_cross_border
                and not data.authorized_hub_text
                and report.source_ids
                and data.local_sources == report.source_ids
                and data.expected_description == report.description
            ):
                raise Failure("SCOPE", "资料已变化，请重新确认本机处理。", 409)
            repo.claim(rid, report.description, local_sources=report.source_ids)
            return StreamingResponse(
                outline_stream(repo, report),
                media_type="text/event-stream",
                headers={"X-Accel-Buffering": "no"},
            )
        hub_text = workspace_hub() and report.mode == "real"
        if hub_text:
            if not (
                data.authorized_hub_text and data.allow_cross_border and data.consent
            ):
                raise Failure(
                    "CROSS_BORDER",
                    "请确认本次需求允许经 AIHubMix 境外处理并计费。",
                    403,
                )
            if data.expected_description is None:
                raise Failure("CONFLICT", "请重新核对本次发送的项目需求。", 409)
        elif data.authorized_hub_text or (
            report.mode == "real" and data.allow_cross_border
        ):
            raise Failure("PROVIDER", "处理方式已变化，请重新核对。", 403)
        cfg = None
        if report.mode != "demo":
            if report.mode == "aihubmix":
                if report.description not in SAMPLES:
                    raise Failure(
                        "SAMPLE_ONLY", "AIHubMix 仅允许使用内置虚构样例。", 403
                    )
                if not data.allow_cross_border:
                    raise Failure("CROSS_BORDER", "请确认允许虚构样例经境外处理。", 403)
            if not data.consent:
                raise Failure("CONSENT", "请确认脱敏、发送及计费。", 403)
            try:
                cfg = settings(
                    "aihubmix" if hub_text or report.mode == "aihubmix" else "bailian"
                )
            except (ValueError, OSError, KeyError):
                raise Failure("CONFIG", "生成服务暂不可用，请联系管理员。", 503) from None
        if formal and cfg:
            if not cfg.key.get_secret_value().strip():
                raise Failure(
                    "UNAVAILABLE", "项目已保存，生成服务暂不可用。请联系管理员。", 503
                )
            cfg = cfg.model_copy(update={"retries": 0})
        repo.claim(rid, report.description, workspace_hub=hub_text)
        return StreamingResponse(
            generate(
                repo,
                report,
                cfg,
                authorized_text=data.expected_description if hub_text else None,
            ),
            media_type="text/event-stream",
            headers={"X-Accel-Buffering": "no"},
        )

    return api


app = make_app()
