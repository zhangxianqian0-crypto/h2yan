import asyncio
import json
import re
from time import monotonic

import httpx
from sqlalchemy.exc import SQLAlchemyError

from ..config import ROOT
from ..samples import SAMPLES
from ..schemas import Failure
from .outline import demo, parse

PROMPT = (ROOT / "app/services/prompts/outline-v1.txt").read_text()
RETRY = {"FORMAT", "NETWORK", "LIMIT"}


async def provider(
    cfg,
    description,
    stats,
    *,
    chapter=None,
    authorized_text=None,
    workspace_chapter=False,
):
    authorized_outline = chapter is None and authorized_text == description
    if (
        cfg.provider == "aihubmix"
        and not authorized_outline
        and not (workspace_chapter and chapter is not None and description == "")
        and description not in SAMPLES
    ):
        raise Failure("SAMPLE_ONLY", "仅可提交内置虚构样例。", 403)
    system = PROMPT
    user = description
    if chapter is not None:
        system = (ROOT / "app/services/prompts/chapter-v1.txt").read_text()
        user = json.dumps(chapter, ensure_ascii=False)
    payload = {
        "model": cfg.name,
        "stream": True,
        "enable_thinking": False,
        "stream_options": {"include_usage": True},
        "temperature": cfg.temperature,
        "max_tokens": cfg.tokens,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    if cfg.provider == "aihubmix":
        payload.pop("enable_thinking")
    headers = {"Authorization": "Bearer " + cfg.key.get_secret_value()}
    async with (
        httpx.AsyncClient(timeout=cfg.timeout, trust_env=False) as client,
        client.stream(
            "POST", cfg.url + "/chat/completions", headers=headers, json=payload
        ) as r,
    ):
        if r.status_code in (401, 403):
            if cfg.provider == "aihubmix":
                raise Failure("AUTH", "AIHubMix 服务暂不可用，请联系管理员。")
            raise Failure("AUTH", "生成服务暂不可用，请联系管理员。")
        if r.status_code == 429:
            raise Failure("LIMIT", "服务繁忙或额度不足，请稍后再试。")
        if r.status_code >= 500:
            raise Failure("NETWORK", "生成服务暂不可用。")
        if r.status_code != 200:
            raise Failure("PROVIDER", "生成服务暂不可用，请联系管理员。")
        complete = False
        async for line in r.aiter_lines():
            if not line.startswith("data:"):
                continue
            part = line[5:].strip()
            if part == "[DONE]":
                if not complete:
                    break
                return
            packet = json.loads(part)
            if "error" in packet:
                raise Failure("PROVIDER", "暂时无法生成大纲，请稍后重试。")
            if re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", str(packet.get("id", ""))):
                stats["request_id"] = packet["id"]
            usage = packet.get("usage")
            if usage and all(
                type(usage.get(k)) is int and 0 <= usage[k] < 10**7
                for k in ("prompt_tokens", "completion_tokens")
            ):
                stats.update(
                    input_tokens=usage["prompt_tokens"],
                    output_tokens=usage["completion_tokens"],
                )
            for choice in packet.get("choices", []):
                if choice.get("finish_reason") == "stop":
                    complete = True
                chunk = choice.get("delta", {}).get("content")
                if chunk:
                    yield chunk
        raise Failure("INCOMPLETE", "生成中断，已保留项目描述。")


def event(kind, data):
    return "event: " + kind + "\ndata: " + json.dumps(data, ensure_ascii=False) + "\n\n"


async def generate(repo, report, cfg, *, authorized_text=None):
    rid = report.id
    saved = False
    failure = Failure("INTERRUPTED", "生成中断，请重试。")
    try:
        if report.mode == "demo":
            raw = ""
            for piece in demo(report.description):
                raw += piece
                yield event("chunk", {"text": piece})
                await asyncio.sleep(0.085)
            result = parse(raw, report.description)
        else:
            extra = {}
            if authorized_text is not None:
                if report.mode != "real" or authorized_text != report.description:
                    raise Failure("CONFLICT", "需求与确认内容不一致。")
                extra["authorized_text"] = authorized_text
            expected = "aihubmix" if extra or report.mode == "aihubmix" else "bailian"
            if cfg is None or cfg.provider != expected:
                raise Failure("CONFIG", "服务平台与任务不符，已停止调用。")
            if not cfg.key.get_secret_value().strip():
                raise Failure("NO_KEY", "生成服务暂不可用，请联系管理员。")
            for attempt in range(cfg.retries + 1):
                if attempt:
                    await asyncio.sleep(0.4)
                    yield event("chunk", {"text": "", "reset": True})
                cid = repo.reserve(rid, cfg.name, attempt)
                start = monotonic()
                stats = {
                    "request_id": None,
                    "input_tokens": None,
                    "output_tokens": None,
                    "first_ms": None,
                }
                outcome = "INTERRUPTED"
                raw = ""
                try:
                    async with asyncio.timeout(cfg.timeout):
                        async for piece in provider(
                            cfg, report.description, stats, **extra
                        ):
                            if not raw:
                                stats["first_ms"] = round(1000 * (monotonic() - start))
                            raw += piece
                            if len(raw) > 24000:
                                raise Failure("FORMAT", "生成内容过长，请精简项目描述。")
                            yield event("chunk", {"text": piece})
                    result = parse(raw, report.description)
                    outcome = "ok"
                    break
                except Failure as exc:
                    failure = exc
                except (TimeoutError, httpx.TimeoutException):
                    failure = Failure("TIMEOUT", "生成超时，已暂停。")
                except httpx.RequestError:
                    failure = Failure("NETWORK", "连接异常，请稍后重试。")
                except Exception:  # noqa: BLE001 - normalize vendor and initialization failures
                    failure = Failure("CLIENT", "生成服务暂不可用，请联系管理员。")
                finally:
                    if outcome != "ok":
                        outcome = failure.code
                    stats["total_ms"] = round(1000 * (monotonic() - start))
                    repo.settle(cid, stats, outcome)
                if (
                    attempt >= cfg.retries
                    or failure.code not in RETRY
                    or (raw and stats["input_tokens"] is None)
                ):
                    raise failure
        repo.finish(rid, result=result)
        saved = True
        yield event("done", repo.get(rid).model_dump())
        return
    except Failure as exc:
        failure = exc
    except Exception:  # noqa: BLE001 - SSE must terminate with an error event
        failure = Failure("INTERNAL", "处理失败，未完成的任务可稍后重试。")
    finally:
        if not saved:
            try:
                repo.finish(rid, error=failure.code)
            except (SQLAlchemyError, OSError):
                failure = Failure("STORAGE", "存储异常，请重启服务并检查任务状态。")
    yield event("error", failure.body())
