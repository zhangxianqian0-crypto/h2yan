"""Server-only identities. Only the local proxy may reach the workspace."""

import hashlib
import json
import secrets
import time
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from .members import membership
from .samples import SAMPLES
from .schemas import Failure, Report, Strict

COOKIE = "h2_session"
TTL = 12 * 3600


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def identity(repo, request):
    with repo.engine.connect() as c:
        return c.execute(
            text("SELECT owner_id FROM sessions WHERE digest=:key AND expires>:t"),
            {"key": digest(request.cookies.get(COOKIE, "")), "t": int(time.time())},
        ).scalar()


class Login(Strict):
    internal_consent: bool = False
    code: str = Field(min_length=1, max_length=160)


class Draft(BaseModel):
    source_ids: list[str] = Field(default_factory=list)
    model_config = ConfigDict(extra="forbid", strict=True)
    description: str = Field(max_length=2000)
    sample: int | None = Field(default=None, ge=0, lt=len(SAMPLES))
    request_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9-]{16,64}$")]


class DraftSave(Draft):
    previous_sources: list[str] = Field(default_factory=list)
    previous_description: str | None = Field(default=None, max_length=2000)


class Requirements(Strict):
    previous_description: str = Field(min_length=1, max_length=2000)
    description: str = Field(min_length=1, max_length=2000)


def workspace_router(repo, users):
    router = APIRouter(prefix="/api/v1")

    @router.post("/auth/login")
    def login(data: Login, request: Request, response: Response):
        if data.internal_consent != repo.internal_text:
            raise Failure("SCOPE", "请确认只输入公开或获授权脱敏的项目资料。", 403)
        stamp = int(time.time())
        window, maximum = (900, 5) if repo.internal_text else (60, 8)
        source = request.headers.get("x-client-ip", "local")
        candidate = digest(data.code)
        owner = next(
            (
                k
                for k, v in users.items()
                if secrets.compare_digest(candidate, v["digest"])
            ),
            None,
        )
        with repo.engine.begin() as c:
            c.exec_driver_sql("BEGIN IMMEDIATE")
            c.exec_driver_sql(
                "DELETE FROM login_failures WHERE stamp<=?", (stamp - window,)
            )
            c.exec_driver_sql("DELETE FROM sessions WHERE expires<=?", (stamp,))
            if (
                c.exec_driver_sql(
                    "SELECT count(*) FROM login_failures WHERE source=?", (source,)
                ).scalar()
                >= maximum
            ):
                if repo.internal_text:
                    raise Failure("RATE", "尝试过多，请十五分钟后再登录。", 429)
                raise Failure("RATE", "尝试过多，请一分钟后再登录。", 429)
            if owner is None:
                c.exec_driver_sql(
                    "INSERT INTO login_failures VALUES(?,?)", (source, stamp)
                )
            else:
                if repo.internal_text:
                    c.exec_driver_sql(
                        "DELETE FROM login_failures WHERE source=?", (source,)
                    )
                role = membership(c, owner).role
                token = secrets.token_urlsafe(32)
                c.exec_driver_sql(
                    "DELETE FROM sessions WHERE digest=?",
                    (digest(request.cookies.get(COOKIE, "")),),
                )
                c.exec_driver_sql(
                    "INSERT INTO sessions VALUES(?,?,?)",
                    (digest(token), owner, stamp + TTL),
                )
        if owner is None:
            raise Failure("LOGIN", "邀请码无效，请核对后重试。", 401)
        response.set_cookie(
            COOKIE,
            token,
            max_age=TTL,
            httponly=True,
            samesite="strict",
            secure=request.headers.get("x-forwarded-proto") == "https",
            path="/",
        )
        return {"name": users[owner]["name"], "role": role, "view": digest(token)[:24]}

    @router.get("/auth/me")
    def me(request: Request):
        with repo.engine.connect() as c:
            role = membership(c, repo.owner).role
        return {
            "role": role,
            "name": users[repo.owner]["name"],
            "view": digest(request.cookies[COOKIE])[:24],
        }

    @router.post("/auth/logout")
    def logout(request: Request, response: Response):
        with repo.engine.begin() as c:
            c.exec_driver_sql(
                "DELETE FROM sessions WHERE digest=?",
                (digest(request.cookies[COOKIE]),),
            )
        response.delete_cookie(COOKIE, path="/", httponly=True, samesite="strict")
        return {"ok": True}

    @router.put("/reports/{rid}/requirements")
    def update_requirements(rid: str, data: Requirements) -> Report:
        return repo.update_requirements(
            rid, data.previous_description, data.description
        )

    @router.get("/draft")
    def get_draft() -> Draft:
        with repo.engine.connect() as c:
            row = (
                c.exec_driver_sql(
                    "SELECT description,sample,request_id,source_ids FROM drafts WHERE owner_id=?",
                    (repo.owner,),
                )
                .mappings()
                .first()
            )
        return (
            Draft(**{**row, "source_ids": json.loads(row["source_ids"])})
            if row
            else Draft(description="", request_id=uuid4().hex)
        )

    @router.put("/draft", response_model_exclude_unset=True)
    def save(data: DraftSave) -> Draft:
        if repo.internal_text and (
            data.sample is not None or data.source_ids or data.previous_sources
        ):
            raise Failure("SCOPE", "请直接填写项目描述，暂不支持上传附件。", 403)
        if data.sample is not None and data.description != SAMPLES[data.sample]:
            raise Failure("SAMPLE_ONLY", "需求已修改，请重新选择处理方式。", 422)
        with repo.engine.begin() as c:
            c.exec_driver_sql("BEGIN IMMEDIATE")
            if data.source_ids:
                from .library import entries

                if data.sample is not None or not set(data.source_ids) <= {
                    d.id for d in entries(repo) if d.state == "ready"
                }:
                    raise Failure("SOURCE", "资料已变化，请重新选择。", 409)
            if c.exec_driver_sql(
                "SELECT 1 FROM submissions WHERE owner_id=? AND request_id=?",
                (repo.owner, data.request_id),
            ).first():
                raise Failure("STALE", "该草稿已创建报告，请返回工作台刷新。", 409)
            if data.previous_description is not None:
                current = c.exec_driver_sql(
                    "SELECT request_id,description,source_ids FROM drafts WHERE owner_id=?",
                    (repo.owner,),
                ).first()
                if current and (
                    current.request_id != data.request_id
                    or json.loads(current.source_ids)
                    not in (data.previous_sources, data.source_ids)
                    or current.description
                    not in (data.previous_description, data.description)
                ):
                    raise Failure(
                        "STALE", "另一个窗口正在编辑草稿，请核对后再保存。", 409
                    )
            c.execute(
                text("""INSERT INTO drafts(owner_id, description, sample, request_id, source_ids)
              VALUES(:owner,:description,:sample,:request_id,:links)
              ON CONFLICT(owner_id) DO UPDATE SET description=excluded.description,
              sample=excluded.sample, request_id=excluded.request_id, source_ids=excluded.source_ids"""),
                dict(
                    owner=repo.owner,
                    links=json.dumps(sorted(set(data.source_ids))),
                    **data.model_dump(
                        exclude={
                            "previous_description",
                            "previous_sources",
                            "source_ids",
                        }
                    ),
                ),
            )
        return data

    return router
