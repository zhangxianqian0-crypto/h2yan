"""Roles are additive permissions. A role never changes the resource owner."""

from typing import Literal

from fastapi import APIRouter
from pydantic import Field

from .repository import now
from .schemas import Failure, Strict

Role = Literal["researcher", "admin", "super"]


class Member(Strict):
    id: str
    name: str
    role: Role
    revision: int


class Assignment(Strict):
    role: Role
    revision: int = Field(ge=1)
    confirmed: bool


def initialize_members(repo, users):
    with repo.engine.begin() as c:
        for uid, user in users.items():
            c.exec_driver_sql(
                "INSERT INTO members(owner_id,role) VALUES(?,?) ON CONFLICT(owner_id) DO NOTHING",
                (uid, user.get("initial_role", "researcher")),
            )


def membership(c, owner, *, manage=False, team=False):
    row = c.exec_driver_sql(
        "SELECT role,revision FROM members WHERE owner_id=?", (owner,)
    ).first()
    if (
        not row
        or (team and row.role != "super")
        or (manage and row.role not in ("admin", "super"))
    ):
        raise Failure("ROLE", "当前账号没有管理权限。", 403)
    return row


def member_router(repo, users):
    router = APIRouter(prefix="/api/v1/members")

    def lookup(c, uid):
        if uid not in users:
            raise Failure("MEMBER", "成员不可用。", 404)
        row = membership(c, uid)
        return Member(
            id=uid, name=users[uid]["name"], role=row.role, revision=row.revision
        )

    @router.get("")
    def team() -> list[Member]:
        with repo.engine.connect() as c:
            membership(c, repo.owner, team=True)
            return [lookup(c, uid) for uid in users]

    @router.put("/{uid}/role")
    def assign(uid: str, data: Assignment) -> Member:
        with repo.engine.begin() as c:
            c.exec_driver_sql("BEGIN IMMEDIATE")
            membership(c, repo.owner, team=True)
            current = lookup(c, uid)
            if not data.confirmed:
                raise Failure("CONFIRM", "请先确认角色变更。", 403)
            if current.revision != data.revision:
                raise Failure("STALE", "角色已经变化，请刷新后核对。", 409)
            if current.role == data.role:
                return current
            if current.role == "super" and not any(
                k != uid and membership(c, k).role == "super" for k in users
            ):
                raise Failure("LAST_SUPER", "至少保留一名超级管理员。", 409)
            c.exec_driver_sql(
                "UPDATE members SET role=?,revision=revision+1 WHERE owner_id=?",
                (data.role, uid),
            )
            c.exec_driver_sql(
                "INSERT INTO role_events VALUES(?,?,?,?,?,?)",
                (repo.owner, uid, current.role, data.role, data.revision + 1, now()),
            )
            c.exec_driver_sql("DELETE FROM sessions WHERE owner_id=?", (uid,))
            return lookup(c, uid)

    return router
