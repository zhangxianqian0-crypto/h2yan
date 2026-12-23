import json
import secrets
from io import BytesIO
from uuid import uuid4

import pytest
from app.main import make_app
from app.samples import SAMPLES
from app.schemas import Create
from app.services import chapters
from app.services.outline import demo, parse
from app.workspace import digest
from docx import Document
from fastapi.testclient import TestClient


def login(client, code):
    resp = client.post("auth/login", json={"code": code})
    client.headers["x-workspace-view"] = resp.json()["view"]


@pytest.fixture
def writing(tmp_path, monkeypatch):
    codes = [secrets.token_urlsafe(24) for _ in range(2)]
    users = {
        user: {"name": user, "digest": digest(code), "outline_provider": "aihubmix"}
        for user, code in zip(["a", "b"], codes, strict=True)
    }
    proxy = secrets.token_urlsafe()
    app = make_app(tmp_path / "reports.db", users=users, proxy_key=proxy)
    monkeypatch.setenv("AIHUBMIX_API_KEY", "test")
    monkeypatch.setenv("MODEL_MAX_TOKENS", "4096")
    requests = []

    async def fake(cfg, description, stats, *, chapter, workspace_chapter):
        assert workspace_chapter and not description and cfg.provider == "aihubmix"
        requests.append(chapter)
        stats.update(input_tokens=100, output_tokens=80)
        yield json.dumps(
            {"paragraphs": ["分析" + x for x in chapter["本章写作要点"]]},
            ensure_ascii=False,
        )

    monkeypatch.setattr(chapters, "provider", fake)
    with TestClient(
        app, base_url="http://localhost/api/v1/", headers={"x-proxy-secret": proxy}
    ) as c:
        login(c, codes[0])
        repo = app.state.repo
        token = repo.context.set("a")
        r = repo.create(Create(description="原文不要外传", mode="real"))
        repo.claim(r.id, r.description, workspace_hub=True)
        repo.finish(r.id, parse("".join(demo(SAMPLES[0])), SAMPLES[0]))
        repo.context.reset(token)
        yield c, "reports/" + r.id, requests, codes


def permit(count=9, revision=0):
    return {
        "consent": True,
        "authorized_hub_chapters": True,
        "allow_cross_border": True,
        "expected_count": count,
        "revision": revision,
    }


def test_scope_and_revisions(writing):
    c, path, requests, codes = writing
    url = path + "/chapters"
    payload = {**permit(), "confirmed": True}
    for bad in [
        {"authorized_hub_chapters": False},
        {"consent": False},
        {"allow_cross_border": False},
        {"simulate_failure": True},
        {"expected_count": 8},
        {"revision": 9},
        {"attachment": "x"},
    ]:
        assert c.post(url + "/confirm", json={**payload, **bad}).status_code in (
            403,
            409,
            422,
        )
    assert not requests
    assert c.post(url + "/confirm", json=payload).status_code == 202
    assert c.post(url + "/confirm", json=payload).status_code == 409
    assert len(requests) == 9
    progress = c.get(url).json()
    assert progress["completed"] == 9
    accept = {"action": "confirm", "version": 1}
    assert c.post(url + "/1/accept", json=accept).json()["adopted"] == 1
    e = url + "/1"
    edit = {
        "version": 1,
        "paragraphs": [
            "人工修订内容" + str(i)
            for i in range(len(progress["chapters"][0]["paragraphs"]))
        ],
    }
    headers = {"Idempotency-Key": uuid4().hex}
    assert (
        c.put(e, json={**edit, "paragraphs": ["仅一段"]}, headers=headers).status_code
        == 422
    )
    for _ in range(2):
        p = c.put(e, json=edit, headers=headers).json()
        assert (
            p["chapters"][0]["edited"]
            and p["chapters"][0]["version"] == 2
            and p["adopted"] == 0
        )
    assert (
        c.put(e, json=edit, headers={"Idempotency-Key": uuid4().hex}).status_code == 409
    )
    assert (
        c.post(e + "/accept", json={"version": 2, "action": "next"}).status_code == 409
    )
    assert (
        c.post(e + "/accept", json={"version": 2, "action": "confirm"}).json()[
            "adopted"
        ]
        == 1
    )
    assert c.get(e + "/versions").json()[0]["edited"]
    assert len(requests) == 9
    export = path + "/exports"
    snapshot = {"versions": [1] * 9, "confirmed": True}
    assert c.post(export, json=snapshot).status_code == 409
    snapshot["versions"][0] = 2
    result = c.post(export, json=snapshot).json()
    file = export + "/" + result["id"]
    binary = c.get(file).content
    assert any("人工修订内容" in p.text for p in Document(BytesIO(binary)).paragraphs)
    retry = {**permit(1), "attempt": 1, "version": 1, "rewrite": True}
    assert c.post(e + "/retry", json=retry).status_code == 409
    assert c.post(e + "/retry", json={**retry, "version": 2}).status_code == 202
    assert (
        len(requests) == 10
        and "人工修订" not in str(requests)
        and "原文不要外传" not in str(requests)
    )
    assert c.get(url).json()["adopted"] == 0
    assert c.get(file).content == binary
    login(c, codes[1])
    for target in [url, e + "/versions", path + "/fulltext", file]:
        assert c.get(target).status_code == 404
    assert c.get(export).status_code == 404
    assert c.put(e, json=edit, headers=headers).status_code == 404
    assert c.post(export, json=snapshot).status_code == 404


def test_section_count_matches_approved_outline(writing):
    c, path, requests, _ = writing
    outline = c.get(path).json()["result"]["chapters"]
    for i, n in enumerate([1, 2, 3, 4, 5, 6, 20]):
        outline[i]["items"] = ["调研要点" + chr(65 + j) for j in range(n)]
    assert (
        c.post(
            path + "/outline",
            json={"revision": 0, "chapters": outline},
            headers={"Idempotency-Key": uuid4().hex},
        ).status_code
        == 200
    )
    assert (
        c.post(
            path + "/chapters/confirm", json={**permit(revision=1), "confirmed": True}
        ).status_code
        == 202
    )
    assert len(requests) == 9
    full = c.get(path + "/fulltext").json()
    assert all(
        len(ch["paragraphs"]) == len(outline[i]["items"])
        for i, ch in enumerate(full["chapters"])
    )
    assert (
        c.post(
            path + "/exports", json={"confirmed": True, "versions": [1] * 9}
        ).status_code
        == 201
    )


def test_whole_batch_budget(writing):
    c, path, requests, _ = writing
    with c.app.state.repo.engine.begin() as db:
        db.exec_driver_sql(
            """INSERT INTO calls(id,owner_id,report_id,month,started,model,attempt,amount,outcome,input_tokens,output_tokens)
            VALUES('test','a',?,'2026-12','test','test',0,3300000,'ok',100,80)""",
            (path.split("/")[-1],),
        )
    r = c.post(path + "/chapters/confirm", json={**permit(), "confirmed": True})
    assert r.json()["error"]["code"] == "BUDGET"
    assert not requests and c.get(path + "/chapters").json()["state"] == "unconfirmed"


def test_unknown_usage_blocks_later_requests(writing, monkeypatch):
    import httpx

    c, path, requests, _ = writing

    async def lost(*args, **kwargs):
        requests.append(kwargs["chapter"])
        yield "{"
        raise httpx.ReadError("simulated disconnect")

    monkeypatch.setattr(chapters, "provider", lost)
    url = path + "/chapters"
    assert (
        c.post(url + "/confirm", json={**permit(), "confirmed": True}).status_code
        == 202
    )
    progress = c.get(url).json()
    assert progress["chapters"][0]["error"] == "NETWORK"
    assert {ch["error"] for ch in progress["chapters"][1:]} == {"UNSETTLED"}
    response = c.post(
        url + "/1/retry",
        json={**permit(1), "attempt": 1, "version": 0, "rewrite": False},
    )
    assert response.json()["error"]["code"] == "UNSETTLED"
    assert len(requests) == 1


def test_adoption_by_version(writing):
    c, path, requests, _ = writing
    url = path + "/chapters"
    assert (
        c.post(url + "/confirm", json={**permit(), "confirmed": True}).status_code
        == 202
    )
    for n in [1, 1, 2, 3, 4, 5, 6, 7]:
        p = c.post(f"{url}/{n}/accept", json={"version": 1, "action": "confirm"}).json()
        assert p["adopted"] == n
    assert p["rate"] > 0.7 and len(requests) == 9


def test_capacity_before_lock(writing, monkeypatch):
    c, path, requests, _ = writing
    monkeypatch.setenv("MODEL_MAX_TOKENS", "256")
    url = path + "/chapters"
    r = c.post(url + "/confirm", json={**permit(), "confirmed": True})
    assert r.status_code == 422 and r.json()["error"]["code"] == "CAPACITY"
    assert not requests and not c.get(url).json()["confirmed"]
