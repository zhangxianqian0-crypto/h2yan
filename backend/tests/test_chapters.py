import json

import pytest
from app.chapter_store import ChapterStore
from app.main import make_app
from app.repository import Repo
from app.samples import SAMPLES
from app.schemas import Accept, Create, Failure
from app.services import chapters as service
from app.services.outline import demo, parse
from fastapi.testclient import TestClient
from sqlalchemy import text


def setup_report(repo, mode="demo", desc=SAMPLES[2]):
    r = repo.create(Create(description=desc, mode=mode))
    repo.claim(r.id)
    repo.finish(r.id, parse("".join(demo(desc)), desc))
    return r.id


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AIHUBMIX_API_KEY", "test")
    monkeypatch.setenv("MODEL_API_KEY", "")

    async def no_sleep(_):
        return

    async def deny(*args, **kwargs):
        raise AssertionError("unexpected request")
        yield ""

    monkeypatch.setattr(service, "provider", deny)
    monkeypatch.setattr(service.asyncio, "sleep", no_sleep)
    with TestClient(
        make_app(tmp_path / "test.db"),
        base_url="http://localhost/api/v1/reports/",
        headers={"X-Local-UI": "1"},
    ) as c:
        yield c


def begin(c, fail=False):
    rid = setup_report(c.app.state.repo)
    path = rid + "/chapters"
    res = c.post(path + "/confirm", json={"confirmed": True, "simulate_failure": fail})
    assert res.status_code == 202 and res.json()["state"] == "generating"
    return path


def test_draft_and_approval(client):
    rid = client.app.state.repo.create(Create(description="草稿", mode="demo")).id
    assert (
        client.post(rid + "/chapters/confirm", json={"confirmed": True}).status_code
        == 409
    )
    path = setup_report(client.app.state.repo) + "/chapters"
    assert client.get(path).json()["state"] == "unconfirmed"
    assert client.post(path + "/confirm", json={"confirmed": False}).status_code == 403
    assert client.post(path + "/1/retry", json={"attempt": 1}).status_code == 409
    assert (
        client.post(
            path + "/1/accept", json={"action": "next", "version": 1}
        ).status_code
        == 409
    )
    assert (
        client.post(
            path + "/confirm", json={"confirmed": True, "outline": "injected"}
        ).status_code
        == 422
    )


def test_one_failure_retry(client):
    path = begin(client, True)
    before = client.get(path).json()
    assert before["completed"] == 8 and before["failed"] == 1 and before["rate"] is None
    assert before["chapters"][3]["error"] == "DEMO_FAILURE"
    assert client.post(path + "/confirm", json={"confirmed": True}).status_code == 409
    assert client.post(path + "/4/retry", json={"attempt": 1}).status_code == 202
    result = client.get(path).json()
    assert result["completed"] == 9 and result["rate"] == 0
    assert result["state"] == "complete" and result["chapters"][3]["attempt"] == 2
    for k in [0, 1, 2, 4, 5, 6, 7, 8]:
        assert result["chapters"][k] == before["chapters"][k]


def test_versions_and_rate(client):
    path = begin(client)
    for n in range(1, 8):
        for _ in range(2):
            data = client.post(
                f"{path}/{n}/accept",
                json={"version": 1, "action": "next" if n == 2 else "confirm"},
            ).json()
            assert data["adopted"] == n
    assert data["rate"] == 0.7778
    assert client.post(path + "/2/retry", json={"attempt": 1}).status_code == 403
    assert (
        client.post(path + "/2/retry", json={"attempt": 1, "rewrite": True}).status_code
        == 202
    )
    assert (
        client.post(path + "/2/retry", json={"attempt": 1, "rewrite": True}).status_code
        == 409
    )
    assert (
        client.post(
            path + "/2/accept", json={"version": 1, "action": "confirm"}
        ).status_code
        == 409
    )
    assert client.get(path).json()["rate"] == 0.6667
    assert [v["version"] for v in client.get(path + "/2/versions").json()] == [2, 1]
    with client.app.state.repo.engine.connect() as conn:
        assert (
            conn.execute(
                text(
                    "SELECT count(*) FROM chapter_events WHERE event='chapter_confirm'"
                )
            ).scalar()
            == 7
        )


@pytest.mark.parametrize("n", [0, 10, -1])
def test_bad_number(client, n):
    path = setup_report(client.app.state.repo) + "/chapters"
    assert client.get(f"{path}/{n}/versions").status_code == 422


def test_authorization(client):
    path = setup_report(client.app.state.repo, "aihubmix") + "/chapters"
    for obj in [
        {"confirmed": True},
        {"confirmed": True, "consent": True},
        {
            "confirmed": True,
            "consent": True,
            "allow_cross_border": True,
            "simulate_failure": True,
        },
    ]:
        assert client.post(path + "/confirm", json=obj).status_code == 403
    rid = setup_report(client.app.state.repo, "aihubmix", "自定义描述")
    assert (
        client.post(
            rid + "/chapters/confirm",
            json={"confirmed": True, "consent": True, "allow_cross_border": True},
        ).status_code
        == 403
    )
    assert client.get(path).json()["confirmed"] is None


def test_no_key(client):
    path = setup_report(client.app.state.repo, "real") + "/chapters"
    assert (
        client.post(
            path + "/confirm", json={"confirmed": True, "consent": True}
        ).status_code
        == 503
    )
    assert client.get(path).json()["confirmed"] is None


def test_isolation_and_restart(tmp_path):
    db = tmp_path / "db"
    repo = Repo(db)
    repo.initialize()
    rid = setup_report(repo)
    store = ChapterStore(repo, rid)
    other = ChapterStore(Repo(db, "other"), rid)
    with pytest.raises(Failure, match="NOT_FOUND"):
        other.progress()
    r = store.ready()
    store.approve(r)
    with pytest.raises(Failure, match="CONFLICT"):
        store.queue(r)
    a, _ = store.begin(r, 1)
    store.finish(1, a, service.Body(paragraphs=["a", "b", "c"]))
    store.accept(1, Accept(action="confirm", version=1))
    store.begin(r, 2)
    repo.engine.dispose()
    reboot = Repo(db)
    reboot.initialize()
    store = ChapterStore(reboot, rid)
    state = store.progress()
    assert state.confirmed and state.chapters[0].accepted
    assert state.chapters[1].error == "INTERRUPTED"
    assert store.queue(store.ready()) == list(range(3, 10))
    with pytest.raises(Failure, match="CONFLICT"):
        store.queue(r)


@pytest.mark.parametrize(
    "raw,code",
    [
        ("x", "FORMAT"),
        ('{"paragraphs":["a","b","a"]}', "QUALITY"),
        ('{"paragraphs":["a","b","价值99万元"]}', "UNGROUNDED"),
        ('{"paragraphs":["a","b","见[1]"]}', "REFERENCE"),
    ],
)
def test_output_guard(raw, code):
    with pytest.raises(Failure, match=code):
        service.parse_body(
            raw, ["x", "y", "z"], parse("".join(demo(SAMPLES[2])), SAMPLES[2]).info
        )


def test_real_contract_and_failed_rewrite(client, monkeypatch):
    received = []

    async def fake(cfg, description, stats, *, chapter):
        received.append(chapter)
        stats.update(input_tokens=500, output_tokens=800)
        if len(received) == 10:
            yield "invalid"
            return
        yield json.dumps(
            {"paragraphs": ["正文不可传出" + v for v in chapter["本章写作要点"]]},
            ensure_ascii=False,
        )

    monkeypatch.setattr(service, "provider", fake)
    repo = client.app.state.repo
    rid = setup_report(repo, "aihubmix")
    path = rid + "/chapters"
    permission = {"consent": True, "allow_cross_border": True}
    assert (
        client.post(
            path + "/confirm", json={**permission, "confirmed": True}
        ).status_code
        == 202
    )
    assert len(received) == 9 and "正文不可传出" not in str(received)
    assert len(received[8]["已完成的其他章节标题"]) == 8
    assert client.get(path).json()["completed"] == 9
    client.post(path + "/1/accept", json={"action": "confirm", "version": 1})
    client.post(path + "/1/retry", json={**permission, "attempt": 1, "rewrite": True})
    item = client.get(path).json()["chapters"][0]
    assert item["version"] == 1 and item["accepted"] and item["error"] == "FORMAT"
    assert len(repo.attempts(rid)) == 10
    assert repo.attempts(rid)[-1]["chapter_no"] == 1
    assert len(received[9]["已完成的其他章节标题"]) == 8
