"""P04-04 统一模型调用入口：协议逻辑单测（httpx MockTransport，无真实网络）。

覆盖：流式 content/tool_calls 增量聚合与 on_chunk 事件、usage 捕获与缺失不补零、
重试语义（每次重试是带独立 call_id 的新 attempt、可重试/不可重试分类、上限）、
已外发后中断不重试（不完整）、取消、deadline 总时限、非流式路径。
"""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app.modules.models.model_entry import (
    CallContext,
    ModelEntry,
    PinnedModelConfig,
    STATUS_CANCELLED,
    STATUS_FAILED,
    STATUS_SUCCEEDED,
    STATUS_TIMEOUT,
)

CTX = CallContext(purpose="chat", user_id="u-test")


def make_entry(*, timeout_ms: int = 10000, max_retries: int = 2) -> ModelEntry:
    pinned = PinnedModelConfig(
        provider_id="p1",
        provider_name="deepseek",
        revision_id="r1",
        revision_no=1,
        base_url="https://model.example",
        model="deepseek-flash",
        timeout_ms=timeout_ms,
        max_retries=max_retries,
        price_revision_id="pr1",
    )
    return ModelEntry(pinned, api_key="sk-test-key", price_snapshot=None)


def sse(*chunks: dict, done: bool = True) -> bytes:
    parts = [f"data: {json.dumps(c, ensure_ascii=False)}\n\n".encode("utf-8") for c in chunks]
    if done:
        parts.append(b"data: [DONE]\n\n")
    return b"".join(parts)


def abyte(*parts: bytes):
    """把字节串包成异步生成器（异步客户端流式响应要求 AsyncByteStream）。"""

    async def gen():
        for p in parts:
            yield p

    return gen()


def content_chunks(*texts: str, model: str = "deepseek-flash", usage: dict | None = None) -> list[dict]:
    chunks = []
    first = {"id": "chatcmpl-x", "model": model, "choices": [{"delta": {"role": "assistant"}, "index": 0}]}
    if usage:
        first["usage"] = usage
    chunks.append(first)
    for t in texts:
        chunks.append({"id": "chatcmpl-x", "model": model, "choices": [{"delta": {"content": t}, "index": 0}]})
    chunks.append(
        {"id": "chatcmpl-x", "model": model, "choices": [{"delta": {}, "finish_reason": "stop", "index": 0}]}
    )
    return chunks


# ---- 流式聚合 -----------------------------------------------------------


@pytest.mark.asyncio
async def test_stream_content_and_usage_aggregation(monkeypatch):
    monkeypatch.setattr("app.modules.models.model_entry.RETRY_BACKOFF_BASE_SECONDS", 0.0)
    usage = {"prompt_tokens": 9, "completion_tokens": 5, "total_tokens": 14}
    body = sse(*content_chunks("你好", "，", "世界", usage=usage))

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/chat/completions"
        assert request.headers["Authorization"] == "Bearer sk-test-key"
        payload = json.loads(request.content)
        assert payload["stream"] is True
        assert payload["model"] == "deepseek-flash"
        return httpx.Response(200, content=abyte(body))

    events: list[dict] = []
    entry = make_entry()
    result = await entry.chat(
        messages=[{"role": "user", "content": "hi"}],
        context=CTX,
        on_chunk=events.append,
        transport=httpx.MockTransport(handler),
    )
    await entry.aclose()

    assert result.ok
    assert len(result.attempts) == 1
    rec = result.final
    assert rec.status == STATUS_SUCCEEDED
    assert rec.content == "你好，世界"
    assert rec.usage == usage
    assert rec.finish_reason == "stop"
    assert rec.responded_model == "deepseek-flash"
    assert rec.request_id == "chatcmpl-x"
    assert rec.error_code is None
    assert rec.first_chunk_latency_ms is not None
    # 事件顺序：块即时外发，usage 事件在流中到达
    deltas = [e for e in events if e["type"] == "content_delta"]
    assert [e["text"] for e in deltas] == ["你好", "，", "世界"]
    assert any(e["type"] == "usage" and e["usage"] == usage for e in events)


@pytest.mark.asyncio
async def test_stream_tool_calls_fragments_aggregate(monkeypatch):
    """分片工具调用（中转站实测形态：首片 id+name，后续片仅 arguments 片段）。"""
    monkeypatch.setattr("app.modules.models.model_entry.RETRY_BACKOFF_BASE_SECONDS", 0.0)
    chunks = content_chunks("I'll check.", usage={"prompt_tokens": 20})
    chunks += [
        {
            "id": "chatcmpl-x",
            "model": "deepseek-flash",
            "choices": [
                {
                    "delta": {
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": "call_1",
                                "type": "function",
                                "function": {"name": "get_weather", "arguments": ""},
                            }
                        ]
                    },
                    "index": 0,
                }
            ],
        },
        {"id": "chatcmpl-x", "choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"name": "", "arguments": "{\"city\":"}}]}, "index": 0}]},
        {"id": "chatcmpl-x", "choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"name": "", "arguments": " \"Paris\"}"}}]}, "index": 0}]},
        {"id": "chatcmpl-x", "choices": [{"delta": {}, "finish_reason": "tool_calls", "index": 0}]},
    ]
    body = sse(*chunks)

    events: list[dict] = []
    entry = make_entry()
    result = await entry.chat(
        messages=[{"role": "user", "content": "weather?"}],
        tools=[{"type": "function", "function": {"name": "get_weather"}}],
        context=CTX,
        on_chunk=events.append,
        transport=httpx.MockTransport(lambda req: httpx.Response(200, content=abyte(body))),
    )
    await entry.aclose()

    assert result.ok
    rec = result.final
    assert rec.content == "I'll check."
    assert len(rec.tool_calls) == 1
    tc = rec.tool_calls[0]
    assert (tc.id, tc.name) == ("call_1", "get_weather")
    assert json.loads(tc.arguments) == {"city": "Paris"}
    assert rec.finish_reason == "tool_calls"
    assert tc.as_message_item()["function"]["name"] == "get_weather"
    tool_events = [e for e in events if e["type"] == "tool_call_delta"]
    assert len(tool_events) == 3
    assert "".join(e["arguments"] for e in tool_events) == '{"city": "Paris"}'


@pytest.mark.asyncio
async def test_usage_missing_stays_none(monkeypatch):
    """流中无 usage：保持 None（不完整），绝不补零。"""
    monkeypatch.setattr("app.modules.models.model_entry.RETRY_BACKOFF_BASE_SECONDS", 0.0)
    body = sse(*content_chunks("hi"))
    entry = make_entry()
    result = await entry.chat(
        messages=[{"role": "user", "content": "hi"}],
        context=CTX,
        transport=httpx.MockTransport(lambda req: httpx.Response(200, content=abyte(body))),
    )
    await entry.aclose()
    assert result.ok
    assert result.final.usage is None


# ---- 重试语义 -----------------------------------------------------------


@pytest.mark.asyncio
async def test_retry_is_new_request_with_new_call_id(monkeypatch):
    monkeypatch.setattr("app.modules.models.model_entry.RETRY_BACKOFF_BASE_SECONDS", 0.0)
    calls: list[bytes] = []
    ok_body = sse(*content_chunks("recovered", usage={"prompt_tokens": 3}))

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.content)
        if len(calls) == 1:
            raise httpx.ConnectError("first attempt down")
        return httpx.Response(200, content=abyte(ok_body))

    entry = make_entry(max_retries=2)
    result = await entry.chat(
        messages=[{"role": "user", "content": "hi"}],
        context=CTX,
        transport=httpx.MockTransport(handler),
    )
    await entry.aclose()

    assert result.ok
    assert len(calls) == 2  # 重试是真实的新 HTTP 请求
    assert len(result.attempts) == 2
    a1, a2 = result.attempts
    assert (a1.status, a1.error_code, a1.attempt_no) == (STATUS_FAILED, "connect_error", 1)
    assert (a2.status, a2.error_code, a2.attempt_no) == (STATUS_SUCCEEDED, None, 2)
    assert a1.call_id != a2.call_id  # 每次实际请求独立唯一调用 ID
    assert a1.usage is None and a2.usage == {"prompt_tokens": 3}


@pytest.mark.asyncio
async def test_retry_limit_bounded(monkeypatch):
    monkeypatch.setattr("app.modules.models.model_entry.RETRY_BACKOFF_BASE_SECONDS", 0.0)
    attempts: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(1)
        raise httpx.ConnectError("still down")

    entry = make_entry(max_retries=2)
    result = await entry.chat(
        messages=[{"role": "user", "content": "hi"}],
        context=CTX,
        transport=httpx.MockTransport(handler),
    )
    await entry.aclose()

    assert not result.ok
    assert len(attempts) == 3  # 1 + max_retries，有限重试
    assert [a.attempt_no for a in result.attempts] == [1, 2, 3]
    assert all(a.status == STATUS_FAILED and a.error_code == "connect_error" for a in result.attempts)


@pytest.mark.asyncio
async def test_auth_error_not_retried(monkeypatch):
    monkeypatch.setattr("app.modules.models.model_entry.RETRY_BACKOFF_BASE_SECONDS", 0.0)
    attempts: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(1)
        return httpx.Response(401, json={"error": "bad key"})

    entry = make_entry(max_retries=3)
    result = await entry.chat(
        messages=[{"role": "user", "content": "hi"}],
        context=CTX,
        transport=httpx.MockTransport(handler),
    )
    await entry.aclose()
    assert not result.ok
    assert len(attempts) == 1  # 鉴权失败重试无意义
    assert result.final.error_code == "invalid_api_key"


@pytest.mark.asyncio
async def test_server_5xx_retried(monkeypatch):
    monkeypatch.setattr("app.modules.models.model_entry.RETRY_BACKOFF_BASE_SECONDS", 0.0)
    n = {"v": 0}
    ok_body = sse(*content_chunks("ok"))

    def handler(request: httpx.Request) -> httpx.Response:
        n["v"] += 1
        if n["v"] == 1:
            return httpx.Response(503, text="busy")
        return httpx.Response(200, content=abyte(ok_body))

    entry = make_entry(max_retries=1)
    result = await entry.chat(
        messages=[{"role": "user", "content": "hi"}],
        context=CTX,
        transport=httpx.MockTransport(handler),
    )
    await entry.aclose()
    assert result.ok
    assert len(result.attempts) == 2
    assert result.attempts[0].error_code == "http_error"


# ---- 中断 / 取消 / 超时 --------------------------------------------------


@pytest.mark.asyncio
async def test_midstream_failure_after_yield_no_retry(monkeypatch):
    """已向消费者外发增量后中断：不重试（重试会重复已展示内容），保留部分内容。"""
    monkeypatch.setattr("app.modules.models.model_entry.RETRY_BACKOFF_BASE_SECONDS", 0.0)
    attempts: list[int] = []

    async def gen():
        attempts.append(1)
        # 不带 [DONE]：模拟流在完成标记前被重置
        yield sse(*content_chunks("partial "), done=False)
        raise httpx.ReadError("connection reset mid-stream")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=gen())

    events: list[dict] = []
    entry = make_entry(max_retries=2)
    result = await entry.chat(
        messages=[{"role": "user", "content": "hi"}],
        context=CTX,
        on_chunk=events.append,
        transport=httpx.MockTransport(handler),
    )
    await entry.aclose()

    assert not result.ok
    assert len(attempts) == 1  # 不重试
    rec = result.final
    assert rec.status == STATUS_FAILED
    assert rec.error_code == "connect_error"
    assert rec.content == "partial "  # 已收内容保留（P04-07 判不完整）
    assert rec.yielded_to_consumer is True
    assert [e["text"] for e in events if e["type"] == "content_delta"] == ["partial "]


@pytest.mark.asyncio
async def test_cancel_midstream(monkeypatch):
    monkeypatch.setattr("app.modules.models.model_entry.RETRY_BACKOFF_BASE_SECONDS", 0.0)
    attempts: list[int] = []

    async def gen():
        attempts.append(1)
        yield sse(*content_chunks("before "))
        yield sse(*content_chunks("after-cancel"))
        yield b"data: [DONE]\n\n"

    cancel = asyncio.Event()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=gen())

    entry = make_entry(max_retries=2)
    result = await entry.chat(
        messages=[{"role": "user", "content": "hi"}],
        context=CTX,
        on_chunk=lambda e: cancel.set() if e["type"] == "content_delta" else None,
        cancel_event=cancel,
        transport=httpx.MockTransport(handler),
    )
    await entry.aclose()

    assert not result.ok
    assert len(attempts) == 1
    rec = result.final
    assert rec.status == STATUS_CANCELLED
    assert rec.error_code == "cancelled"
    assert rec.content == "before "  # 取消前的内容保留


@pytest.mark.asyncio
async def test_deadline_enforced_during_stream(monkeypatch):
    """修订 timeout_ms 是单次 attempt 的总时限：慢流逐块检查截止。"""
    monkeypatch.setattr("app.modules.models.model_entry.RETRY_BACKOFF_BASE_SECONDS", 0.0)
    attempts: list[int] = []

    async def gen():
        attempts.append(1)
        for i in range(20):
            # 不带 [DONE] 的连续块：流持续到时限截断
            yield sse(*content_chunks("x"), done=False)
            await asyncio.sleep(0.04)

    entry = make_entry(timeout_ms=120, max_retries=2)
    result = await entry.chat(
        messages=[{"role": "user", "content": "hi"}],
        context=CTX,
        transport=httpx.MockTransport(lambda req: httpx.Response(200, content=gen())),
    )
    await entry.aclose()

    assert not result.ok
    rec = result.final
    assert rec.status == STATUS_TIMEOUT
    assert rec.error_code == "timeout"
    assert 0 < len(rec.content) < 20  # 中途被时限截断


@pytest.mark.asyncio
async def test_timeout_before_response_retries_then_fails(monkeypatch):
    monkeypatch.setattr("app.modules.models.model_entry.RETRY_BACKOFF_BASE_SECONDS", 0.0)
    attempts: list[int] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(1)
        await asyncio.sleep(0.2)  # 超过 client 传输超时（timeout_ms=80）
        return httpx.Response(200, json={})

    entry = make_entry(timeout_ms=80, max_retries=1)
    result = await entry.chat(
        messages=[{"role": "user", "content": "hi"}],
        context=CTX,
        transport=httpx.MockTransport(handler),
    )
    await entry.aclose()
    assert not result.ok
    assert len(attempts) == 2
    assert all(a.error_code == "timeout" for a in result.attempts)


# ---- 非流式与健壮性 ------------------------------------------------------


@pytest.mark.asyncio
async def test_non_stream_path(monkeypatch):
    monkeypatch.setattr("app.modules.models.model_entry.RETRY_BACKOFF_BASE_SECONDS", 0.0)
    body = {
        "id": "chatcmpl-ns",
        "model": "deepseek-flash",
        "choices": [
            {
                "index": 0,
                "finish_reason": "tool_calls",
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "call_ns",
                            "type": "function",
                            "function": {"name": "get_weather", "arguments": "{\"city\": \"Oslo\"}"},
                        }
                    ],
                },
            }
        ],
        "usage": {"prompt_tokens": 11, "completion_tokens": 2, "total_tokens": 13},
    }
    events: list[dict] = []
    entry = make_entry()
    result = await entry.chat(
        messages=[{"role": "user", "content": "weather in Oslo?"}],
        stream=False,
        context=CTX,
        on_chunk=events.append,
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json=body)),
    )
    await entry.aclose()
    assert result.ok
    rec = result.final
    assert rec.content == ""
    assert rec.tool_calls[0].name == "get_weather"
    assert rec.usage == body["usage"]
    assert rec.finish_reason == "tool_calls"
    assert any(e["type"] == "tool_call" for e in events)


@pytest.mark.asyncio
async def test_malformed_sse_chunk_fails_attempt(monkeypatch):
    monkeypatch.setattr("app.modules.models.model_entry.RETRY_BACKOFF_BASE_SECONDS", 0.0)
    bad = b"data: not-json\n\n"

    entry = make_entry(max_retries=1)
    result = await entry.chat(
        messages=[{"role": "user", "content": "hi"}],
        context=CTX,
        transport=httpx.MockTransport(lambda req: httpx.Response(200, content=abyte(bad))),
    )
    await entry.aclose()
    assert not result.ok
    assert result.final.error_code == "unexpected_response"


@pytest.mark.asyncio
async def test_key_never_in_records_or_events(monkeypatch):
    monkeypatch.setattr("app.modules.models.model_entry.RETRY_BACKOFF_BASE_SECONDS", 0.0)
    body = sse(*content_chunks("ok"))

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "unauthorized"})

    entry = make_entry()
    result = await entry.chat(
        messages=[{"role": "user", "content": "hi"}],
        context=CTX,
        transport=httpx.MockTransport(handler),
    )
    await entry.aclose()
    dumped = json.dumps([a.__dict__ for a in result.attempts], default=str)
    assert "sk-test-key" not in dumped
