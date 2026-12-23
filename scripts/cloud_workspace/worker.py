"""Outbound only. Keep metering metadata on this Mac, never persist cloud text here."""

import base64
import fcntl
import json
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import httpx

ROOT = Path(__file__).resolve().parents[2]
HOME = ROOT / "data/cloud-workspace"
HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
sys.path.insert(0, str(ROOT / "backend"))
BASE = os.getenv("WORK_ENDPOINT", "")


def read():
    if not BASE.startswith("https://") or not os.getenv("WORKER_TOKEN"):
        raise SystemExit("请设置工作台 HTTPS 地址和任务服务凭据。")
    return {"worker": os.environ["WORKER_TOKEN"], "stop": int(os.environ["WORK_STOP"])}


from app import assistant
from app.repository import Repo
from app.schemas import EditedOutline, Failure, Progress
from app.services import grounded, word

LOCAL = "http://127.0.0.1:3094/h2yan-work"


def execute(repo, j):
    if j["kind"] == "export":
        book = word.FullText.model_validate(j["book"])
        assert len(book.chapters) == 9
        return base64.b64encode(word.render(book)).decode("ascii")
    report = SimpleNamespace(id=j["id"], description=j["description"], source_ids=[])
    if j["kind"] == "outline":
        return grounded.plan(repo, report)[1].model_dump()
    report.result = EditedOutline.model_validate(j["result"])
    if j["kind"] == "chapter":
        return grounded.chapter(repo, report, j["n"])[0].paragraphs
    if j["kind"] == "assistant":
        data = assistant.Request.model_validate(j["input"])
        progress = Progress.model_validate(j["progress"])
        assistant.check_versions(data, progress)
        if data.action == "optimize":
            return assistant.optimize(repo, report, progress).model_dump()
        if data.action in ("polish", "expand", "shorten"):
            return assistant.revise(repo, report, data, progress).model_dump()
    raise ValueError("invalid operation")


def run(test=False):
    x = json.loads((HOME / ".local").read_text()) if test else read()
    url = LOCAL if test else BASE
    lock = (HOME / ("local.lock" if test else "worker.lock")).open("a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit("领取服务已在运行") from None
    path = HOME / ("local-meter.db" if test else "meter.db")
    repo = Repo(path, owner="work", internal_text=True)
    repo.initialize()
    print("任务服务已启动", flush=True)
    active = time.time() + 180
    with httpx.Client(
        timeout=20,
        trust_env=False,
        follow_redirects=False,
        headers={"X-H2-Worker": x["worker"]},
    ) as c:

        def send(payload):
            r = c.post(url, json=payload)
            if r.status_code == 410:
                raise SystemExit("访问权限已到期")
            if r.status_code == 409:
                return {}
            if not r.is_success:
                raise ConnectionError(r.status_code)
            return r.json()

        while time.time() < x["stop"]:
            try:
                j = send({"op": "claim"})
                if j.get("empty"):
                    time.sleep(2 if time.time() < active else 30)
                    continue
                ret = {"op": "finish", "id": j["id"], "lease": j["lease"]}
                print("领取", j["kind"], j.get("n", ""), flush=True)
                try:
                    if j.get("lost"):
                        ret["error"] = "INTERRUPTED"
                    else:
                        ret["value"] = execute(repo, j)
                except Failure as e:
                    ret["error"] = e.code
                except Exception as e:  # noqa: BLE001 - report only safe metadata across the process boundary
                    print("处理未完成", type(e).__name__, flush=True)
                    ret["error"] = "LOCAL_MODEL"
                for i in range(3):
                    if time.time() >= x["stop"]:
                        return
                    try:
                        result = send(ret)
                        print(
                            "回执",
                            ret.get("error", "完成")
                            if result.get("ok")
                            else "任务已变化",
                            flush=True,
                        )
                        break
                    except (httpx.HTTPError, ConnectionError):
                        if i == 2:
                            raise
                        time.sleep(3)
                del ret, j
                if "--once" in sys.argv:
                    return
                active = time.time() + 120
            except (httpx.HTTPError, ConnectionError, KeyError, ValueError) as exc:
                print("暂时无法领取", type(exc).__name__, flush=True)
                time.sleep(25)


if __name__ == "__main__":
    run("--local" in sys.argv)
