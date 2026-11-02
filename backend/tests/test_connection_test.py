"""P04-03 连接测试协议逻辑（httpx.MockTransport，不触网）。"""

from __future__ import annotations

import json

import httpx
import pytest

from app.modules.models import connection_test
from app.modules.models import provider_models as models


def _revision(**overrides) -> models.ProviderRevision:
    values = dict(id="rev-1", provider_id="p-1", revision_no=1,
                  base_url="https://api.example.com", model="deepseek-flash",
                  timeout_ms=5000, max_retries=0)
    values.update(overrides)
    return models.ProviderRevision(**values)


def _chat_response(content="pong", tool_calls=None, model="deepseek-flash") -> dict:
    message: dict = {"role": "assistant", "content": content}
    if tool_calls is not None:
        message["tool_calls"] = tool_calls
    return {"model": model,
            "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 1, "total_tokens": 6}}


TOOL_CALL = [{"id": "call_1", "type": "function",
              "function": {"name": "get_weather", "arguments": '{"city": "Paris"}'}}]


def _transport(handler) -> httpx.MockTransport:
    return httpx.MockTransport(handler)


def test_both_cases_pass():
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert request.headers["Authorization"].startswith("Bearer ")
        if "tools" in payload:
            return httpx.Response(200, json=_chat_response(content=None, tool_calls=TOOL_CALL))
        return httpx.Response(200, json=_chat_response())

    result = connection_test.run_connection_test(_revision(), "sk-synthetic-key", transport=_transport(handler))
    assert result["ok"] is True
    assert result["basic"]["ok"] and result["basic"]["usage_reported"] is True
    assert result["tool_call"]["ok"] and result["tool_call"]["function_name"] == "get_weather"
    assert result["tool_call"]["arguments"] == {"city": "Paris"}
    assert "sk-synthetic-key" not in json.dumps(result, default=str)


def test_auth_failure_classified():
    def handler(request):
        return httpx.Response(401, json={"error": "bad key"})
    result = connection_test.run_connection_test(_revision(), "sk-synthetic-key", transport=_transport(handler))
    assert result["ok"] is False
    assert result["basic"]["error_code"] == "invalid_api_key"
    assert result["tool_call"]["error_code"] == "invalid_api_key"


def test_timeout_and_connect_error():
    def timeout_handler(request):
        raise httpx.ConnectTimeout("too slow")
    result = connection_test.run_connection_test(_revision(), "sk", transport=_transport(timeout_handler))
    assert result["basic"]["error_code"] == "timeout"

    def refused_handler(request):
        raise httpx.ConnectError("refused")
    result = connection_test.run_connection_test(_revision(), "sk", transport=_transport(refused_handler))
    assert result["basic"]["error_code"] == "connect_error"


def test_tool_call_missing_and_invalid_arguments():
    def missing_handler(request):
        payload = json.loads(request.content)
        if "tools" in payload:
            return httpx.Response(200, json=_chat_response(content="It is sunny."))
        return httpx.Response(200, json=_chat_response())
    result = connection_test.run_connection_test(_revision(), "sk", transport=_transport(missing_handler))
    assert result["ok"] is False and result["tool_call"]["error_code"] == "tool_call_missing"

    bad = [{"id": "c", "type": "function",
            "function": {"name": "get_weather", "arguments": "not-json"}}]
    def bad_args_handler(request):
        payload = json.loads(request.content)
        if "tools" in payload:
            return httpx.Response(200, json=_chat_response(content=None, tool_calls=bad))
        return httpx.Response(200, json=_chat_response())
    result = connection_test.run_connection_test(_revision(), "sk", transport=_transport(bad_args_handler))
    assert result["tool_call"]["error_code"] == "tool_arguments_invalid"


def test_empty_content_and_non_json():
    def empty_handler(request):
        return httpx.Response(200, json=_chat_response(content=""))
    result = connection_test.run_connection_test(_revision(), "sk", transport=_transport(empty_handler))
    assert result["basic"]["error_code"] == "empty_response"

    def text_handler(request):
        return httpx.Response(200, text="<html>gateway error</html>")
    result = connection_test.run_connection_test(_revision(), "sk", transport=_transport(text_handler))
    assert result["basic"]["error_code"] == "unexpected_response"


def test_tool_choice_mode_escalation():
    """对象形式被拒（部分兼容网关只收字符串）时逐档降级，仍须拿到真实 tool_calls。"""
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        if "tools" in payload:
            calls.append(payload.get("tool_choice"))
            if isinstance(payload.get("tool_choice"), dict):
                return httpx.Response(400, json={"error": "cannot unmarshal object"})
            return httpx.Response(200, json=_chat_response(content=None, tool_calls=TOOL_CALL))
        return httpx.Response(200, json=_chat_response())

    result = connection_test.run_connection_test(_revision(), "sk", transport=_transport(handler))
    assert result["ok"] is True
    assert result["tool_call"]["tool_choice_mode"] == "required_string"
    assert calls[0] == {"type": "function", "function": {"name": "get_weather"}}
    assert calls[1] == "required"
    # 全部 400（无档可用）才判 http_error
    def all_400(request):
        payload = json.loads(request.content)
        if "tools" in payload:
            return httpx.Response(400, json={"error": "bad"})
        return httpx.Response(200, json=_chat_response())
    result = connection_test.run_connection_test(_revision(), "sk", transport=_transport(all_400))
    assert result["tool_call"]["error_code"] == "http_error"


def test_empty_function_name_accepted_single_tool():
    """兼容网关可能不回传 function.name：唯一声明工具时空名可接受；指名他者才失败。"""
    nameless = [{"id": "c", "type": "function", "function": {"name": "", "arguments": '{"city": "Paris"}'}}]
    other = [{"id": "c", "type": "function", "function": {"name": "boom", "arguments": '{"x": 1}'}}]

    def handler(tool_calls):
        def h(request: httpx.Request) -> httpx.Response:
            payload = json.loads(request.content)
            if "tools" in payload:
                return httpx.Response(200, json=_chat_response(content=None, tool_calls=tool_calls))
            return httpx.Response(200, json=_chat_response())
        return h

    result = connection_test.run_connection_test(_revision(), "sk", transport=_transport(handler(nameless)))
    assert result["tool_call"]["ok"] is True
    assert result["tool_call"]["function_name"] == "get_weather"
    assert result["tool_call"]["arguments"] == {"city": "Paris"}

    result = connection_test.run_connection_test(_revision(), "sk", transport=_transport(handler(other)))
    assert result["tool_call"]["ok"] is False
    assert result["tool_call"]["error_code"] == "tool_target_mismatch"


def test_missing_key_fails_fast():
    with pytest.raises(connection_test.ConnectionTestError):
        connection_test.run_connection_test(_revision(), None, transport=_transport(lambda r: httpx.Response(200)))


def test_timeout_capped_by_test_limit():
    # 修订配置 120s 超时，测试单请求上限 30s：不实际等待，仅验证封顶计算
    revision = _revision(timeout_ms=120000)
    def slow_handler(request):
        raise httpx.ReadTimeout("slow")
    import time
    started = time.perf_counter()
    result = connection_test.run_connection_test(revision, "sk", transport=_transport(slow_handler))
    assert time.perf_counter() - started < 10
    assert result["basic"]["error_code"] == "timeout"


# ---- P04-07 计量材料（每次实际请求一条） --------------------------------


def test_meter_material_captured_both_cases():
    """双项通过：2 条计量材料（basic + tool），usage/model/请求 ID 如实捕获。"""
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        if "tools" in payload:
            return httpx.Response(200, json=_chat_response(content=None, tool_calls=TOOL_CALL))
        return httpx.Response(200, json=_chat_response())

    result = connection_test.run_connection_test(_revision(), "sk-synthetic-key", transport=_transport(handler))
    requests_ = result["requests"]
    assert len(requests_) == 2
    assert [m["attempt_no"] for m in requests_] == [1, 2]
    assert [m["step_ref"] for m in requests_] == ["basic", "tool:forced_object"]
    assert all(m["status"] == "succeeded" and m["error_code"] is None for m in requests_)
    assert all(m["usage"]["total_tokens"] == 6 for m in requests_)
    assert all(m["responded_model"] == "deepseek-flash" for m in requests_)
    assert all(m["call_id"] and m["started_at"] and m["finished_at"] for m in requests_)
    assert "sk-synthetic-key" not in json.dumps(result["requests"], default=str)


def test_meter_material_records_ladder_and_errors():
    """对象形式 400 → 降级成功：3 条材料，降级请求按 failed 计量、usage 仅成功侧。"""
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        if "tools" in payload:
            if isinstance(payload.get("tool_choice"), dict):
                return httpx.Response(400, json={"error": "cannot unmarshal object"})
            return httpx.Response(200, json=_chat_response(content=None, tool_calls=TOOL_CALL))
        return httpx.Response(200, json=_chat_response())

    result = connection_test.run_connection_test(_revision(), "sk", transport=_transport(handler))
    requests_ = result["requests"]
    assert [m["step_ref"] for m in requests_] == ["basic", "tool:forced_object", "tool:required_string"]
    assert [m["status"] for m in requests_] == ["succeeded", "failed", "succeeded"]
    assert requests_[1]["error_code"] == "http_error" and requests_[1]["usage"] is None
    assert requests_[2]["usage"]["total_tokens"] == 6

    # 传输失败（超时）同样落材料：status=timeout
    def timeout_handler(request):
        raise httpx.ConnectTimeout("down")
    result = connection_test.run_connection_test(_revision(), "sk", transport=_transport(timeout_handler))
    assert [m["status"] for m in result["requests"]] == ["timeout", "timeout"]
    assert all(m["usage"] is None for m in result["requests"])

    # 语义判失败（HTTP 200 但无 tool_calls）：请求本身按成功计量，usage 如实
    def missing_handler(request):
        payload = json.loads(request.content)
        if "tools" in payload:
            return httpx.Response(200, json=_chat_response(content="no tool"))
        return httpx.Response(200, json=_chat_response())
    result = connection_test.run_connection_test(_revision(), "sk", transport=_transport(missing_handler))
    assert result["tool_call"]["error_code"] == "tool_call_missing"
    assert result["requests"][1]["status"] == "succeeded"  # 传输层事实
    assert result["requests"][1]["usage"]["total_tokens"] == 6
