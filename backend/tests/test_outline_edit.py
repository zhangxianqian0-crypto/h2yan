from copy import deepcopy

import pytest
from app.chapter_store import ChapterStore
from app.main import make_app
from app.samples import SAMPLES
from app.schemas import Create, Failure
from app.services import chapters
from app.services.outline import demo, parse
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path, monkeypatch):
    async def no_delay(_):
        pass

    monkeypatch.setattr(chapters.asyncio, "sleep", no_delay)
    with TestClient(
        make_app(tmp_path / "test.db"),
        base_url="http://localhost/api/v1/reports/",
        headers={"X-Local-UI": "1", "Idempotency-Key": "outline-edit-00001"},
    ) as c:
        yield c


def seed(c, mode="demo"):
    repo = c.app.state.repo
    r = repo.create(Create(mode=mode, description=SAMPLES[0]))
    repo.claim(r.id)
    repo.finish(r.id, parse("".join(demo(r.description)), r.description))
    chapters = c.get(r.id).json()["result"]["chapters"]
    chapters[0] = {"title": "研究背景", "items": ["市场概况", "新材料工艺"]}
    chapters[1]["items"] = [f"研究方向{i}" for i in range(6)]
    return r.id, {"chapters": chapters, "revision": 0}


def test_local_revision_and_approval(client):
    rid, edit = seed(client)
    store = ChapterStore(client.app.state.repo, rid)
    old = store.ready()
    response = client.post(rid + "/outline", json=edit)
    assert response.status_code == 200
    assert response.json()["revision"] == 1
    assert client.get(rid).json()["result"]["chapters"] == edit["chapters"]
    assert client.post(rid + "/outline", json=edit).json() == response.json()
    with pytest.raises(Failure):
        store.approve(old)
    client.headers["Idempotency-Key"] = "outline-edit-00002"
    assert client.post(rid + "/outline", json=edit).status_code == 409
    url = rid + "/chapters/confirm"
    assert client.post(url, json={"confirmed": True}).status_code == 409
    assert client.post(url, json={"confirmed": True, "revision": 1}).status_code == 202
    book = client.get(rid + "/fulltext").json()
    assert book["chapters"][0]["title"] == "研究背景"
    assert len(book["chapters"][0]["paragraphs"]) == 2
    assert len(book["chapters"][1]["paragraphs"]) == 6
    edit["revision"] = 1
    assert client.post(rid + "/outline", json=edit).status_code == 409
    assert not client.app.state.repo.attempts(rid)


def test_model_source_is_never_changed(client):
    rid, edit = seed(client, "aihubmix")
    before = client.get(rid).json()
    saved = client.post(rid + "/outline", json=edit).json()
    assert saved["mode"] == "demo" and saved["id"] != rid
    assert client.post(rid + "/outline", json=edit).json() == saved
    assert client.get(rid).json() == before
    assert len(client.get("http://localhost/api/v1/reports").json()) == 2
    assert (
        client.post(
            saved["id"] + "/chapters/confirm",
            json={
                "revision": 1,
                "confirmed": True,
                "consent": True,
                "allow_cross_border": True,
            },
        ).status_code
        == 202
    )
    assert not client.app.state.repo.attempts(saved["id"])
    assert not client.app.state.repo.attempts(rid)


def test_bad_edit(client):
    rid, edit = seed(client)
    for bad in ([], [" "], ["重复", "重复"], ["标题"] * 21, ["字" * 161]):
        data = deepcopy(edit)
        data["chapters"][0]["items"] = bad
        assert client.post(rid + "/outline", json=data).status_code == 422
    for change in (
        {"chapters": edit["chapters"][:-1]},
        {"mode": "aihubmix"},
        {"info": {}},
    ):
        assert client.post(rid + "/outline", json={**edit, **change}).status_code == 422
    assert client.get(rid).json()["revision"] == 0
