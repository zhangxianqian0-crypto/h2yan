import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest
from app.config import settings
from app.main import make_app
from app.repository import RESERVE, Repo
from app.schemas import Create, Failure
from app.services import model
from app.services.outline import TITLES, demo, parse
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import text

DESC = "项目名称：风光互补绿氢项目，客户：某新能源企业，建设地点为内蒙古，计划年产1万吨绿氢。"
RAW = "".join(demo(DESC))


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("MODEL_API_KEY", "")
    monkeypatch.setenv("MODEL_TIMEOUT", "15")
    monkeypatch.setenv("MODEL_RETRIES", "1")

    async def deny(*args, **kwargs):
        raise AssertionError("unexpected network")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", deny)


@pytest.fixture
def client(tmp_path):
    with TestClient(
        make_app(tmp_path / "db"),
        base_url="http://127.0.0.1/api/v1/",
        headers={"X-Local-UI": "1"},
    ) as c:
        yield c


def create(c, mode="real"):
    res = c.post("reports", json={"description": DESC, "mode": mode})
    assert res.status_code == 201
    return "reports/" + res.json()["id"]


def run(c, path):
    res = c.post(path + "/generate", json={"consent": True})
    assert res.headers["content-type"].startswith("text/event-stream")
    events = [
        (s.splitlines()[0][7:], json.loads(s.splitlines()[1][6:]))
        for s in res.text.strip().split("\n\n")
    ]
    assert all(e[0] == "chunk" for e in events[:-1])
    assert events[-1][0] in ("done", "error")
    return events[-1]


def test_extract():
    out = parse(RAW, DESC)
    assert out.info.location == "内蒙古"
    assert out.info.scale == "年产1万吨"
    assert out.info.client == "某新能源企业"
    assert out.info.technology == "待补充"
    assert [c.title for c in out.chapters] == TITLES
    assert all(3 <= len(c.items) <= 5 for c in out.chapters)


@pytest.mark.parametrize(
    "desc",
    ["项目资料暂缺", "为某公司拟定河北加氢站项目", "宁夏年产5万吨，采用PEM电解水制氢"],
)
def test_sparse(desc):
    out = parse("".join(demo(desc)), desc)
    assert len(out.chapters) == 9 and "待补充" in out.info.model_dump().values()


def test_variants():
    assert parse(
        RAW.replace("# 总论", "第一章 总论")
        .replace("- 项目名称", "1.1 项目名称")
        .replace("# 市场分析与预测", "三、市场分析与预测"),
        DESC,
    ) == parse(RAW, DESC)


@pytest.mark.parametrize(
    "bad,code",
    [
        ("", "FORMAT"),
        ("invalid", "FORMAT"),
        (RAW.split("# 结论")[0], "CHAPTERS"),
        (RAW.replace("内蒙古", "上海"), "UNGROUNDED"),
        (RAW.replace("氢气交付", "500吨氢气交付"), "UNGROUNDED"),
        (RAW.replace("- 项目建设背景\n", ""), "QUALITY"),
        (RAW + "- A\n- B\n- C", "QUALITY"),
        (RAW.replace("技术路线（待补充）", "技术路线"), "QUALITY"),
    ],
)
def test_reject(bad, code):
    with pytest.raises(Failure) as exc:
        parse(bad, DESC)
    assert exc.value.code == code


@pytest.mark.parametrize("desc", ["", "   ", "甲" * 2001, None])
def test_inputs(client, desc):
    r = client.post("reports", json={"description": desc, "mode": "demo"})
    assert r.status_code == 422 and set(r.json()) == {"error"}


def test_untrusted_payload(client):
    assert (
        client.post("reports", headers={"x-local-ui": "0"}, json={}).status_code == 403
    )
    assert (
        client.post(
            "reports", json={"description": DESC, "mode": "demo", "owner_id": "x"}
        ).status_code
        == 422
    )
    assert client.get("reports/not-found").status_code == 404


def test_demo_download_data(client):
    path = create(client, "demo")
    event, data = run(client, path)
    assert event == "done" and data == client.get(path).json()
    assert len(data["result"]["chapters"]) == 9
    assert client.get("reports").json()[0]["status"] == "ready"
    assert client.post(path + "/generate", json={}).status_code == 409
    assert not client.app.state.repo.attempts(data["id"])


def test_need_consent(client):
    path = create(client)
    assert client.post(path + "/generate", json={}).status_code == 403
    assert client.get(path).json()["status"] == "draft"


def test_missing_key(client):
    path = create(client)
    assert not client.get("config").json()["real_available"]
    event, data = run(client, path)
    assert event == "error" and data["error"]["code"] == "NO_KEY"
    assert client.get(path).json()["status"] == "failed"
    assert client.app.state.repo.attempts(path.split("/")[-1]) == []


def test_wrong_region(monkeypatch):
    monkeypatch.setenv("MODEL_BASE_URL", "https://example.org")
    with pytest.raises(ValidationError):
        settings()


def test_restart_owner_and_duplicate(tmp_path):
    path = tmp_path / "tasks.db"
    repo = Repo(path)
    repo.initialize()
    r = repo.create(Create(description=DESC, mode="demo"))
    repo.claim(r.id)
    with pytest.raises(Failure):
        repo.claim(r.id)
    other = Repo(path, "bob")
    assert not other.recent()
    with pytest.raises(Failure):
        other.get(r.id)
    with pytest.raises(Failure):
        other.claim(r.id)
    reboot = Repo(path)
    reboot.initialize()
    assert reboot.get(r.id).error == "INTERRUPTED"
    reboot.claim(r.id)
    reboot.finish(r.id, parse(RAW, DESC))
    reboot.engine.dispose()
    assert Repo(path).get(r.id).result.info.location == "内蒙古"


@pytest.mark.parametrize("monthly", [True, False])
def test_spending_cap(client, monthly):
    repo = client.app.state.repo

    def task():
        rid = create(client).split("/")[-1]
        repo.claim(rid)
        return rid

    rid = task()
    cid = repo.reserve(rid, "test", 0)
    with repo.engine.begin() as conn:
        conn.execute(
            text("UPDATE calls SET amount=:v WHERE id=:id"),
            {"id": cid, "v": (100_000_000 if monthly else 5_000_000) - RESERVE + 1},
        )
    with pytest.raises(Failure) as err:
        repo.reserve(task() if monthly else rid, "test", 1)
    assert err.value.code == "BUDGET"


def test_retry_once(client, monkeypatch):
    monkeypatch.setenv("MODEL_API_KEY", "test")
    responses = iter(["invalid", RAW])

    async def fake(cfg, desc, stats):
        stats.update(input_tokens=100, output_tokens=50)
        yield next(responses)

    monkeypatch.setattr(model, "provider", fake)
    path = create(client)
    event, data = run(client, path)
    assert event == "done"
    attempts = client.app.state.repo.attempts(data["id"])
    assert [a["outcome"] for a in attempts] == ["FORMAT", "ok"]
    assert [a["amount"] for a in attempts] == [180, 180]


@pytest.mark.parametrize(
    "failure,expected,count",
    [
        (RuntimeError("do not echo this"), "CLIENT", 1),
        (httpx.ReadTimeout("timeout"), "TIMEOUT", 1),
        (Failure("NETWORK", "重试"), "NETWORK", 2),
        (Failure("AUTH", "鉴权"), "AUTH", 1),
        (Failure("QUALITY", "数量异常"), "QUALITY", 1),
    ],
)
def test_stream_errors(client, monkeypatch, failure, expected, count):
    monkeypatch.setenv("MODEL_API_KEY", "test")

    async def fake(*args):
        if False:
            yield ""
        raise failure

    monkeypatch.setattr(model, "provider", fake)
    path = create(client)
    event, data = run(client, path)
    assert event == "error" and data["error"]["code"] == expected
    assert "do not echo" not in str(data)
    assert len(client.app.state.repo.attempts(path.split("/")[-1])) == count


@pytest.mark.parametrize(
    "case,code",
    [
        ("success", None),
        ("disconnect", "INCOMPLETE"),
        ("init", "CLIENT"),
        ("timeout", "TIMEOUT"),
    ],
)
def test_http_stream(client, monkeypatch, case, code):
    monkeypatch.setenv("MODEL_API_KEY", "fake-for-test")

    class Response:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            pass

        async def aiter_lines(self):
            if case == "timeout":
                await asyncio.sleep(0.1)
            yield "data: " + json.dumps(
                {
                    "id": "req_1",
                    "choices": [{"delta": {"content": RAW}, "finish_reason": "stop"}],
                }
            )
            if case == "success":
                yield "data: " + json.dumps(
                    {
                        "choices": [],
                        "usage": {"prompt_tokens": 26, "completion_tokens": 13},
                    }
                )
                yield "data: [DONE]"

    class Client(Response):
        def __init__(self, **kwargs):
            if case == "init":
                raise ValueError("client failed")

        def stream(self, *args, **kwargs):
            assert kwargs["json"]["stream"] and not kwargs["json"]["enable_thinking"]
            return Response()

    monkeypatch.setattr(
        model,
        "httpx",
        SimpleNamespace(
            AsyncClient=Client,
            TimeoutException=httpx.TimeoutException,
            RequestError=httpx.RequestError,
        ),
    )
    if case == "timeout":
        monkeypatch.setenv("MODEL_TIMEOUT", "0.01")
    path = create(client)
    event, data = run(client, path)
    if code:
        assert event == "error" and data["error"]["code"] == code
    else:
        assert event == "done"
        assert client.app.state.repo.attempts(data["id"])[0]["amount"] == 47


def test_interrupted_cost_is_held(client):
    repo = client.app.state.repo
    rid = create(client).split("/")[-1]
    repo.claim(rid)
    repo.reserve(rid, "test", 0)
    repo.initialize()
    repo.claim(rid)
    with pytest.raises(Failure) as exc:
        repo.reserve(rid, "test", 1)
    assert exc.value.code == "UNSETTLED"
    assert repo.attempts(rid)[0]["amount"] == RESERVE


def test_host_and_origin(client):
    assert (
        client.get("reports", headers={"Host": "example.com"}).json()["error"]["code"]
        == "HOST"
    )
    assert (
        client.post(
            "reports", json={}, headers={"sec-fetch-site": "cross-site"}
        ).status_code
        == 403
    )
