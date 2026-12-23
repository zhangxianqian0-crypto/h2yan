import json
import runpy
import sys
from unittest.mock import patch

import httpx
import pytest
from alembic import command
from alembic.config import Config
from app.config import ROOT, settings
from app.main import make_app
from app.repository import HUB_RESERVE, Repo, estimated_amount
from app.samples import SAMPLES
from app.schemas import Failure
from app.services.outline import demo
from fastapi.testclient import TestClient
from sqlalchemy import text

AUTH = {"consent": True, "allow_cross_border": True}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("MODEL_API_KEY", "test-cn")
    monkeypatch.setenv("AIHUBMIX_API_KEY", "test-hub")

    async def offline(*args, **kwargs):
        raise AssertionError("external request")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", offline)
    with TestClient(
        make_app(tmp_path / "db"),
        base_url="http://localhost/api/v1/",
        headers={"X-Local-UI": "1"},
    ) as c:
        yield c


def hub(client, sample=SAMPLES[0]):
    res = client.post("reports", json={"mode": "aihubmix", "description": sample})
    assert res.status_code == 201
    return res.json()["id"]


def invoke(client, rid, consent=AUTH):
    return client.post(f"reports/{rid}/generate", json=consent)


def test_full_hub_stream(client, monkeypatch):
    sample = SAMPLES[0]
    seen = []

    async def mock(self, req):
        seen.append(
            (str(req.url), req.headers["authorization"], json.loads(req.content))
        )
        packet = {
            "choices": [
                {"delta": {"content": "".join(demo(sample))}, "finish_reason": "stop"}
            ],
            "id": "test1",
            "usage": {"prompt_tokens": 1000, "completion_tokens": 500},
        }
        return httpx.Response(
            200, content="data: " + json.dumps(packet) + "\n\ndata: [DONE]\n\n"
        )

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", mock)
    rid = hub(client)
    res = invoke(client, rid)
    assert "event: done" in res.text
    assert len(seen) == 1
    url, auth, payload = seen[0]
    assert url == "https://aihubmix.com/v1/chat/completions"
    assert auth == "Bearer test-hub"
    assert (
        payload["model"] == "qwen-plus"
        and payload["stream"]
        and payload["stream_options"]["include_usage"]
    )
    assert payload["messages"][1]["content"] == sample
    assert "enable_thinking" not in payload
    assert client.get("reports").json()[0]["mode"] == "aihubmix"
    assert client.get("reports/" + rid).json()["mode"] == "aihubmix"
    row = client.app.state.repo.attempts(rid)[0]
    assert row["provider"] == "aihubmix" and row["amount"] == 5405
    assert "test-hub" not in res.text and "test-cn" not in res.text


def test_only_templates(client):
    samples = client.get("samples").json()
    assert samples == list(SAMPLES) and len(samples) == 5
    for sample in samples:
        hub(client, sample)
    assert (
        client.post(
            "reports", json={"mode": "aihubmix", "description": SAMPLES[0] + "附加材料"}
        ).status_code
        == 403
    )
    assert len(client.get("reports").json()) == 5


def test_recheck_persisted_text(client):
    rid = hub(client)
    repo = client.app.state.repo
    with repo.engine.begin() as c:
        c.execute(
            text("UPDATE reports SET description='edited' WHERE id=:rid"), {"rid": rid}
        )
    assert invoke(client, rid).json()["error"]["code"] == "SAMPLE_ONLY"
    assert repo.attempts(rid) == []


@pytest.mark.parametrize("body", [{}, {"consent": True}, {"allow_cross_border": True}])
def test_consent(client, body):
    rid = hub(client)
    assert invoke(client, rid, body).status_code == 403
    assert not client.app.state.repo.attempts(rid)


def test_no_key_fallback(client, monkeypatch):
    monkeypatch.setenv("AIHUBMIX_API_KEY", "")
    cfg = client.get("config").json()
    assert cfg == {"real_available": True, "aihubmix_available": False}
    rid = hub(client)
    assert "NO_KEY" in invoke(client, rid).text
    assert not client.app.state.repo.attempts(rid)


def test_no_cross_route(client, monkeypatch):
    monkeypatch.setenv("MODEL_BASE_URL", "https://aihubmix.com/v1")
    with pytest.raises(ValueError):
        settings()
    assert settings("aihubmix").key.get_secret_value() == "test-hub"
    monkeypatch.setenv("MODEL_API_KEY", "")
    monkeypatch.setenv(
        "MODEL_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"
    )
    assert not settings().key.get_secret_value()


def test_auth_failure_no_switch(client, monkeypatch):
    seen = []

    async def deny(self, request):
        seen.append(request.url.host)
        return httpx.Response(401, content="sensitive detail")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", deny)
    rid = hub(client)
    for _ in range(2):
        res = invoke(client, rid)
        assert (
            "AIHubMix" in res.text
            and "AUTH" in res.text
            and "sensitive detail" not in res.text
        )
    assert seen == ["aihubmix.com", "aihubmix.com"]
    assert client.app.state.repo.attempts(rid)[0]["amount"] == HUB_RESERVE


def test_hub_budget_shared(client):
    repo = client.app.state.repo
    rid = hub(client)
    repo.claim(rid)
    assert estimated_amount("aihubmix", 131072, 4096) < HUB_RESERVE
    assert estimated_amount("aihubmix", 1, 0) == 1
    cid = repo.reserve(rid, "qwen-plus", 0)
    with repo.engine.begin() as c:
        c.execute(text("UPDATE calls SET amount=99900000 WHERE id=:cid"), {"cid": cid})
    other = client.post("reports", json={"mode": "real", "description": "new"}).json()[
        "id"
    ]
    repo.claim(other)
    with pytest.raises(Failure, match="BUDGET"):
        repo.reserve(other, "qwen-plus", 0)


def test_existing_db(tmp_path):
    repo = Repo(tmp_path / "test.db")
    with repo.engine.begin() as c:
        cfg = Config()
        cfg.set_main_option("script_location", str(ROOT / "alembic"))
        cfg.attributes["connection"] = c
        command.upgrade(cfg, "0001")
        c.execute(
            text("""INSERT INTO reports(id,owner_id,description,created,mode,status)
         VALUES('r','local','prior','2026-01-01','real','draft')""")
        )
    repo.initialize()
    assert repo.get("r").mode == "real"
    assert repo.get("r").description == "prior"


def test_configuration_isolation(tmp_path, monkeypatch):
    from dotenv import dotenv_values

    (tmp_path / "backend").mkdir()
    script = tmp_path / "scripts" / "configure.py"
    script.parent.mkdir()
    script.write_text((ROOT.parent / "scripts/configure.py").read_text())
    env = tmp_path / "backend" / ".env"
    env.write_text("MODEL_API_KEY=short-test\n")
    monkeypatch.setattr(sys, "argv", [str(script), "--aihubmix"])
    with (
        patch("getpass.getpass", return_value="fake-hub-testing"),
        patch.object(sys.stdin, "isatty", return_value=True),
    ):
        runpy.run_path(str(script), run_name="__main__")
    assert dotenv_values(env) == {
        "MODEL_API_KEY": "short-test",
        "AIHUBMIX_API_KEY": "fake-hub-testing",
    }
    assert env.stat().st_mode & 0o777 == 0o600
