"""Provider 连接测试（P04-03）：基础响应 + 结构化工具调用双验证。

依据架构文档：“连接测试同时验证基础响应和工具调用，不能只用地址可访问判断
兼容”。测试走 OpenAI/DeepSeek 兼容 chat/completions 协议：
- 基础：非流式小请求，期望 200 且返回非空 content；
- 工具：声明 get_weather 工具并以 tool_choice 强制调用，期望响应含
  tool_calls 且 arguments 可解析为 JSON 对象。

纪律：API Key 只出现在 Authorization 头；不进入返回值、异常消息或日志
（日志仅记 revision_id、结果码与耗时）。
"""

from __future__ import annotations

import datetime as dt
import json
import time
import uuid

import httpx

from app.modules.models import provider_models as models

# 管理台连接测试的单请求超时上限（独立于修订配置的正式调用超时）
TEST_TIMEOUT_CAP_SECONDS = 30.0


class ConnectionTestError(RuntimeError):
    """连接测试无法执行（非模型侧判定，例如未配置 Key）。"""


def _classify_status(status_code: int) -> str:
    if status_code in (401, 403):
        return "invalid_api_key"
    if status_code == 402:
        return "insufficient_quota"
    if status_code == 404:
        return "endpoint_not_found"
    if status_code == 429:
        return "rate_limited"
    return "http_error"


def _post_chat(
    client: httpx.Client, *, base_url: str, api_key: str, payload: dict,
) -> tuple[dict | None, str | None, str | None, int | None]:
    """返回 (body, error_code, error_message, status_code)。Key 永不出现在 error_message。"""
    url = base_url.rstrip("/") + "/chat/completions"
    try:
        response = client.post(
            url,
            headers={"Authorization": f"Bearer {api_key}"},
            json=payload,
        )
    except httpx.TimeoutException:
        return None, "timeout", "request timed out", None
    except httpx.ConnectError:
        return None, "connect_error", "cannot connect to base_url", None
    except httpx.HTTPError as exc:
        return None, "network_error", f"network failure: {type(exc).__name__}", None
    if response.status_code != 200:
        # 响应体可能含敏感回显，只保留错误码与状态码
        return None, _classify_status(response.status_code), f"HTTP {response.status_code}", response.status_code
    try:
        body = response.json()
    except ValueError:
        return None, "unexpected_response", "response is not JSON", 200
    if not isinstance(body, dict) or not isinstance(body.get("choices"), list) or not body["choices"]:
        return None, "unexpected_response", "choices missing in response", 200
    return body, None, None, 200


def _meter_status(error_code: str | None) -> str:
    """计量状态只反映传输层事实：超时记 timeout，其余错误记 failed，成功记 succeeded。

    语义判失败（如 tool_call_missing）发生在 HTTP 200 之后，该请求本身按
    成功计量（usage 如实记录，缺失不补零）。
    """
    if error_code is None:
        return "succeeded"
    return "timeout" if error_code == "timeout" else "failed"


def _make_meter(*, step_ref: str, error_code: str | None, body: dict | None,
                started_at: dt.datetime, finished_at: dt.datetime) -> dict:
    """单次实际请求的计量材料（P04-07 落 model_calls 用；不含任何凭据）。"""
    return {
        "call_id": str(uuid.uuid4()),
        "step_ref": step_ref,
        "status": _meter_status(error_code),
        "error_code": error_code,
        "responded_model": body.get("model") if isinstance(body, dict) else None,
        "usage": body.get("usage") if isinstance(body, dict) else None,
        "request_id": body.get("id") if isinstance(body, dict) else None,
        "started_at": started_at,
        "finished_at": finished_at,
    }


def _basic_case(client: httpx.Client, revision: models.ProviderRevision, api_key: str) -> dict:
    started = time.perf_counter()
    t0 = dt.datetime.now(dt.timezone.utc)
    body, error_code, error_message, _status = _post_chat(
        client,
        base_url=revision.base_url,
        api_key=api_key,
        payload={
            "model": revision.model,
            "messages": [{"role": "user", "content": "Reply with the single word: pong"}],
            "max_tokens": 8,
            "stream": False,
        },
    )
    t1 = dt.datetime.now(dt.timezone.utc)
    latency_ms = int((time.perf_counter() - started) * 1000)
    meter = _make_meter(step_ref="basic", error_code=error_code, body=body if error_code is None else None,
                        started_at=t0, finished_at=t1)
    if error_code:
        return {"ok": False, "latency_ms": latency_ms, "error_code": error_code, "error": error_message,
                "meter": meter}
    message = body["choices"][0].get("message") or {}
    content = message.get("content")
    usage = body.get("usage")
    if not isinstance(content, str) or not content.strip():
        return {"ok": False, "latency_ms": latency_ms,
                "error_code": "empty_response", "error": "model returned empty content",
                "meter": meter}
    return {
        "ok": True,
        "latency_ms": latency_ms,
        "responded_model": body.get("model") or None,
        "usage_reported": isinstance(usage, dict),
        "meter": meter,
    }


# 工具调用强制方式的兼容阶梯：官方 DeepSeek/OpenAI 接受对象形式；部分兼容
# 网关的 tool_choice 只收字符串（400 cannot unmarshal object）。“必须调用工具”
# 的确定性依次降低，但三档都以“响应含可解析 tool_calls”为通过判据。
TOOL_CHOICE_MODES = ("forced_object", "required_string", "auto_string")


def _tool_choice_value(mode: str):
    if mode == "forced_object":
        return {"type": "function", "function": {"name": "get_weather"}}
    if mode == "required_string":
        return "required"
    return "auto"


def _tool_call_case(client: httpx.Client, revision: models.ProviderRevision, api_key: str) -> dict:
    started = time.perf_counter()
    body = None
    error_code = error_message = None
    used_mode = None
    last_status = None
    meters: list[dict] = []
    for mode in TOOL_CHOICE_MODES:
        payload = {
            "model": revision.model,
            "messages": [{"role": "user", "content": "What is the weather in Paris? Use the tool."}],
            "tools": [{
                "type": "function",
                "function": {
                    "name": "get_weather",
                    "description": "Get current weather for a city",
                    "parameters": {
                        "type": "object",
                        "properties": {"city": {"type": "string"}},
                        "required": ["city"],
                    },
                },
            }],
            "stream": False,
        }
        tool_choice = _tool_choice_value(mode)
        if tool_choice is not None:
            payload["tool_choice"] = tool_choice
        t0 = dt.datetime.now(dt.timezone.utc)
        body, error_code, error_message, last_status = _post_chat(
            client, base_url=revision.base_url, api_key=api_key, payload=payload)
        t1 = dt.datetime.now(dt.timezone.utc)
        meters.append(_make_meter(step_ref=f"tool:{mode}", error_code=error_code,
                                  body=body if error_code is None else None,
                                  started_at=t0, finished_at=t1))
        if error_code is None:
            used_mode = mode
            break
        if last_status != 400:
            break  # 非参数类错误（鉴权/超时/网络）换档无意义
        body = None
    latency_ms = int((time.perf_counter() - started) * 1000)
    if error_code:
        return {"ok": False, "latency_ms": latency_ms, "error_code": error_code, "error": error_message,
                "meters": meters}
    message = body["choices"][0].get("message") or {}
    tool_calls = message.get("tool_calls")
    if not isinstance(tool_calls, list) or not tool_calls:
        return {"ok": False, "latency_ms": latency_ms, "tool_choice_mode": used_mode,
                "error_code": "tool_call_missing", "error": "model returned no tool_calls",
                "meters": meters}
    call = tool_calls[0]
    function = (call.get("function") or {}) if isinstance(call, dict) else {}
    name = function.get("name")
    raw_arguments = function.get("arguments")
    # 部分兼容网关不回传 function.name；本测试只声明一个工具，空名无歧义，
    # 指名他者（非空且不等于声明工具）才是真不兼容。
    if name not in (None, "", "get_weather"):
        return {"ok": False, "latency_ms": latency_ms, "tool_choice_mode": used_mode,
                "responded_function": name,
                "error_code": "tool_target_mismatch", "error": "model called an undeclared function",
                "meters": meters}
    try:
        arguments = json.loads(raw_arguments) if isinstance(raw_arguments, str) else raw_arguments
        if not isinstance(arguments, dict):
            raise ValueError("arguments not an object")
    except (ValueError, TypeError):
        return {"ok": False, "latency_ms": latency_ms, "tool_choice_mode": used_mode,
                "responded_function": name,
                "error_code": "tool_arguments_invalid", "error": "tool call arguments not a JSON object",
                "meters": meters}
    return {
        "ok": True,
        "latency_ms": latency_ms,
        "tool_choice_mode": used_mode,
        "function_name": name or "get_weather",
        "arguments": arguments,
        "meters": meters,
    }


def run_connection_test(
    revision: models.ProviderRevision,
    api_key: str | None,
    *,
    transport: httpx.BaseTransport | None = None,
) -> dict:
    """执行双项测试。结果不含任何凭据材料；归属系统管理（P04-07 计量挂钩在 P04-05）。"""
    if not api_key:
        raise ConnectionTestError("revision has no api key configured")
    timeout_seconds = min(revision.timeout_ms / 1000, TEST_TIMEOUT_CAP_SECONDS)
    with httpx.Client(timeout=timeout_seconds, transport=transport) as client:
        basic = _basic_case(client, revision, api_key)
        tool_call = _tool_call_case(client, revision, api_key)
    # 每次实际请求一条计量材料（基础 1 条 + 工具阶梯 1~3 条），attempt_no 全程递增
    requests: list[dict] = []
    if "meter" in basic:
        requests.append(basic["meter"])
    requests.extend(tool_call.get("meters", []))
    for attempt_no, meter in enumerate(requests, start=1):
        meter["attempt_no"] = attempt_no
    return {
        "ok": basic["ok"] and tool_call["ok"],
        "basic": basic,
        "tool_call": tool_call,
        "requests": requests,
        "tested_at": dt.datetime.now(dt.timezone.utc).isoformat(),
    }
