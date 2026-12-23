"""Ollama is local-only. Fixed, installed model names and no cloud/proxy fallback."""

import json
import math
from time import monotonic
from uuid import uuid4

import httpx

from ..repository import now
from ..schemas import Failure

EMBED = "bge-m3:latest"
CHAT = "qwen3:4b-instruct-2507-q4_K_M"


def infer(
    repo,
    subject,
    task,
    *,
    texts=None,
    prompt=None,
    shape=None,
    validate=None,
    timeout=52,
    progress=None,
):
    model = EMBED if texts else CHAT
    uid = uuid4().hex
    with repo.engine.begin() as c:
        c.exec_driver_sql(
            "INSERT INTO local_runs(id,owner_id,subject,started,model,task,outcome) VALUES(?,?,?,?,?,?,'running')",
            (uid, repo.owner, subject, now(), model, task),
        )
    usage = [None, None, None]
    start = monotonic()
    outcome = "LOCAL_MODEL"
    try:
        with httpx.Client(
            base_url="http://127.0.0.1:11434/api/",
            trust_env=False,
            timeout=timeout,
            follow_redirects=False,
        ) as client:
            if texts:
                ret = client.post(
                    "embed",
                    json={
                        "model": model,
                        "input": texts,
                        "truncate": False,
                        "keep_alive": "15m",
                    },
                )
                ret.raise_for_status()
                data = ret.json()
                usage[:] = [data.get("prompt_eval_count"), 0, None]
                result = data["embeddings"]
                if len(result) != len(texts) or any(
                    len(v) != 1024 or not all(math.isfinite(x) for x in v)
                    for v in result
                ):
                    raise Failure("VECTOR", "未能处理资料，请稍后重试。")
            else:
                req = {
                    "model": model,
                    "format": shape,
                    "messages": [
                        {"role": "system", "content": prompt[0]},
                        {
                            "role": "user",
                            "content": json.dumps(prompt[1], ensure_ascii=False),
                        },
                    ],
                    "stream": True,
                    "think": False,
                    "keep_alive": "15m",
                    "options": {
                        "temperature": 0,
                        "num_ctx": 32768
                        if task == "optimize"
                        else 16384
                        if task in ("polish", "expand", "shorten")
                        else 8192,
                        "num_predict": 4200 if task == "optimize" else 3000,
                    },
                }
                raw = ""
                complete = False
                with client.stream("POST", "chat", json=req) as res:
                    res.raise_for_status()
                    for line in res.iter_lines():
                        if monotonic() - start > timeout:
                            raise TimeoutError()
                        obj = json.loads(line)
                        if obj.get("error"):
                            raise ValueError()
                        chunk = obj["message"]["content"]
                        if chunk and not raw:
                            usage[2] = round(1000 * (monotonic() - start))
                        raw += chunk
                        if progress and chunk:
                            progress(raw)
                        if obj.get("done"):
                            usage[:2] = [
                                obj.get("prompt_eval_count"),
                                obj.get("eval_count"),
                            ]
                            complete = obj.get("done_reason") == "stop"
                            break
                if not complete:
                    raise Failure("FORMAT", "内容生成中断，请稍后重试。")
                result = validate(json.loads(raw))
            outcome = "ok"
            return result
    except Failure as e:
        outcome = e.code
        raise
    except (TimeoutError, httpx.TimeoutException):
        outcome = "TIMEOUT"
        raise Failure(outcome, "处理超时，资料未外发。请稍后重试。", 503) from None
    except httpx.HTTPError:
        raise Failure(
            outcome, "生成服务暂不可用，请联系管理员。", 503
        ) from None
    except Exception:  # noqa: BLE001 - convert model response errors
        outcome = "FORMAT"
        raise Failure(outcome, "生成内容不完整，请重试。", 422) from None
    finally:
        with repo.engine.begin() as c:
            c.exec_driver_sql(
                "UPDATE local_runs SET outcome=?,input_tokens=?,output_tokens=?,first_ms=?,total_ms=? WHERE id=?",
                (outcome, *usage, round(1000 * (monotonic() - start)), uid),
            )
