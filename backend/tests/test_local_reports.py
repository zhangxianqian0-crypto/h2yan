import sqlite3

import pytest
from app.main import make_app
from app.samples import SAMPLES
from fastapi.testclient import TestClient


def local(db):
    return TestClient(
        make_app(db),
        base_url="http://localhost/api/v1/",
        headers={"X-Local-UI": "1", "Idempotency-Key": "save-locally-0001"},
    )


@pytest.mark.parametrize(
    "description,name,expected",
    [
        (SAMPLES[0], "", "风光互补绿氢项目"),
        (SAMPLES[2], "   ", "宁夏绿氢储运项目"),
        ("建设沿海制氢工程，采用电解水制氢。", "一期可研", "一期可研"),
        ("拟建一个加氢站，日供氢500千克。", "", "一个加氢站"),
    ],
)
def test_local_save(tmp_path, description, name, expected):
    db = tmp_path / "test.db"
    payload = {"description": description, "name": name}
    with local(db) as c:
        created = c.post("local-reports", json=payload)
        assert created.status_code == 201
        report = created.json()
        assert report["name"] == expected and report["mode"] == "demo"
        assert report["status"] == "draft" and not report["result"]
        assert c.post("local-reports", json=payload).json() == report
        assert (
            c.post("local-reports", json={**payload, "name": "变更"}).status_code == 409
        )
    with local(db) as c:
        assert [r["name"] for r in c.get("reports").json()] == [expected]
        url = "reports/" + report["id"]
        assert c.get(url).json() == report
        assert c.post(
            url + "/generate", json={"consent": True, "allow_cross_border": True}
        ).text.endswith("\n\n")
        assert c.get(url).json()["status"] == "ready"
        assert c.get("reports").json()[0]["name"] == expected
    with sqlite3.connect(db) as con:
        assert con.execute("SELECT count(*) FROM calls").fetchone() == (0,)


def test_local_only_fields(tmp_path):
    with local(tmp_path / "test.db") as c:
        for extra in (
            {"description": "  "},
            {"name": "X" * 121},
            {"mode": "aihubmix"},
            {"mode": "real"},
            {"consent": True},
        ):
            assert (
                c.post(
                    "local-reports", json={"description": "项目", **extra}
                ).status_code
                == 422
            )
        assert c.get("reports").json() == []
