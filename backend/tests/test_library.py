import secrets
from urllib.parse import quote
from uuid import uuid4

import pytest
from app import library
from app.main import make_app
from app.samples import SAMPLES
from app.schemas import Create, Failure
from app.services import files, grounded
from app.services.outline import demo, parse
from app.workspace import digest
from fastapi.testclient import TestClient


@pytest.fixture
def desk(tmp_path, monkeypatch):
    tokens = {key: secrets.token_urlsafe() for key in ("one", "two")}
    users = {
        k: {"digest": digest(v), "name": k, "outline_provider": "aihubmix"}
        for k, v in tokens.items()
    }
    proxy = secrets.token_urlsafe()
    app = make_app(tmp_path / "reports.db", users=users, proxy_key=proxy)

    def vectors(*args, texts, **kwargs):
        return [[1.0, 0.0, 0.0] for _ in texts]

    monkeypatch.setattr(library.local_model, "infer", vectors)
    with TestClient(
        app, base_url="http://localhost/api/v1/", headers={"x-proxy-secret": proxy}
    ) as client:

        def login(owner):
            r = client.post("auth/login", json={"code": tokens[owner]})
            client.headers["x-workspace-view"] = r.json()["view"]

        login("one")
        repo = app.state.repo

        def create():
            tok = repo.context.set("one")
            r = repo.create(Create(description=SAMPLES[2], mode="real"))
            repo.claim(r.id, r.description, workspace_hub=True)
            repo.finish(r.id, parse("".join(demo(SAMPLES[2])), SAMPLES[2]))
            repo.context.reset(tok)
            return "reports/" + r.id

        yield client, login, create


def upload(c, name="研究.txt", text=b"fictional storage"):
    return c.post("library", content=text, headers={"x-filename": quote(name)})


@pytest.mark.parametrize(
    "name,content",
    [
        ("../a.txt", b"abc"),
        ("a.pdf", b"text"),
        ("a.doc", b"abc"),
        ("a.docx", b"abc"),
        ("a.exe", b"test"),
        ("a.txt", b"%PDF-1"),
        ("a.txt", b""),
        ("a.txt", b"a\x00b"),
    ],
)
def test_invalid_file(desk, name, content):
    c, _, _ = desk
    assert upload(c, name, content).status_code == 422
    assert not c.get("library").json()


def test_too_large(desk):
    c, _, _ = desk
    assert upload(c, text=b"t" * (files.LIMIT + 1)).status_code == 413
    assert not c.get("library").json()


def test_upload_search_ownership(desk):
    c, login, create = desk
    path = create()
    first = upload(c).json()["id"]
    assert upload(c).json()["id"] == first
    assert len(c.get("library").json()) == 1
    assert c.post("library/search", json={"text": "研究"}).json()[0]["doc"] == first
    login("two")
    assert not c.get("library").json()
    assert not c.post("library/search", json={"text": "研究"}).json()
    for route in ["/sources", "/citations"]:
        assert c.get(path + route).status_code == 404
    second = upload(c).json()["id"]
    assert second != first
    login("one")
    assert (
        c.put(path + "/sources", json={"ids": [second], "previous": []}).status_code
        == 404
    )
    assert not c.get(path + "/sources").json()


def test_local_only_and_citations(desk, monkeypatch):
    c, login, create = desk
    path = create()
    first = upload(c).json()["id"]
    upload(c, "unselected.txt", b"unselected")
    selection = {"ids": [first], "previous": []}
    assert c.put(path + "/sources", json=selection).status_code == 200
    assert c.put(path + "/sources", json=selection).status_code == 409
    assert (
        c.post(
            path + "/generate",
            json={
                "expected_description": SAMPLES[2],
                "authorized_hub_text": True,
                "allow_cross_border": True,
                "consent": True,
            },
        ).status_code
        == 409
    )
    url = path + "/chapters"
    auth = {"expected_count": 9, "revision": 0, "confirmed": True, "consent": True}
    assert (
        c.post(
            url + "/confirm",
            json={**auth, "allow_cross_border": True, "authorized_hub_chapters": True},
        ).status_code
        == 409
    )

    def fake(*args, shape, validate, prompt, **kwargs):
        assert (
            len(prompt[1]["素材"]) == 1
            and prompt[1]["素材"][0]["原文"] == "fictional storage"
        )
        return validate(
            {"parts": [{"source": 1, "text": "研究" + x} for x in prompt[1]["要点"]]}
        )

    monkeypatch.setattr(grounded, "infer", fake)
    assert (
        c.post(url + "/confirm", json={**auth, "local_sources": [first]}).status_code
        == 202
    )
    assert c.get(url).json()["completed"] == 9
    assert (
        c.put(path + "/sources", json={"ids": [], "previous": [first]}).status_code
        == 409
    )
    refs = c.get(path + "/citations").json()
    assert refs and all(r["doc"] == first for r in refs)
    ch = c.get(path + "/fulltext").json()["chapters"][0]
    assert "预览第1页" in ch["references"]["1"]
    ch["paragraphs"][0] = "人工改写"
    assert (
        c.put(
            url + "/1",
            json={"version": 1, "paragraphs": ch["paragraphs"]},
            headers={"idempotency-key": uuid4().hex},
        ).status_code
        == 200
    )
    refs = c.get(path + "/fulltext").json()["chapters"][0]["references"]
    assert "1" not in refs and "2" in refs
    login("two")
    assert c.get(path + "/citations").status_code == 404


def test_invalid_reference(desk, monkeypatch):
    c, _, create = desk
    path = create()
    key = upload(c).json()["id"]
    c.put(path + "/sources", json={"ids": [key], "previous": []})

    def unknown(*args, validate, **kwargs):
        return validate({"parts": [{"text": "错误来源", "source": 4}]})

    monkeypatch.setattr(grounded, "infer", unknown)
    c.post(
        path + "/chapters/confirm",
        json={
            "local_sources": [key],
            "expected_count": 9,
            "revision": 0,
            "confirmed": True,
            "consent": True,
        },
    )
    assert all(
        ch["error"] == "REFERENCE"
        for ch in c.get(path + "/chapters").json()["chapters"]
    )
    assert c.get(path + "/citations").json() == []


def test_preview_pages_and_chunks(tmp_path):
    p = tmp_path / "sample.txt"
    p.write_text("研" * 1800 + "第二页")
    pages = files.pages(p, "txt")
    assert pages[1] == "第二页"
    blocks = list(files.blocks(pages[0]))
    assert len(blocks) == 3 and sum(map(len, blocks)) == 1900
    p.write_text("   ")
    with pytest.raises(Failure):
        files.pages(p, "txt")
