from io import BytesIO
from pathlib import Path

import pytest
from app import export_api
from app.chapter_store import ChapterStore
from app.export_api import RequestExport, archive, download, snapshot
from app.main import make_app
from app.repository import Repo
from app.samples import SAMPLES
from app.schemas import Accept, Body, Create, Failure, Retry
from app.services.outline import demo, parse
from docx import Document
from fastapi.testclient import TestClient
from sqlalchemy import text


@pytest.fixture
def client(tmp_path):
    with TestClient(
        make_app(tmp_path / "reports.db"),
        base_url="http://localhost/api/v1/reports/",
        headers={"X-Local-UI": "1"},
    ) as c:
        yield c


def setup(repo, finish=True, *, title=None):
    report = repo.create(Create(mode="demo", description=SAMPLES[2]), local_title=title)
    repo.claim(report.id)
    repo.finish(report.id, parse("".join(demo(SAMPLES[2])), SAMPLES[2]))
    store = ChapterStore(repo, report.id)
    report = store.ready()
    for n in store.approve(report):
        a, _ = store.begin(report, n)
        if n == 4 and not finish:
            store.finish(n, a, error="TIMEOUT")
        else:
            store.finish(
                n,
                a,
                Body(
                    paragraphs=[
                        f"{n}章内容 <&> {i}"
                        for i in report.result.chapters[n - 1].items
                    ]
                ),
            )
    return store


def rewrite(store):
    rep = store.ready()
    store.queue(rep, 4, Retry(attempt=1, rewrite=True))
    a, _ = store.begin(rep, 4)
    store.finish(
        4, a, Body(paragraphs=["新版" + i for i in rep.result.chapters[3].items])
    )


def payload():
    return {"confirmed": True, "versions": [1] * 9}


def test_current_word_and_recovery(client, tmp_path):
    store = setup(client.app.state.repo)
    store.accept(2, Accept(action="confirm", version=1))
    url = store.rid + "/exports"
    before = client.post(url, json=payload()).json()
    v1 = client.get(url + "/" + before["id"]).content
    rewrite(store)
    book = client.get(store.rid + "/fulltext").json()
    assert len(book["chapters"]) == 9 and book["chapters"][3]["version"] == 2
    assert client.post(url, json=payload()).status_code == 409
    args = payload()
    args["versions"][3] = 2
    resp = client.post(url, json=args)
    assert resp.status_code == 201
    meta = resp.json()
    assert client.get(url).json() == [meta, before]
    assert store.progress().adopted == 1
    r = client.get(url + "/" + meta["id"])
    assert (
        r.headers["content-type"] == export_api.MIME
        and "attachment" in r.headers["content-disposition"]
    )
    doc = Document(BytesIO(r.content))
    assert doc.core_properties.author == "氢研 · 氢能可研报告工作台"
    assert doc.core_properties.last_modified_by == doc.core_properties.author
    assert doc.paragraphs[0].style.name == "Title"
    assert len([p for p in doc.paragraphs if p.style.name == "Heading 1"]) == 9
    assert len([p for p in doc.paragraphs if p.style.name == "Heading 2"]) == sum(
        len(ch["items"]) for ch in book["chapters"]
    )
    assert [p.text for p in doc.paragraphs[2:] if p.style.name == "Normal"] == [
        p for ch in book["chapters"] for p in ch["paragraphs"]
    ]
    assert "新版" in "".join(p.text for p in doc.paragraphs)
    assert client.get(url + "/" + before["id"]).content == v1
    repo = Repo(tmp_path / "reports.db")
    repo.initialize()
    assert download(ChapterStore(repo, store.rid), meta["id"]).body == r.content
    with repo.engine.connect() as c:
        assert (
            c.execute(
                text("SELECT count(*) FROM chapter_events WHERE event='report_export'")
            ).scalar()
            == 2
        )
        assert c.execute(text("select count(*) from calls")).scalar() == 0


def test_missing_and_incomplete(client):
    assert client.get("missing/fulltext").status_code == 404
    store = setup(client.app.state.repo, False)
    assert client.get(store.rid + "/fulltext").status_code == 409
    assert client.post(store.rid + "/exports", json=payload()).status_code == 409
    assert client.get(store.rid + "/exports").json() == []


@pytest.mark.parametrize(
    "extra,status",
    [
        ({"confirmed": False}, 403),
        ({"versions": [1] * 8}, 422),
        ({"versions": [False] * 9}, 422),
        ({"path": "anything"}, 422),
    ],
)
def test_require_confirmed_versions(client, extra, status):
    store = setup(client.app.state.repo)
    url = store.rid + "/exports"
    assert client.post(url, json={**payload(), **extra}).status_code == status
    assert client.get(url).json() == []


def test_file_access_and_corruption(client, tmp_path):
    store = setup(client.app.state.repo)
    item = archive(store, RequestExport(**payload()))
    other = ChapterStore(Repo(tmp_path / "reports.db", "other"), store.rid)
    with pytest.raises(Failure, match="NOT_FOUND"):
        download(other, item.id)
    with pytest.raises(Failure, match="NOT_FOUND"):
        snapshot(other)
    assert client.get("other/exports/" + item.id).status_code == 404
    file = Path(tmp_path / "exports" / (item.id + ".docx"))
    file.write_bytes(b"damaged")
    url = store.rid + "/exports/" + item.id
    assert client.get(url).json()["error"]["code"] == "DAMAGED"
    file.rename(tmp_path / "moved")
    assert client.get(url).json()["error"]["code"] == "MISSING"


def test_concurrent_rewrite(client, monkeypatch):
    store = setup(client.app.state.repo)
    render = export_api.word.render

    def change(data):
        rewrite(store)
        return render(data)

    monkeypatch.setattr(export_api.word, "render", change)
    assert client.post(store.rid + "/exports", json=payload()).status_code == 409
    assert client.get(store.rid + "/exports").json() == []


def test_failure_no_path_leak(client, monkeypatch):
    store = setup(client.app.state.repo)

    def fail(data):
        raise OSError("private path")

    monkeypatch.setattr(export_api.word, "render", fail)
    response = client.post(store.rid + "/exports", json=payload())
    assert response.status_code == 500 and "private path" not in response.text
    assert client.get(store.rid + "/exports").json() == []


def test_local_title_kept_separate_from_project(client):
    store = setup(client.app.state.repo, title="本机一期报告")
    book = client.get(store.rid + "/fulltext").json()
    assert book["report_title"] == "本机一期报告"
    assert book["info"]["name"] != "本机一期报告"
    url = store.rid + "/exports"
    meta = client.post(url, json=payload()).json()
    assert meta["filename"].startswith("本机一期报告-离线演示")
    doc = Document(BytesIO(client.get(url + "/" + meta["id"]).content))
    assert doc.paragraphs[0].text == "本机一期报告"
