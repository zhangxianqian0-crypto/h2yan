"""Coverage for the Mac-only, text-only internal workspace."""

import secrets
from uuid import uuid4

import pytest
from app.main import make_app
from app.schemas import Failure
from app.services import grounded
from app.services.outline import TITLES
from app.workspace import digest
from fastapi.testclient import TestClient


@pytest.fixture
def preview(tmp_path):
    key = secrets.token_urlsafe()
    invite = secrets.token_urlsafe()
    users = {"a": {"name": "甲", "digest": digest(invite)}}
    app = make_app(
        tmp_path / "internal.db", users=users, proxy_key=key, internal_text=True
    )
    with TestClient(
        app, base_url="http://localhost/api/v1/", headers={"x-proxy-secret": key}
    ) as c:
        yield c, invite


def enter(c, invite):
    r = c.post("auth/login", json={"code": invite, "internal_consent": True})
    assert r.is_success
    c.headers["x-workspace-view"] = r.json()["view"]


def test_no_unrelated_data(preview):
    c, invite = preview
    assert c.post("auth/login", json={"code": invite}).status_code == 403
    enter(c, invite)
    assert c.get("samples").json() == []
    assert c.get("config").json()["aihubmix_available"] is False
    assert c.post("library", content=b"text").status_code == 404
    assert (
        c.put(
            "draft",
            json={"description": "x", "request_id": uuid4().hex, "source_ids": ["doc"]},
        ).status_code
        == 403
    )
    for mode in ["demo", "aihubmix"]:
        assert (
            c.post(
                "reports",
                headers={"idempotency-key": uuid4().hex},
                json={"description": "x", "mode": mode},
            ).status_code
            == 403
        )
    with pytest.raises(Failure, match="SCOPE"):
        c.app.state.repo.reserve("id", "external", 0)


def test_isolated_db_required(tmp_path):
    with pytest.raises(ValueError):
        make_app(
            tmp_path / "reports.db",
            users={"a": {}},
            proxy_key=secrets.token_urlsafe(),
            internal_text=True,
        )


def test_login_limit(preview):
    c, invite = preview
    for _ in range(5):
        assert (
            c.post(
                "auth/login", json={"code": "wrong", "internal_consent": True}
            ).status_code
            == 401
        )
    assert (
        c.post(
            "auth/login", json={"code": invite, "internal_consent": True}
        ).status_code
        == 429
    )
    with c.app.state.repo.engine.begin() as con:
        con.exec_driver_sql("UPDATE login_failures SET stamp=stamp-901")
    enter(c, invite)


@pytest.mark.parametrize(
    "phrase",
    [
        "根据《虚构规定》",
        "产能增加100吨",
        "项目已获批",
        "依据某协会发布的数据",
        "来源：某项目",
    ],
)
def test_unverified_reference(phrase):
    with pytest.raises(Failure, match="REFERENCE"):
        grounded.check_internal_text(phrase)


def test_internal_flow(preview, monkeypatch):
    c, invite = preview
    enter(c, invite)
    calls = []
    description = "青禾项目由青禾企业在宁夏采用碱性电解制氢，规模待补充。"

    def infer(repo, subject, task, shape, validate, **kw):
        calls.append(task)
        if task == "outline":
            return validate(
                {
                    "info": {
                        "name": "青禾项目",
                        "client": "青禾企业",
                        "location": "宁夏",
                        "technology": "碱性电解制氢",
                        "scale": "待补充",
                    },
                    "topics": {
                        t: [t + "分析", t + "措施", t + "条件"]
                        for t in reversed(TITLES)
                    },
                }
            )
        return validate(
            {
                title: title + "所需的项目条件和核查材料待补充。"
                for title in reversed(shape["required"])
            }
        )

    monkeypatch.setattr(grounded, "infer", infer)
    key = uuid4().hex
    assert c.put(
        "draft", json={"description": description, "request_id": key}
    ).is_success
    p = (
        "reports/"
        + c.post(
            "reports",
            headers={"idempotency-key": key},
            json={"description": description, "mode": "real"},
        ).json()["id"]
    )
    scope = {"consent": True, "expected_description": description}
    for extra in [
        {"consent": False},
        {"authorized_hub_text": True},
        {"allow_cross_border": True},
        {"local_sources": ["unknown"]},
    ]:
        assert c.post(p + "/generate", json=scope | extra).status_code == 403
    assert not calls
    assert "event: done" in c.post(p + "/generate", json=scope).text
    report = c.get(p).json()
    assert report["internal_text"]
    items = report["result"]["chapters"]
    assert [x["items"][0] for x in items] == [t + "分析" for t in TITLES]
    items[0]["items"][0] = "核查供电渠道"
    assert c.post(
        p + "/outline",
        headers={"idempotency-key": uuid4().hex},
        json={"revision": 0, "chapters": items},
    ).is_success
    approval = {"revision": 1, "confirmed": True, "consent": True, "expected_count": 9}
    for extra in [
        {"confirmed": False},
        {"consent": False},
        {"allow_cross_border": True},
        {"expected_count": 8},
        {"revision": 0},
    ]:
        assert c.post(p + "/chapters/confirm", json=approval | extra).status_code in [
            403,
            409,
        ]
    assert calls == ["outline"]
    assert c.post(p + "/chapters/confirm", json=approval).status_code == 202
    status = c.get(p + "/chapters").json()
    assert status["completed"] == 9
    assert status["chapters"][0]["paragraphs"][0].startswith("核查供电渠道")
    assert len(calls) == 10
