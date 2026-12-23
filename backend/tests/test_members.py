import secrets
from urllib.parse import quote
from uuid import uuid4

import pytest
from app import library
from app.chapter_store import ChapterStore
from app.main import make_app
from app.repository import Repo
from app.samples import SAMPLES
from app.schemas import Create
from app.services.outline import demo, parse
from app.workspace import COOKIE, digest
from fastapi.testclient import TestClient


@pytest.fixture
def team(tmp_path, monkeypatch):
    db = tmp_path / "reports.db"
    codes = {k: secrets.token_urlsafe() for k in ("lin", "admin", "super")}
    users = {
        k: {
            "name": k,
            "digest": digest(v),
            "initial_role": k if k != "lin" else "researcher",
            "outline_provider": "aihubmix",
        }
        for k, v in codes.items()
    }
    key = secrets.token_urlsafe()
    app = make_app(db, users=users, proxy_key=key)
    monkeypatch.setattr(
        library.local_model,
        "infer",
        lambda *args, texts, **kw: [[1.0, 0.0, 0.0] for _ in texts],
    )
    with TestClient(
        app, base_url="http://localhost/api/v1/", headers={"x-proxy-secret": key}
    ) as c:

        def login(owner):
            c.cookies.clear()
            r = c.post("auth/login", json={"code": codes[owner]}).json()
            c.headers["x-workspace-view"] = r["view"]
            return r["role"]

        yield c, login, db


YES = {"confirmed": True, "revision": 1}


def upload(c, data=b"source sample", uid=None):
    headers = {"x-filename": quote("资料.txt")}
    if uid:
        headers.update({"x-revision": "1", "x-confirmed": "true"})
    return c.post(
        "library/" + uid + "/replace" if uid else "library",
        content=data,
        headers=headers,
    )


def assign(c, uid, role, **kw):
    return c.put("members/" + uid + "/role", json=YES | {"role": role} | kw)


def test_grants(team):
    c, login, _ = team
    assert login("lin") == "researcher"
    cookie, view = c.cookies.get(COOKIE), c.headers["x-workspace-view"]
    assert c.get("members").status_code == 403
    assert assign(c, "lin", "super").status_code == 403
    assert c.get("library/trash").status_code == 403
    uid = upload(c).json()["id"]
    assert c.post("library/" + uid + "/remove", json=YES).status_code == 403
    assert upload(c, b"x", uid).status_code == 403
    login("admin")
    assert c.get("members").status_code == 403
    assert assign(c, "lin", "admin").status_code == 403
    assert c.post("library/" + uid + "/remove", json=YES).status_code == 404
    assert upload(c, b"x", uid).status_code == 404
    login("super")
    assert c.get("library").json() == []
    assert all(
        set(m) == {"id", "name", "revision", "role"} for m in c.get("members").json()
    )
    assert assign(c, "super", "admin").status_code == 409
    assert assign(c, "lin", "admin", confirmed=False).status_code == 403
    assert assign(c, "lin", "admin").json()["revision"] == 2
    assert assign(c, "lin", "super").status_code == 409
    c.cookies.clear()
    c.cookies.set(COOKIE, cookie)
    c.headers["x-workspace-view"] = view
    assert c.get("auth/me").status_code == 401
    assert login("lin") == "admin"
    assert c.get("library").json()[0]["id"] == uid
    assert c.get("members").status_code == 403
    login("super")
    assert assign(c, "admin", "researcher").status_code == 200
    assert login("admin") == "researcher"
    assert c.get("library/trash").status_code == 403


def test_trash(team):
    c, login, _ = team
    login("admin")
    uid = upload(c).json()["id"]
    path = "library/" + uid
    assert c.post(path + "/remove", json=YES | {"confirmed": False}).status_code == 403
    assert c.post(path + "/remove", json=YES).is_success
    assert c.post(path + "/remove", json=YES).status_code == 409
    assert not c.get("library").json()
    assert not c.post("library/search", json={"text": "资料"}).json()
    assert upload(c).status_code == 409
    assert c.get("library/trash").json()[0]["revision"] == 2
    assert c.post(path + "/restore", json=YES).status_code == 409
    assert c.post(path + "/restore", json=YES | {"revision": 2}).is_success
    assert c.get("library").json()[0]["revision"] == 3


def test_coverage(team, monkeypatch):
    c, login, _ = team
    login("admin")
    uid = upload(c).json()["id"]
    assert upload(c, b"%PDF-1", uid).status_code == 422
    assert upload(c, b"source sample", uid).status_code == 409
    with monkeypatch.context() as m:
        m.setattr(library.files, "pages", lambda *a: [])
        assert upload(c, b"new", uid).is_success
    new, old = c.get("library").json()
    assert old["state"] == "ready" and new["state"] == "failed"
    assert c.post("library/" + new["id"] + "/retry", json={}).status_code == 409
    assert upload(c, b"new", uid).is_success
    assert c.get("library/trash").json()[0]["id"] == uid
    assert [d["id"] for d in c.get("library").json()] == [new["id"]]


def test_draft_protected(team):
    c, login, _ = team
    login("admin")
    uid = upload(c).json()["id"]
    assert c.put(
        "draft",
        json={
            "description": "合成测试",
            "request_id": uuid4().hex,
            "source_ids": [uid],
        },
    ).is_success
    assert upload(c, b"other", uid).status_code == 409
    assert c.post("library/" + uid + "/remove", json=YES).status_code == 409


def test_frozen_report(team):
    c, login, db = team
    login("admin")
    uid = upload(c).json()["id"]
    repo = Repo(db, "admin")
    r = repo.create(Create(description=SAMPLES[2], mode="demo"))
    repo.claim(r.id)
    repo.finish(r.id, parse("".join(demo(SAMPLES[2])), SAMPLES[2]))
    store = ChapterStore(repo, r.id)
    store.approve(store.ready())
    with repo.engine.begin() as conn:
        conn.exec_driver_sql(
            "UPDATE reports SET source_ids=json_array(?) WHERE id=?", (uid, r.id)
        )
        conn.exec_driver_sql(
            "INSERT INTO citations SELECT ?,owner_id,1,1,1,id FROM passages WHERE doc=?",
            (r.id, uid),
        )
    assert upload(c, b"updated", uid).is_success
    assert library.search(repo, "query", [uid], r.id)[0].passage == "source sample"
    assert library.citations(repo, r.id)[0].passage == "source sample"
    assert (
        c.post("library/search", json={"text": "query"}).json()[0]["passage"]
        == "updated"
    )
    for user in ["lin", "super"]:
        login(user)
        for suffix in (
            "",
            "/chapters",
            "/citations",
            "/assistant",
            "/exports",
            "/sources",
        ):
            assert c.get("reports/" + r.id + suffix).status_code == 404
    repo.engine.dispose()
