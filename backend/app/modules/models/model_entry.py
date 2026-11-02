"""统一模型调用入口（P04-04）。

所有业务发起的模型请求都经过本入口：

- 入口绑定一个固定的配置修订（PinnedModelConfig）。新任务在启动瞬间用
  pin_current_config 从当前指针取值并随任务持久化；子运行、旧任务恢复一律
  用 build_entry 从固定修订重建，绝不隐式回落到"当前指针"——切换 Provider
  只影响之后启动的新任务。
- 每次实际 HTTP 请求是一个 attempt（唯一 call_id + 尝试序号），重试是新请求，
  在结果里分别记录（P04-05 据此分别计量落库）。
- 流式优先：SSE 逐块解析，content / tool_calls 增量即到达即通过 on_chunk
  回调外发，入口自身完成聚合与 usage 捕获（usage 缺失保持 None，不补零——
  P04-07 判定不完整）。
- 超时按修订的 timeout_ms 作为单次 attempt 的总预算（含流式期间，逐块检查
  截止时间）；取消通过 cancel_event 在块间生效，取消/中断不触发重试。
- API Key 只进入 Authorization 头；错误与记录不含 Key。
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

import httpx

from app.modules.models import provider_service
from app.modules.models.provider_models import PriceRevision, ProviderRevision

# 尝试状态
STATUS_SUCCEEDED = "succeeded"
STATUS_FAILED = "failed"
STATUS_CANCELLED = "cancelled"
STATUS_TIMEOUT = "timeout"

# 错误码（与 connection_test 分类对齐，便于管理台统一呈现）
ERR_INVALID_API_KEY = "invalid_api_key"
ERR_INSUFFICIENT_QUOTA = "insufficient_quota"
ERR_RATE_LIMITED = "rate_limited"
ERR_TIMEOUT = "timeout"
ERR_CONNECT_ERROR = "connect_error"
ERR_HTTP_ERROR = "http_error"
ERR_CANCELLED = "cancelled"
ERR_UNEXPECTED_RESPONSE = "unexpected_response"

# 可重试错误：传输层故障、限流、服务端 5xx。鉴权/配额/请求参数错误重试无意义。
RETRYABLE_ERRORS = {ERR_TIMEOUT, ERR_CONNECT_ERROR, ERR_RATE_LIMITED}

# 重试之间的基础退避（秒）；按尝试序号线性放大，保持有限且克制。
RETRY_BACKOFF_BASE_SECONDS = 0.5


class ModelEntryError(RuntimeError):
    """入口构建失败（修订缺失、无 Key、配置不一致）——旧任务明确失败，不静默换配置。"""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class PinnedModelConfig:
    """一次任务固定的模型配置：任务启动瞬间指针的取值快照。

    revision_id / price_revision_id 随任务持久化；恢复或子运行用它们重建入口。
    price_revision_id 为 None 表示价格未知（P04-05 记待确定金额，不估零）。
    """

    provider_id: str
    provider_name: str
    revision_id: str
    revision_no: int
    base_url: str
    model: str
    timeout_ms: int
    max_retries: int
    price_revision_id: str | None


@dataclass(frozen=True)
class CallContext:
    """调用归属信息（P04-05 计量落库的输入）。

    普通用户调用 user_id 必填；系统调用（如连接测试）is_system=True 且
    user_id 为 None，不混入普通用户计量。
    """

    purpose: str  # chat | workflow | auxiliary | connection_test ...
    user_id: str | None = None
    is_system: bool = False
    task_ref: str | None = None  # 逻辑任务/运行标识（P05 运行 ID）
    step_ref: str | None = None  # 逻辑步骤标识（追踪用；不参与计量唯一键）


@dataclass
class ToolCallAggregated:
    """聚合一体的单条工具调用（与 OpenAI 非流式结构对齐）。"""

    id: str = ""
    type: str = "function"
    name: str = ""
    arguments: str = ""

    def as_message_item(self) -> dict:
        return {
            "id": self.id,
            "type": self.type,
            "function": {"name": self.name, "arguments": self.arguments},
        }


@dataclass
class AttemptRecord:
    """一次实际模型请求的完整记录（每次重试一条，P04-05 逐条落库）。"""

    call_id: str  # 唯一调用 ID，attempt 开始时生成
    attempt_no: int  # 1 起，重试递增
    status: str = STATUS_FAILED  # attempt 结束时更新
    error_code: str | None = None
    error_message: str | None = None
    started_at: datetime = field(default_factory=_utcnow)
    finished_at: datetime | None = None
    responded_model: str | None = None
    finish_reason: str | None = None
    content: str = ""
    tool_calls: list[ToolCallAggregated] = field(default_factory=list)
    usage: dict | None = None  # 供应商原始 usage；None=缺失，不补零
    request_id: str | None = None
    first_chunk_latency_ms: float | None = None
    """本请求的逻辑步骤标识（如连接测试的 basic/tool:mode）；缺省回落 context。"""
    step_ref: str | None = None
    # 已向消费者外发过增量后失败：内容不完整（P04-07 判 incomplete，不重试）
    yielded_to_consumer: bool = False


@dataclass
class ModelCallResult:
    """一次逻辑调用的总结果：全部 attempt + 最终聚合视图。"""

    pinned: PinnedModelConfig
    context: CallContext
    attempts: list[AttemptRecord] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.attempts) and self.attempts[-1].status == STATUS_SUCCEEDED

    @property
    def final(self) -> AttemptRecord | None:
        return self.attempts[-1] if self.attempts else None


def _classify_status(status_code: int) -> str:
    if status_code in (401, 403):
        return ERR_INVALID_API_KEY
    if status_code == 402:
        return ERR_INSUFFICIENT_QUOTA
    if status_code == 429:
        return ERR_RATE_LIMITED
    return ERR_HTTP_ERROR


class _AttemptFailure(Exception):
    """attempt 内部控制流：携带分类码终止当前 attempt。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class ModelEntry:
    """绑定固定配置修订的模型调用入口。经 build_entry 构造，不直接实例化。"""

    def __init__(
        self,
        pinned: PinnedModelConfig,
        *,
        api_key: str,
        price_snapshot: Any | None,
    ) -> None:
        self._pinned = pinned
        self._api_key = api_key
        self._price_snapshot = price_snapshot
        self._client: httpx.AsyncClient | None = None

    @property
    def pinned(self) -> PinnedModelConfig:
        return self._pinned

    @property
    def price_snapshot(self) -> Any | None:
        return self._price_snapshot

    def _ensure_client(self, transport: httpx.AsyncBaseTransport | None) -> httpx.AsyncClient:
        if self._client is None:
            # 传输层超时兜底（连接/读空闲）；流式总时限由 deadline 逐块检查强制
            timeout = httpx.Timeout(self._pinned.timeout_ms / 1000.0)
            self._client = (
                httpx.AsyncClient(transport=transport, timeout=timeout)
                if transport
                else httpx.AsyncClient(timeout=timeout)
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    # ---- 对外主入口 -------------------------------------------------------

    async def chat(
        self,
        *,
        messages: list[dict],
        tools: list[dict] | None = None,
        tool_choice: Any = None,
        stream: bool = True,
        context: CallContext,
        on_chunk: Callable[[dict], None] | None = None,
        cancel_event: asyncio.Event | None = None,
        transport: httpx.AsyncBaseTransport | None = None,  # 测试注入
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> ModelCallResult:
        """发起一次逻辑调用：内部含 1 + max_retries 次 attempt 上限。

        on_chunk 收到即时的流式增量事件（type: content_delta / tool_call_delta /
        usage），消费者据此驱动前端；入口仍完整聚合。取消与已外发后中断都不重试。
        """
        result = ModelCallResult(pinned=self._pinned, context=context)
        max_attempts = 1 + max(0, self._pinned.max_retries)

        for attempt_no in range(1, max_attempts + 1):
            record = AttemptRecord(call_id=str(uuid.uuid4()), attempt_no=attempt_no)
            result.attempts.append(record)
            try:
                await self._run_attempt(
                    record,
                    messages=messages,
                    tools=tools,
                    tool_choice=tool_choice,
                    stream=stream,
                    on_chunk=on_chunk,
                    cancel_event=cancel_event,
                    transport=transport,
                    temperature=temperature,
                    max_tokens=max_tokens,
                )
                record.status = STATUS_SUCCEEDED
                record.finished_at = _utcnow()
                return result
            except _AttemptFailure as exc:
                record.status = STATUS_TIMEOUT if exc.code == ERR_TIMEOUT else STATUS_FAILED
                record.error_code = exc.code
                record.error_message = exc.message
                record.finished_at = _utcnow()
                if exc.code == ERR_CANCELLED:
                    record.status = STATUS_CANCELLED
                    record.error_code = ERR_CANCELLED
                    return result
                # 已向消费者外发增量后失败：重试会重复已展示内容，判不完整并停止
                if record.yielded_to_consumer:
                    return result
                last = max_attempts - attempt_no
                if exc.code in RETRYABLE_ERRORS or (
                    exc.code == ERR_HTTP_ERROR and _is_server_failure(exc.message)
                ):
                    if last > 0:
                        await asyncio.sleep(RETRY_BACKOFF_BASE_SECONDS * attempt_no)
                        continue
                return result
        return result

    # ---- 单次 attempt -----------------------------------------------------

    async def _run_attempt(
        self,
        record: AttemptRecord,
        *,
        messages: list[dict],
        tools: list[dict] | None,
        tool_choice: Any,
        stream: bool,
        on_chunk: Callable[[dict], None] | None,
        cancel_event: asyncio.Event | None,
        transport: httpx.AsyncBaseTransport | None,
        temperature: float | None,
        max_tokens: int | None,
    ) -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise _AttemptFailure(ERR_CANCELLED, "调用前已取消")

        payload: dict[str, Any] = {
            "model": self._pinned.model,
            "messages": messages,
            "stream": stream,
        }
        if tools:
            payload["tools"] = tools
        if tool_choice is not None:
            payload["tool_choice"] = tool_choice
        if temperature is not None:
            payload["temperature"] = temperature
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens

        started_mono = time.monotonic()
        deadline = started_mono + self._pinned.timeout_ms / 1000.0
        client = self._ensure_client(transport)
        url = self._pinned.base_url.rstrip("/") + "/chat/completions"
        headers = {"Authorization": f"Bearer {self._api_key}"}

        try:
            request = client.build_request("POST", url, headers=headers, json=payload)
            response = await client.send(request, stream=stream)
        except httpx.TimeoutException:
            raise _AttemptFailure(ERR_TIMEOUT, "请求超时")
        except httpx.HTTPError as exc:
            raise _AttemptFailure(ERR_CONNECT_ERROR, f"连接失败：{type(exc).__name__}")

        def _check_deadline() -> None:
            if time.monotonic() > deadline:
                raise _AttemptFailure(ERR_TIMEOUT, "超过修订配置的请求总时限")

        try:
            # 响应头已到仍可能超预算（含响应头迟迟不到后到达的情况）
            _check_deadline()
            if response.status_code != 200:
                # 非 2xx 响应体可能回显请求细节，不读入记录
                await response.aclose()
                code = _classify_status(response.status_code)
                raise _AttemptFailure(code, f"HTTP {response.status_code}")

            if not stream:
                body = await response.aread()
                await response.aclose()
                _check_deadline()
                self._consume_non_stream(record, body, on_chunk)
                return

            tool_acc: dict[int, ToolCallAggregated] = {}
            first_seen = False
            async for line in response.aiter_lines():
                _check_deadline()
                if cancel_event is not None and cancel_event.is_set():
                    await response.aclose()
                    raise _AttemptFailure(ERR_CANCELLED, "流式期间被取消")
                line = line.strip()
                if not line.startswith("data:"):
                    continue
                data_str = line[len("data:"):].strip()
                if data_str == "[DONE]":
                    break
                try:
                    chunk = json.loads(data_str)
                except json.JSONDecodeError:
                    raise _AttemptFailure(ERR_UNEXPECTED_RESPONSE, "流式响应包含非法 JSON 块")
                if not first_seen:
                    first_seen = True
                    record.first_chunk_latency_ms = round((time.monotonic() - started_mono) * 1000.0, 3)
                self._consume_chunk(record, chunk, tool_acc, on_chunk, stream=True)
            await response.aclose()
            self._finalize_stream(record, tool_acc)
            _check_deadline()  # 全部块读完仍需在预算内（空流挂起场景由逐块检查覆盖）
        except _AttemptFailure:
            raise
        except httpx.ReadError as exc:
            raise _AttemptFailure(ERR_CONNECT_ERROR, f"流式读取中断：{type(exc).__name__}")
        except httpx.HTTPError as exc:
            raise _AttemptFailure(ERR_CONNECT_ERROR, f"传输错误：{type(exc).__name__}")
        finally:
            if not response.is_closed:
                await response.aclose()

    # ---- 响应解析 ---------------------------------------------------------

    def _consume_non_stream(self, record: AttemptRecord, body: bytes, on_chunk: Callable[[dict], None] | None) -> None:
        try:
            data = json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise _AttemptFailure(ERR_UNEXPECTED_RESPONSE, "响应不是合法 JSON")
        choices = data.get("choices") or []
        if not choices:
            raise _AttemptFailure(ERR_UNEXPECTED_RESPONSE, "响应缺少 choices")
        message = choices[0].get("message") or {}
        record.content = message.get("content") or ""
        record.finish_reason = choices[0].get("finish_reason")
        record.responded_model = data.get("model")
        record.usage = data.get("usage") or None
        record.request_id = data.get("id")
        for tc in message.get("tool_calls") or []:
            idx = len(record.tool_calls)
            agg = ToolCallAggregated(
                id=tc.get("id") or "",
                type=tc.get("type") or "function",
                name=(tc.get("function") or {}).get("name") or "",
                arguments=(tc.get("function") or {}).get("arguments") or "",
            )
            record.tool_calls.append(agg)
            self._emit(on_chunk, record, {"type": "tool_call", "index": idx, "tool_call": agg.as_message_item()})
        self._emit(on_chunk, record, {"type": "content", "text": record.content})
        if record.usage is not None:
            self._emit(on_chunk, record, {"type": "usage", "usage": record.usage})

    def _consume_chunk(
        self,
        record: AttemptRecord,
        chunk: dict,
        tool_acc: dict[int, ToolCallAggregated],
        on_chunk: Callable[[dict], None] | None,
        *,
        stream: bool,
    ) -> None:
        if chunk.get("model") and record.responded_model is None:
            record.responded_model = chunk["model"]
        if chunk.get("id") and record.request_id is None:
            record.request_id = chunk["id"]
        usage = chunk.get("usage")
        if usage:
            record.usage = usage  # 以最后携带 usage 的块为准
            self._emit(on_chunk, record, {"type": "usage", "usage": usage})
        choices = chunk.get("choices") or []
        if not choices:
            return
        choice = choices[0]
        if choice.get("finish_reason"):
            record.finish_reason = choice["finish_reason"]
        delta = choice.get("delta") or {}
        text = delta.get("content")
        if text:
            record.content += text
            self._emit(on_chunk, record, {"type": "content_delta", "text": text})
        for tc in delta.get("tool_calls") or []:
            idx = tc.get("index") or 0
            agg = tool_acc.setdefault(idx, ToolCallAggregated())
            if tc.get("id"):
                agg.id = tc["id"]
            if tc.get("type"):
                agg.type = tc["type"]
            fn = tc.get("function") or {}
            name_frag = fn.get("name") or ""
            args_frag = fn.get("arguments") or ""
            if name_frag:
                agg.name += name_frag
            if args_frag:
                agg.arguments += args_frag
            self._emit(
                on_chunk,
                record,
                {"type": "tool_call_delta", "index": idx, "name": name_frag, "arguments": args_frag},
            )

    def _finalize_stream(self, record: AttemptRecord, tool_acc: dict[int, ToolCallAggregated]) -> None:
        record.tool_calls = [tool_acc[i] for i in sorted(tool_acc)]
        if record.usage is None:
            # usage 缺失：保持 None（P04-07 判不完整），绝不编造为零
            pass

    def _emit(
        self,
        on_chunk: Callable[[dict], None] | None,
        record: AttemptRecord,
        event: dict,
    ) -> None:
        """同步外发流式增量。需要异步消费的调用方传入把事件放入队列的同步回调。"""
        if on_chunk is None:
            return
        record.yielded_to_consumer = True
        on_chunk(event)


def _is_server_failure(message: str | None) -> bool:
    """HTTP 5xx 才重试（message 形如 'HTTP 503'）。"""
    return bool(message) and message.startswith("HTTP 5")


# ---- 固定/重建入口 -------------------------------------------------------


def pin_current_config(session) -> PinnedModelConfig:
    """任务启动瞬间固定配置：取当前指针，之后指针变化不影响本入口。"""
    cur = provider_service.get_current(session)
    revision = cur.revision
    provider = cur.provider
    return PinnedModelConfig(
        provider_id=provider.id,
        provider_name=provider.name,
        revision_id=revision.id,
        revision_no=revision.revision_no,
        base_url=revision.base_url,
        model=revision.model,
        timeout_ms=revision.timeout_ms,
        max_retries=revision.max_retries,
        price_revision_id=cur.price_revision.id if cur.price_revision is not None else None,
    )


def build_entry(session, pinned: PinnedModelConfig) -> ModelEntry:
    """按固定配置重建入口（子运行继承 / 旧任务恢复）。

    修订或价格修订不存在、修订未保存 Key、修订内容与固定快照不一致时
    明确失败（ModelEntryError）——绝不静默改用当前指针。
    """
    revision = session.get(ProviderRevision, pinned.revision_id)
    if revision is None:
        raise ModelEntryError(f"配置修订 {pinned.revision_id} 已不存在：旧任务明确失败，不自动切换")
    actual = (revision.base_url, revision.model, revision.timeout_ms, revision.max_retries)
    expect = (pinned.base_url, pinned.model, pinned.timeout_ms, pinned.max_retries)
    if actual != expect:
        raise ModelEntryError("配置修订内容与任务固定快照不一致（修订应不可变），拒绝继续")

    api_key = provider_service.resolve_api_key(session, revision)
    if api_key is None:
        raise ModelEntryError("该配置修订未保存 API Key，无法发起模型调用")

    price_snapshot = None
    if pinned.price_revision_id is not None:
        price_row = session.get(PriceRevision, pinned.price_revision_id)
        if price_row is not None:
            price_snapshot = provider_service.snapshot_from_row(price_row)
    return ModelEntry(pinned, api_key=api_key, price_snapshot=price_snapshot)
