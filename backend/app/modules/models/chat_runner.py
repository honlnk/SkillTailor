"""聊天/流程运行与模型计量的接线（P04-07）。

把统一模型入口与 model_calls 落库组合成一次可调用单元：

- 新任务不传 pinned：在调用发起瞬间从当前指针固定配置修订（调用方应把
  返回的 pinned 随任务持久化，供子运行继承与旧任务恢复）。
- 传 pinned：按固定修订重建入口（恢复/继承），修订缺失或无 Key 时
  ModelEntryError 明确失败，不静默换配置。
- 调用结束后无论成功、失败、取消、超时，全部 attempt 都落 model_calls
  （重试分别计量）；usage 缺失/中断/取消/价格不完整时由 call_log 标记
  不完整与待确定金额，绝不显示确定零。
- 系统用途（连接测试等）用 CallContext(is_system=True)，不混入普通用户。
"""

from __future__ import annotations

import asyncio
from typing import Callable

from app.modules.models import call_log
from app.modules.models.call_log import ModelCall
from app.modules.models.model_entry import (
    AttemptRecord,
    CallContext,
    ModelCallResult,
    ModelEntry,
    PinnedModelConfig,
    build_entry,
    pin_current_config,
)


async def execute_metered_call(
    session,
    *,
    messages: list[dict],
    context: CallContext,
    pinned: PinnedModelConfig | None = None,
    tools: list[dict] | None = None,
    tool_choice=None,
    stream: bool = True,
    on_chunk: Callable[[dict], None] | None = None,
    cancel_event: asyncio.Event | None = None,
    transport=None,
    temperature: float | None = None,
    max_tokens: int | None = None,
) -> tuple[PinnedModelConfig, ModelCallResult, list[ModelCall]]:
    """执行一次逻辑调用并完整计量。

    返回 (固定配置, 调用结果, 计量行)。固定配置应随任务持久化；子运行与
    恢复场景把它作为 pinned 传入，保证继承父任务配置、不受之后切换影响。
    """
    if pinned is None:
        pinned = pin_current_config(session)
    entry: ModelEntry = build_entry(session, pinned)
    try:
        result = await entry.chat(
            messages=messages,
            tools=tools,
            tool_choice=tool_choice,
            stream=stream,
            context=context,
            on_chunk=on_chunk,
            cancel_event=cancel_event,
            transport=transport,
            temperature=temperature,
            max_tokens=max_tokens,
        )
    finally:
        await entry.aclose()
    rows = call_log.record_call_result(session, result, price_snapshot=entry.price_snapshot)
    return pinned, result, rows


def attempts_from_connection_test(requests: list[dict]) -> list[AttemptRecord]:
    """把连接测试的逐请求计量材料转成 AttemptRecord（归属由调用方给定）。"""
    return [
        AttemptRecord(
            call_id=m["call_id"],
            attempt_no=m["attempt_no"],
            status=m["status"],
            error_code=m["error_code"],
            started_at=m["started_at"],
            finished_at=m["finished_at"],
            responded_model=m["responded_model"],
            usage=m["usage"],
            request_id=m["request_id"],
            step_ref=m.get("step_ref"),
        )
        for m in requests
    ]
