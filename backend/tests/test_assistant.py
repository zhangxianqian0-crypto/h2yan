import secrets
from uuid import uuid4

import pytest
from app import assistant
from app.chapter_store import ChapterStore
from app.main import make_app
from app.repository import Repo
from app.samples import SAMPLES
from app.schemas import Body, Create, Failure
from app.services.outline import demo, parse
from app.workspace import digest
from fastapi.testclient import TestClient


@pytest.fixture
def desk(tmp_path, monkeypatch):
    db = tmp_path / "reports.db"
    codes = {k: secrets.token_urlsafe() for k in ("lin", "chen")}
    users = {
        k: {"digest": digest(v), "name": k, "outline_provider": "aihubmix"}
        for k, v in codes.items()
    }
    key = secrets.token_urlsafe()

    def fake(repo, subject, task, *, validate, **kwargs):
        if task == "optimize":
            return validate(
                {
                    "changes": [
                        {
                            "position": str(n) + ".1",
                            "text": "修订后的表述",
                            "reason": "简化",
                        }
                        for n in (1, 2)
                    ]
                }
            )
        return validate({"text": "核查资料", "reason": "简化"})

    monkeypatch.setattr(assistant, "infer", fake)
    with TestClient(
        make_app(db, users=users, proxy_key=key),
        base_url="http://localhost/api/v1/",
        headers={"x-proxy-secret": key},
    ) as c:

        def login(owner):
            c.headers["x-workspace-view"] = c.post(
                "auth/login", json={"code": codes[owner]}
            ).json()["view"]

        login("lin")
        repo = Repo(db, "lin")
        r = repo.create(Create(description=SAMPLES[2], mode="demo"))
        repo.claim(r.id)
        repo.finish(r.id, parse("".join(demo(SAMPLES[2])), SAMPLES[2]))
        store = ChapterStore(repo, r.id)
        report = store.ready()
        store.approve(report)
        for n, ch in enumerate(report.result.chapters, 1):
            a, _ = store.begin(report, n)
            store.finish(
                n,
                a,
                body=Body(
                    paragraphs=["需认真核实资料。项目情况有待核对。" for _ in ch.items]
                ),
            )
        yield c, login, "reports/" + r.id
        repo.engine.dispose()


ONE = {"action": "polish", "versions": [1], "offset": 1, "selected": "认真核实资料"}
ALL = {"action": "optimize", "versions": [1] * 9, "confirmed": True}


def start(c, p, data, key=None):
    return c.post(
        p + "/assistant", json=data, headers={"Idempotency-Key": key or uuid4().hex}
    )


def decide(c, p, t, decision="apply"):
    return c.post(
        p + "/assistant/" + t["id"] + "/decision", json={"decision": decision}
    )


def chapters(c, p):
    return c.get(p + "/chapters").json()["chapters"]


def test_conflict(desk):
    c, _, p = desk
    key = uuid4().hex
    t = start(c, p, ONE, key).json()
    assert start(c, p, ONE, key).json()["id"] == t["id"]
    assert start(c, p, ALL, key).status_code == 409
    old = start(c, p, ALL).json()
    assert chapters(c, p)[0]["version"] == 1
    for _ in range(2):
        assert decide(c, p, t).json()["state"] == "applied"
    assert decide(c, p, old).status_code == 409
    first, second, *_ = chapters(c, p)
    assert first["version"] == 2 and first["paragraphs"][0].startswith("需核查资料。")
    assert second["version"] == 1


def test_private(desk):
    c, login, p = desk
    t = start(c, p, ALL).json()
    login("chen")
    for resp in (
        c.get(p + "/assistant"),
        decide(c, p, t),
        start(c, p, ONE),
        c.post(p + "/copy", json={"n": 1}),
    ):
        assert resp.status_code == 404
    login("lin")
    assert decide(c, p, t, "discard").json()["state"] == "discarded"
    assert decide(c, p, t).status_code == 409
    assert chapters(c, p)[0]["version"] == 1


def test_full(desk):
    c, _, p = desk
    assert start(c, p, ALL | {"confirmed": False}).status_code == 403
    assert start(c, p, ONE | {"offset": 0}).status_code == 409
    assert decide(c, p, start(c, p, ALL).json()).status_code == 200
    assert [ch["version"] for ch in chapters(c, p)] == [2, 2] + [1] * 7
    assert c.get("reports").json()[0]["writing"] == "已优化"
    for n in (0, 1):
        assert c.post(p + "/copy", json={"n": n}).json() == {"ok": True}
    assert decide(c, p, start(c, p, ONE | {"n": 3}).json()).status_code == 200
    assert c.get("reports").json()[0]["writing"] == "内容已生成"


def test_no_evidence(desk):
    c, _, p = desk
    start(c, p, {"action": "ask", "question": "项目规模？"})
    answer = c.get(p + "/assistant").json()[0]["output"]
    assert answer["evidence"] is None and "没有找到" in answer["answer"]


@pytest.mark.parametrize(
    "bad", ["投资60万元待补充", "投资50万元合理", "投资50万元待补充[1]", ""]
)
def test_guard(bad):
    with pytest.raises(Failure):
        assistant.validate_change("投资50万元待补充", bad)


def test_atomic_batch(desk, monkeypatch):
    c, _, p = desk
    t = start(c, p, ALL).json()
    edit = ChapterStore.edit

    def fail_later(self, n, *args, **kwargs):
        if n == 2:
            raise Failure("CONFLICT", "第二章已变化", 409)
        return edit(self, n, *args, **kwargs)

    monkeypatch.setattr(ChapterStore, "edit", fail_later)
    assert decide(c, p, t).status_code == 409
    assert [ch["version"] for ch in chapters(c, p)] == [1] * 9
    assert c.get(p + "/assistant").json()[0]["state"] == "ready"


def test_failed_task_does_not_write(desk, monkeypatch):
    c, _, p = desk

    def fail(*args, **kwargs):
        raise Failure("TIMEOUT", "本机超时", 503)

    monkeypatch.setattr(assistant, "infer", fail)
    t = start(c, p, ONE).json()
    assert c.get(p + "/assistant").json()[0]["state"] == "failed"
    assert decide(c, p, t).status_code == 409
    assert chapters(c, p)[0]["version"] == 1


def test_answer_restricted_to_linked_sources(monkeypatch):
    from types import SimpleNamespace

    report = SimpleNamespace(id="r", source_ids=["linked"])

    def search(repo, question, ids, rid, limit):
        assert ids == ["linked"]
        return [
            assistant.Hit(
                id="x",
                doc="linked",
                name="说明",
                kind="txt",
                page=1,
                passage="计划研究储存",
                page_text="计划研究储存",
            )
        ]

    def fake(*args, validate, **kwargs):
        return validate({"source": 1, "answer": "投资500万元"})

    monkeypatch.setattr(assistant, "search", search)
    monkeypatch.setattr(assistant, "infer", fake)
    with pytest.raises(Failure, match="REFERENCE"):
        assistant.answer(None, report, "投资金额？")
