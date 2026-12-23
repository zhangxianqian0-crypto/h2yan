"""Server-only chapter context. No raw previous chapters or client-supplied text."""

import asyncio
import re
from time import monotonic

import httpx
from pydantic import ValidationError

from ..config import settings
from ..samples import SAMPLES
from ..schemas import Body, Failure, LocalBody
from .model import provider


def authorize(report, action, *, workspace=False):
    if report.mode == "demo":
        return None
    hub = report.mode == "aihubmix"
    if report.workspace_hub:
        if not (
            workspace
            and action.authorized_hub_chapters
            and action.allow_cross_border
            and action.expected_count
        ):
            raise Failure(
                "CROSS_BORDER", "请单独确认正文发送范围、境外处理和费用。", 403
            )
        hub = True
    elif action.authorized_hub_chapters:
        raise Failure("PROVIDER", "处理平台不符，未发起请求。", 403)
    if not action.consent:
        raise Failure("CONSENT", "请确认按量计费。", 403)
    if (
        hub
        and not report.workspace_hub
        and (report.description not in SAMPLES or not action.allow_cross_border)
    ):
        raise Failure("CROSS_BORDER", "仅允许授权的内置虚构项目和对应大纲。", 403)
    try:
        cfg = settings("aihubmix" if hub else "bailian")
    except (ValueError, KeyError, OSError):
        raise Failure("CONFIG", "生成服务暂不可用，请联系管理员。", 503) from None
    if not cfg.key.get_secret_value().strip():
        raise Failure("NO_KEY", "尚未开通生成服务，请联系管理员。", 503)
    if report.workspace_hub:
        if max(len(ch.items) for ch in report.result.chapters) * 190 + 64 > cfg.tokens:
            raise Failure(
                "CAPACITY", "当前输出额度不足，请核对章节长度。未发起请求。", 422
            )
        return cfg.model_copy(update={"retries": 0})
    return cfg


def context(report, n, completed):
    outline = report.result
    current = outline.chapters[n - 1]
    return {
        "项目基础信息": outline.info.model_dump(),
        "完整大纲": [c.model_dump() for c in outline.chapters],
        "已完成的其他章节标题": completed,
        "当前章标题": current.title,
        "本章写作要点": current.items,
    }


def parse_body(raw, items, info, *, revised=False):
    fenced = re.fullmatch(r"\s*```(?:json)?\s*(\{.*\})\s*```\s*", raw, re.DOTALL)
    if fenced:
        raw = fenced.group(1)
    try:
        body = (LocalBody if revised else Body).model_validate_json(raw)
    except ValidationError:
        raise Failure("FORMAT", "正文结构不完整。") from None
    if len(body.paragraphs) != len(items) or len(set(body.paragraphs)) != len(items):
        raise Failure("QUALITY", "正文与写作要点数量不一致或段落重复。")
    known = set(re.findall(r"\d+(?:\.\d+)?", " ".join(info.model_dump().values())))
    for paragraph in body.paragraphs:
        if re.search(r"\[\s*\d+\s*\]|【\s*\d+\s*】|https?://|来源[:：]", paragraph):
            raise Failure("REFERENCE", "尚无可核查的引用来源。")
        if set(re.findall(r"\d+(?:\.\d+)?", paragraph)) - known:
            raise Failure("UNGROUNDED", "正文包含未提供的数值。")
    return body


async def write_one(store, report, cfg, n, attempt, completed, simulate):
    chapter = report.result.chapters[n - 1]
    if report.mode == "demo":
        await asyncio.sleep(0.33)
        if simulate and n == 4:
            raise Failure("DEMO_FAILURE", "模拟第四章失败。")
        return LocalBody(
            paragraphs=[
                f"【离线演示】围绕“{item}”核对项目资料。请补充依据后完善“{chapter.title}”。示例内容不作为可研结论。"
                for item in chapter.items
            ]
        )
    if not cfg or cfg.provider != (
        "aihubmix" if report.mode == "aihubmix" or report.workspace_hub else "bailian"
    ):
        raise Failure("CONFIG", "平台与报告不符。")
    cid = store.repo.reserve(report.id, cfg.name, attempt - 1, chapter_no=n)
    stats = {
        "request_id": None,
        "input_tokens": None,
        "output_tokens": None,
        "first_ms": None,
    }
    start = monotonic()
    outcome = "INTERRUPTED"
    raw = ""
    try:
        async with asyncio.timeout(cfg.timeout):
            async for chunk in provider(
                cfg,
                "" if report.workspace_hub else report.description,
                stats,
                chapter=context(report, n, completed),
                **({"workspace_chapter": True} if report.workspace_hub else {}),
            ):
                if not raw:
                    stats["first_ms"] = round(1000 * (monotonic() - start))
                raw += chunk
                if len(raw) > 24000:
                    raise Failure("FORMAT", "正文过长。")
        result = parse_body(
            raw, chapter.items, report.result.info, revised=bool(report.revision)
        )
        outcome = "ok"
        return result
    except Failure as exc:
        outcome = exc.code
        raise
    except (TimeoutError, httpx.TimeoutException):
        outcome = "TIMEOUT"
        raise Failure(outcome, "本章生成超时。") from None
    except httpx.RequestError:
        outcome = "NETWORK"
        raise Failure(outcome, "本章连接异常。") from None
    except Exception:  # noqa: BLE001 - never expose vendor or client initialization details
        outcome = "CLIENT"
        raise Failure(outcome, "未能生成本章，请稍后重试。") from None
    finally:
        stats["total_ms"] = round(1000 * (monotonic() - start))
        store.repo.settle(cid, stats, outcome)


async def process(store, report, cfg, numbers, simulate=False):
    # Background work can outlive the middleware context. Bind the approved owner.
    token = store.repo.context.set(store.params["o"])
    try:
        await process_batch(store, report, cfg, numbers, simulate)
    finally:
        store.repo.context.reset(token)


async def process_batch(store, report, cfg, numbers, simulate):
    for n in numbers:
        attempt, completed = store.begin(report, n)
        try:
            if report.source_ids or store.repo.internal_text:
                from .grounded import chapter

                async with asyncio.timeout(120 if store.repo.internal_text else 60):
                    body, refs = await asyncio.to_thread(chapter, store.repo, report, n)
                store.finish(n, attempt, body=body, refs=refs)
                continue
            body = await write_one(store, report, cfg, n, attempt, completed, simulate)
            store.finish(n, attempt, body=body)
        except Failure as exc:
            store.finish(n, attempt, error=exc.code)
        except TimeoutError:
            store.finish(n, attempt, error="TIMEOUT")
        except asyncio.CancelledError:
            store.finish(n, attempt, error="INTERRUPTED")
            raise
        except Exception:  # noqa: BLE001 - keep other chapters available
            store.finish(n, attempt, error="INTERNAL")
