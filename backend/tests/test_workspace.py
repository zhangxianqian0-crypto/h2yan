import secrets
from uuid import uuid4

import pytest
from app.main import make_app
from app.samples import SAMPLES
from app.workspace import COOKIE, digest
from fastapi.testclient import TestClient

base = "/api/v1"


@pytest.fixture()
def workspace(tmp_path):
    codes = [secrets.token_urlsafe() for _ in range(2)]
    users = {
        str(i): {"name": str(i), "digest": digest(code), "verification": True}
        for i, code in enumerate(codes)
    }
    secret = secrets.token_urlsafe()
    app = make_app(tmp_path / "db.sqlite", users=users, proxy_key=secret)
    with TestClient(
        app, base_url="http://localhost", headers={"x-proxy-secret": secret}
    ) as client:
        yield client, codes


def login(c, code):
    res = c.post(base + "/auth/login", json={"code": code})
    assert res.status_code == 200
    assert (
        "HttpOnly" in res.headers["set-cookie"]
        and "SameSite=strict" in res.headers["set-cookie"]
    )
    c.headers["x-workspace-view"] = res.json()["view"]


def save(c, sample=0):
    key = uuid4().hex
    data = {"description": SAMPLES[0], "sample": sample, "request_id": key}
    assert c.put(base + "/draft", json=data).json() == data
    return key


def create(c, key, mode="demo"):
    return c.post(
        base + "/reports",
        headers={"idempotency-key": key},
        json={"mode": mode, "description": SAMPLES[0]},
    )


def test_proxy_session_and_revocation(workspace):
    c, codes = workspace
    assert c.get(base + "/reports").status_code == 401
    login(c, codes[0])
    cookie = c.cookies.get(COOKIE)
    assert (
        c.get(base + "/reports", headers={"x-proxy-secret": "bad"}).status_code == 403
    )
    assert c.get("/").status_code == 404
    assert c.get("/static/index.html").status_code == 404
    assert c.post(base + "/auth/logout").is_success
    c.cookies.set(COOKIE, cookie)
    assert c.get(base + "/auth/me").status_code == 401


def test_two_owners(workspace):
    c, codes = workspace
    login(c, codes[0])
    view = c.headers["x-workspace-view"]
    rid = create(c, save(c)).json()["id"]
    draft = save(c)
    login(c, codes[1])
    assert not c.get(base + "/draft").json()["description"]
    assert c.get(base + "/reports").json() == []
    assert c.get(base + "/reports/" + rid).status_code == 404
    assert c.post(base + "/reports/" + rid + "/generate", json={}).status_code == 404
    assert c.get(base + "/reports/" + rid + "/exports").status_code == 404
    assert c.get(base + "/draft", headers={"x-workspace-view": view}).status_code == 401
    login(c, codes[0])
    assert c.get(base + "/draft").json()["request_id"] == draft
    assert c.get(base + "/reports").json()[0]["id"] == rid


def test_creation_and_stream(workspace):
    c, codes = workspace
    login(c, codes[0])
    key = save(c)
    rid = create(c, key).json()["id"]
    assert create(c, key).json()["id"] == rid
    assert create(c, key, "real").status_code == 409
    assert not c.get(base + "/draft").json()["description"]
    url = base + "/reports/" + rid + "/generate"
    events = c.post(url, json={}).text
    assert "event: done" in events and "event: chunk" in events
    assert c.post(url, json={}).status_code == 409
    assert c.get(base + "/reports?limit=1").json()[0]["name"] == "风光互补绿氢项目"
    assert c.get(base + "/reports?offset=1").json() == []


def test_only_selected_samples(workspace):
    c, codes = workspace
    login(c, codes[0])
    assert create(c, save(c, None), "aihubmix").status_code == 403
    assert (
        c.put(
            base + "/draft",
            json={"description": "changed", "sample": 0, "request_id": uuid4().hex},
        ).status_code
        == 422
    )
    rid = create(c, save(c), "aihubmix").json()["id"]
    assert (
        c.post(
            base + "/reports/" + rid + "/generate", json={"consent": True}
        ).status_code
        == 403
    )


def test_limit(workspace):
    c, codes = workspace
    for _ in range(8):
        assert c.post(base + "/auth/login", json={"code": "invalid"}).status_code == 401
    assert c.post(base + "/auth/login", json={"code": codes[0]}).status_code == 429


def test_session_expiry(workspace):
    c, codes = workspace
    login(c, codes[0])
    with c.app.state.repo.engine.begin() as db:
        db.exec_driver_sql("UPDATE sessions SET expires=0")
    assert c.get(base + "/auth/me").status_code == 401


def test_workspace_process_restart(tmp_path):
    """Prove that the session, a draft and a finished report survive a real restart."""
    import json
    import os
    import socket
    import subprocess
    import sys
    import time
    from contextlib import contextmanager

    import httpx

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    code = secrets.token_urlsafe()
    secret = secrets.token_urlsafe()
    env = {
        **os.environ,
        "REPORT_DIR": str(tmp_path),
        "MODEL_API_KEY": "",
        "AIHUBMIX_API_KEY": "",
        "PROXY_SHARED_SECRET": secret,
        "WORKSPACE_USERS": json.dumps(
            {"trial": {"name": "test", "digest": digest(code), "verification": True}}
        ),
    }

    @contextmanager
    def server(c):
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.web:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--no-access-log",
            ],
            env=env,
        )
        try:
            for _ in range(100):
                assert proc.poll() is None
                try:
                    c.get(base + "/auth/me")
                    break
                except httpx.ConnectError:
                    time.sleep(0.05)
            else:
                raise AssertionError("启动超时")
            yield proc.pid
        finally:
            proc.terminate()
            proc.wait(timeout=10)

    with httpx.Client(
        base_url=f"http://127.0.0.1:{port}",
        headers={"x-proxy-secret": secret},
        trust_env=False,
    ) as c:
        with server(c) as first:
            login(c, code)
            rid = create(c, save(c)).json()["id"]
            assert (
                "event: done"
                in c.post(base + "/reports/" + rid + "/generate", json={}).text
            )
            path = base + "/reports/" + rid
            chapters = c.get(path).json()["result"]["chapters"]
            chapters[0] = {"title": "重启后保留章名", "items": ["研究依据"]}
            chapters[1]["items"] = [f"研究方向{i}" for i in range(6)]
            assert save_revision(c, path, chapters).json()["revision"] == 1
            draft = save(c)
        with server(c) as second:
            assert first != second
            restored = c.get(path).json()
            assert restored["revision"] == 1
            assert restored["result"]["chapters"] == chapters
            assert c.get(base + "/draft").json()["request_id"] == draft
            assert (
                len(c.get(base + "/reports/" + rid).json()["result"]["chapters"]) == 9
            )


@pytest.mark.parametrize(
    "change,expected",
    [
        (("项目建设背景", "区域能源发展条件"), "重复子标题"),
        (("- 项目建设背景\n", ""), "2 个子标题"),
        (("规模（待补充）", "建设规模"), "缺少“待补充”"),
    ],
)
def test_quality_details_and_recovery(workspace, monkeypatch, change, expected):
    from app.services import model

    c, codes = workspace
    login(c, codes[0])
    key = uuid4().hex
    data = {"description": SAMPLES[2], "sample": 2, "request_id": key}
    assert c.put(base + "/draft", json=data).is_success
    res = c.post(
        base + "/reports",
        headers={"idempotency-key": key},
        json={"mode": "demo", "description": SAMPLES[2]},
    )
    route = base + "/reports/" + res.json()["id"]
    # Broken synthetic stream only, no SDK, no network.
    raw = "".join(model.demo(SAMPLES[2])).replace(*change)
    monkeypatch.setattr(model, "demo", lambda _: iter([raw]))
    events = c.post(route + "/generate", json={}).text
    assert (
        expected in events and "event: error" in events and "event: done" not in events
    )
    saved = c.get(route).json()
    assert (
        saved["status"] == "failed"
        and saved["result"] is None
        and saved["error"] == "QUALITY"
    )
    assert saved["description"] == SAMPLES[2]
    assert not c.app.state.repo.attempts(saved["id"])


def test_business_workspace_never_falls_back(tmp_path, monkeypatch):
    monkeypatch.setenv("MODEL_API_KEY", "")
    code = secrets.token_urlsafe()
    secret = secrets.token_urlsafe()
    users = {"analyst": {"name": "A", "digest": digest(code)}}
    app = make_app(tmp_path / "business.db", users=users, proxy_key=secret)
    with TestClient(
        app, base_url="http://localhost", headers={"x-proxy-secret": secret}
    ) as c:
        login(c, code)
        assert not c.get(base + "/config").json()["verification"]
        assert c.get(base + "/samples").json() == []
        key = save(c, None)
        assert create(c, key, "demo").status_code == 403
        assert create(c, key, "aihubmix").status_code == 403
        report = create(c, key, "real").json()
        assert report["mode"] == "real" and report["status"] == "draft"
        path = base + "/reports/" + report["id"]
        assert c.post(path + "/generate", json={}).status_code == 403
        assert c.post(path + "/generate", json={"consent": True}).status_code == 503
        assert c.get(path).json()["status"] == "draft"
        with app.state.repo.engine.connect() as db:
            assert db.exec_driver_sql("SELECT count(*) FROM calls").scalar() == 0


def seeded_outline(client, code, mode="real"):
    """A synthetic ready report, without any provider or model request."""
    from app.services.outline import demo, parse

    login(client, code)
    rid = create(client, save(client), mode).json()["id"]
    repo = client.app.state.repo
    token = repo.context.set("0")
    try:
        repo.claim(rid)
        repo.finish(rid, parse("".join(demo(SAMPLES[0])), SAMPLES[0]))
    finally:
        repo.context.reset(token)
    return base + "/reports/" + rid


def save_revision(c, path, chapters, revision=0, key=None):
    return c.post(
        path + "/outline",
        json={"chapters": chapters, "revision": revision},
        headers={"Idempotency-Key": key or uuid4().hex},
    )


def test_workspace_revisions_preserve_original_and_owner(workspace):
    import json
    from copy import deepcopy

    c, codes = workspace
    path = seeded_outline(c, codes[0])
    original = c.get(path).json()
    chapters = deepcopy(original["result"]["chapters"])
    chapters[0] = {"title": "研究边界", "items": ["氢源"]}
    chapters[1]["items"] = [f"要点{i}" for i in range(6)]
    key = uuid4().hex
    result = save_revision(c, path, chapters, key=key).json()
    assert result["revision"] == 1 and result["mode"] == "real"
    assert (
        result["id"] == original["id"]
        and result["result"]["info"] == original["result"]["info"]
    )
    assert (
        result == c.get(path).json() == save_revision(c, path, chapters, key=key).json()
    )
    assert save_revision(c, path, chapters, 1).json()["revision"] == 1
    chapters[1]["items"].reverse()
    assert save_revision(c, path, chapters, 0).status_code == 409
    assert save_revision(c, path, chapters, 1, key).status_code == 409
    assert save_revision(c, path, chapters, 1).json()["revision"] == 2
    c.app.state.repo.engine.dispose()
    assert c.get(path).json()["result"]["chapters"] == chapters
    assert len(c.get(base + "/reports").json()) == 1
    with c.app.state.repo.engine.connect() as db:
        rows = db.exec_driver_sql(
            "SELECT previous_outline FROM outline_edits ORDER BY revision"
        ).all()
        assert [json.loads(row[0]) for row in rows] == [
            original["result"],
            result["result"],
        ]
        for table in ("calls", "approvals", "chapters"):
            assert db.exec_driver_sql(f"SELECT count(*) FROM {table}").scalar() == 0
    login(c, codes[1])
    assert save_revision(c, path, chapters, 2).status_code == 404


def test_locked_or_invalid_workspace_edit(workspace):
    from app.chapter_store import ChapterStore

    c, codes = workspace
    path = seeded_outline(c, codes[0])
    report = c.get(path).json()
    chapters = report["result"]["chapters"]
    assert save_revision(c, path, chapters[:8]).status_code == 422
    chapters[0]["items"] = ["甲", "甲"]
    assert save_revision(c, path, chapters).status_code == 422
    chapters[0]["items"] = ["甲"]
    assert (
        c.post(
            path + "/outline", json={"revision": 0, "chapters": chapters}
        ).status_code
        == 422
    )
    assert (
        c.post(
            path + "/outline",
            json={"revision": 0, "chapters": chapters, "mode": "demo"},
            headers={"idempotency-key": uuid4().hex},
        ).status_code
        == 422
    )
    repo = c.app.state.repo
    token = repo.context.set("0")
    try:
        store = ChapterStore(repo, report["id"])
        store.approve(store.ready())
    finally:
        repo.context.reset(token)
    assert c.get(path).json()["outline_locked"]
    assert c.get(base + "/reports").json()[0]["outline_locked"]
    assert save_revision(c, path, chapters).status_code == 409
    assert c.get(path).json()["revision"] == 0


def test_workspace_verification_original_readonly(workspace):
    c, codes = workspace
    path = seeded_outline(c, codes[0], "aihubmix")
    saved = c.get(path).json()
    assert save_revision(c, path, saved["result"]["chapters"]).status_code == 403
    assert c.get(path).json() == saved


def test_draft_only_then_reuse_within_owner(workspace):
    c, codes = workspace
    login(c, codes[0])
    key = save(c, None)
    assert c.get(base + "/reports").json() == []
    rid = create(c, key, "real").json()["id"]
    repeat = save(c, None)
    assert repeat != key
    for _ in range(2):
        assert create(c, repeat, "real").json()["id"] == rid
    assert not c.get(base + "/draft").json()["description"]
    assert len(c.get(base + "/reports").json()) == 1
    login(c, codes[1])
    assert create(c, save(c, None), "real").json()["id"] != rid


def test_requirements_ownership_and_generation_guard(workspace):
    from app.schemas import Failure

    c, codes = workspace
    login(c, codes[0])
    rid = create(c, save(c, None), "real").json()["id"]
    path = base + "/reports/" + rid
    data = {"previous_description": SAMPLES[0], "description": "修改后的虚构项目需求"}
    assert (
        c.put(path + "/requirements", json={**data, "description": " "}).status_code
        == 422
    )
    for _ in range(2):
        response = c.put(path + "/requirements", json=data)
        assert (
            response.json()["id"] == rid
            and response.json()["description"] == data["description"]
        )
    assert (
        c.put(
            path + "/requirements", json={**data, "description": "同时修改"}
        ).status_code
        == 409
    )
    assert (
        c.post(
            path + "/generate", json={"expected_description": SAMPLES[0]}
        ).status_code
        == 409
    )
    assert len(c.get(base + "/reports").json()) == 1
    assert c.get(path).json()["description"] == data["description"]
    login(c, codes[1])
    assert c.put(path + "/requirements", json=data).status_code == 404
    repo = c.app.state.repo
    token = repo.context.set("0")
    try:
        with pytest.raises(Failure):
            repo.claim(rid, SAMPLES[0])
        assert repo.get(rid).status == "draft"
        assert not repo.attempts(rid)
        repo.claim(rid, data["description"])
    finally:
        repo.context.reset(token)
    login(c, codes[0])
    assert c.put(path + "/requirements", json=data).status_code == 409
    assert create(c, save(c, None), "real").json()["id"] != rid


def test_scratch_rejects_late_writes_and_preserves_text(workspace):
    c, codes = workspace
    login(c, codes[0])
    draft = c.get(base + "/draft").json()
    value = {**draft, "description": "原始草稿", "previous_description": ""}
    assert c.put(base + "/draft", json=value).status_code == 200
    assert (
        c.put(base + "/draft", json={**value, "description": "旧标签页"}).status_code
        == 409
    )
    assert (
        c.put(base + "/draft", json={**value, "request_id": uuid4().hex}).status_code
        == 409
    )
    assert c.get(base + "/draft").json()["description"] == "原始草稿"
    assert not c.get(base + "/reports").json()


@pytest.mark.parametrize("mode", ["demo", "aihubmix", "real"])
def test_cannot_change_generated_requirements(workspace, mode):
    c, codes = workspace
    path = seeded_outline(c, codes[0], mode)
    before = c.get(path).json()
    response = c.put(
        path + "/requirements",
        json={"previous_description": before["description"], "description": "替换"},
    )
    assert response.status_code == 409
    assert c.get(path).json() == before


@pytest.mark.parametrize("outcome", ["ok", "unavailable", "network"])
def test_authorized_workspace_outline(tmp_path, monkeypatch, outcome):
    import json

    import httpx
    from app.repository import HUB_RESERVE
    from app.services.outline import demo

    monkeypatch.setenv(
        "AIHUBMIX_API_KEY", "" if outcome == "unavailable" else "test-hub"
    )
    monkeypatch.setenv("MODEL_API_KEY", "test-domestic")
    monkeypatch.setenv("MODEL_RETRIES", "1")
    description = "虚构测试，沿海风电制氢项目，采用碱性电解水制氢。"
    calls = []

    async def stub(self, request):
        payload = json.loads(request.content)
        calls.append((request.url.host, payload["messages"][1:]))
        if outcome == "network":
            return httpx.Response(502)
        packet = {
            "choices": [
                {
                    "delta": {"content": "".join(demo(description))},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 1000, "completion_tokens": 500},
        }
        return httpx.Response(
            200, content="data: " + json.dumps(packet) + "\n\ndata: [DONE]\n\n"
        )

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", stub)
    code = secrets.token_urlsafe()
    secret = secrets.token_urlsafe()
    users = {
        "analyst": {"name": "A", "digest": digest(code), "outline_provider": "aihubmix"}
    }
    app = make_app(tmp_path / "hub.db", users=users, proxy_key=secret)
    with TestClient(
        app, base_url="http://localhost", headers={"x-proxy-secret": secret}
    ) as c:
        login(c, code)
        cfg = c.get(base + "/config").json()
        assert cfg["workspace_hub"] and not cfg["verification"]
        assert cfg["aihubmix_available"] == (outcome != "unavailable")
        assert c.get(base + "/samples").json() == []
        key = uuid4().hex
        assert (
            c.put(
                base + "/draft", json={"request_id": key, "description": description}
            ).status_code
            == 200
        )
        r = c.post(
            base + "/reports",
            headers={"idempotency-key": key},
            json={"mode": "real", "description": description},
        ).json()
        path = base + "/reports/" + r["id"]
        url = path + "/generate"
        consent = {
            "consent": True,
            "allow_cross_border": True,
            "authorized_hub_text": True,
            "expected_description": description,
        }
        for flag in consent:
            data = consent.copy()
            del data[flag]
            assert c.post(url, json=data).status_code in (403, 409)
        assert (
            c.post(url, json=dict(consent, expected_description="变更")).status_code
            == 409
        )
        assert c.post(url, json=dict(consent, attachment="额外数据")).status_code == 422
        assert c.get(path).json()["status"] == "draft"
        assert not calls
        res = c.post(url, json=consent)
        if outcome == "unavailable":
            assert res.status_code == 503 and not calls
            return
        assert calls == [("aihubmix.com", [{"role": "user", "content": description}])]
        with app.state.repo.engine.connect() as db:
            provider, amount = db.exec_driver_sql(
                "SELECT provider,amount FROM calls"
            ).one()
            assert provider == "aihubmix"
            assert db.exec_driver_sql("SELECT hub_consent_at FROM reports").scalar()
        saved = c.get(path).json()
        assert saved["mode"] == c.get(base + "/reports").json()[0]["mode"] == "real"
        if outcome == "network":
            assert "event: error" in res.text and saved["status"] == "failed"
            assert amount == HUB_RESERVE
            assert c.post(url, json={"consent": True}).status_code == 403
        else:
            assert "event: done" in res.text and amount == 5405
            assert c.post(url, json=consent).status_code == 409
            chapters = saved["result"]["chapters"]
            chapters[0]["title"] = "修改后总论"
            edited = c.post(
                path + "/outline",
                headers={"idempotency-key": uuid4().hex},
                json={"revision": 0, "chapters": chapters},
            )
            assert edited.json()["revision"] == 1
            assert c.get(path).json()["result"]["chapters"] == chapters
        assert len(calls) == 1
