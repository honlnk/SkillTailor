"""P10-08 运行上限集中声明与记录。

此前各类上限散落在模块常量里（包大小在 skills/storage、轮次在 agent/loop、
事件批量在 conversations/events、查询在 tools/data_catalog），配置项
QUERY_MAX_LIMIT / QUERY_TIMEOUT_SECONDS 定义了却从未被读取。本模块把六类
上限收敛为一处声明，并说明每一项的生效值与来源（default / env），供
`GET /api/meta/limits` 与管理端只读页展示——配置要能被看到，才算记录。

六类上限：
1. 包大小：单文件、references 数量、文件总数、总字节；
2. 查询量：条数上限、偏移上限、查询超时；
3. 模型轮次：单次运行模型调用轮数；
4. 工具次数：单次运行工具调用总数（含制作循环内的校验/保存配额）；
5. 超时：运行总预算、模型请求超时上下限、查询超时、租约；
6. 事件窗口：一次读取的事件批量上限与事件保留天数。

默认值与既有常量保持一致；环境变量只影响本进程读取到的值，不落库、不写日志。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

_TRUE = {"1", "true", "yes", "on"}


def _int_env(name: str, default: int) -> tuple[int, str]:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default, "default"
    try:
        value = int(raw)
    except ValueError:
        return default, "default(invalid)"
    if value <= 0:
        return default, "default(invalid)"
    return value, "env"


def _float_env(name: str, default: float) -> tuple[float, str]:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default, "default"
    try:
        value = float(raw)
    except ValueError:
        return default, "default(invalid)"
    if value <= 0:
        return default, "default(invalid)"
    return value, "env"


@dataclass(frozen=True)
class LimitEntry:
    """一项上限：键、值、单位、说明与来源。"""

    key: str
    value: int | float | bool
    unit: str
    description: str
    source: str = "default"

    def as_dict(self) -> dict:
        return {
            "key": self.key,
            "value": self.value,
            "unit": self.unit,
            "description": self.description,
            "source": self.source,
        }


@dataclass(frozen=True)
class PackageLimits:
    """1. 包大小：个人修订与共享版本共用同一套限制。"""

    max_path_chars: int = 256
    max_reference_files: int = 8
    max_total_files: int = 11
    max_total_bytes: int = 2 * 1_048_576
    skill_md_max_bytes: int = 64 * 1024
    workflow_json_max_bytes: int = 1_048_576
    examples_json_max_bytes: int = 256 * 1024
    reference_max_bytes: int = 256 * 1024

    def entries(self) -> list[LimitEntry]:
        return [
            LimitEntry("package.max_path_chars", self.max_path_chars, "字符",
                       "单个文件路径长度上限"),
            LimitEntry("package.max_reference_files", self.max_reference_files, "个",
                       "references/ 下可放的文件数"),
            LimitEntry("package.max_total_files", self.max_total_files, "个",
                       "全包文件总数（3 个固定文件 + references）"),
            LimitEntry("package.max_total_bytes", self.max_total_bytes, "字节",
                       "全包总字节（UTF-8）"),
            LimitEntry("package.skill_md_max_bytes", self.skill_md_max_bytes, "字节",
                       "SKILL.md 单文件上限"),
            LimitEntry("package.workflow_json_max_bytes", self.workflow_json_max_bytes, "字节",
                       "workflow.json 单文件上限（与校验器 MAX_BYTES 一致）"),
            LimitEntry("package.examples_json_max_bytes", self.examples_json_max_bytes, "字节",
                       "examples.json 单文件上限"),
            LimitEntry("package.reference_max_bytes", self.reference_max_bytes, "字节",
                       "单篇 references 文件上限"),
        ]


@dataclass(frozen=True)
class QueryLimits:
    """2. 查询量：条数、偏移与超时。资源目录可各自更严，此为全局闸门。"""

    max_limit: int = 200
    max_offset: int = 10_000
    default_limit: int = 20
    timeout_seconds: float = 10.0
    request_timeout_cap_ms: int = 8_000

    def entries(self) -> list[LimitEntry]:
        return [
            LimitEntry("query.max_limit", self.max_limit, "行",
                       "单次查询返回行数上限（资源目录更严时取更小值）"),
            LimitEntry("query.max_offset", self.max_offset, "行",
                       "分页偏移上限，超过按上限截断"),
            LimitEntry("query.default_limit", self.default_limit, "行",
                       "未显式指定 limit 时的默认行数"),
            LimitEntry("query.timeout_seconds", self.timeout_seconds, "秒",
                       "查询超时上限（资源超时更严时取更小值）"),
            LimitEntry("query.request_timeout_cap_ms", self.request_timeout_cap_ms, "毫秒",
                       "适配层单次请求超时硬上限"),
        ]


@dataclass(frozen=True)
class AgentLimitsConfig:
    """3/4/5. 模型轮次、工具次数与运行总预算。"""

    max_model_rounds: int = 8
    max_tool_calls: int = 16
    total_budget_seconds: float = 300.0
    max_validations_per_run: int = 5
    max_submissions_per_run: int = 5

    def entries(self) -> list[LimitEntry]:
        return [
            LimitEntry("agent.max_model_rounds", self.max_model_rounds, "轮",
                       "单次运行模型调用轮数上限"),
            LimitEntry("agent.max_tool_calls", self.max_tool_calls, "次",
                       "单次运行工具调用总数上限"),
            LimitEntry("agent.total_budget_seconds", self.total_budget_seconds, "秒",
                       "单次运行总耗时预算（用户等待时间不计入）"),
            LimitEntry("agent.max_validations_per_run", self.max_validations_per_run, "次",
                       "制作循环内 validate_workflow 上限"),
            LimitEntry("agent.max_submissions_per_run", self.max_submissions_per_run, "次",
                       "制作循环内 create/save_draft 上限"),
        ]


@dataclass(frozen=True)
class TimeoutLimits:
    """5. 超时：模型请求与租约。"""

    model_timeout_default_ms: int = 120_000
    model_timeout_min_ms: int = 1_000
    model_timeout_max_ms: int = 600_000
    worker_lease_seconds: int = 60
    session_ttl_hours: int = 24

    def entries(self) -> list[LimitEntry]:
        return [
            LimitEntry("timeout.model_request_default_ms", self.model_timeout_default_ms, "毫秒",
                       "Provider 未单独配置时的模型请求超时"),
            LimitEntry("timeout.model_request_min_ms", self.model_timeout_min_ms, "毫秒",
                       "Provider 超时允许的最小值"),
            LimitEntry("timeout.model_request_max_ms", self.model_timeout_max_ms, "毫秒",
                       "Provider 超时允许的最大值"),
            LimitEntry("timeout.worker_lease_seconds", self.worker_lease_seconds, "秒",
                       "Worker 租约时长（不小于运行预算 + 60s）"),
            LimitEntry("timeout.session_ttl_hours", self.session_ttl_hours, "小时",
                       "登录会话有效期"),
        ]


@dataclass(frozen=True)
class EventLimits:
    """6. 事件窗口：一次读取批量与保留天数。"""

    batch_limit: int = 200
    retention_days: int = 30
    heartbeat_seconds: float = 15.0
    poll_interval_seconds: float = 0.5

    def entries(self) -> list[LimitEntry]:
        return [
            LimitEntry("event.batch_limit", self.batch_limit, "条",
                       "单次事件读取/SSE 补发的批量上限"),
            LimitEntry("event.retention_days", self.retention_days, "天",
                       "终态运行的事件保留天数（进行中运行永不清理）"),
            LimitEntry("event.heartbeat_seconds", self.heartbeat_seconds, "秒",
                       "SSE 具名心跳间隔"),
            LimitEntry("event.poll_interval_seconds", self.poll_interval_seconds, "秒",
                       "SSE 轮询新事件的间隔"),
        ]


@dataclass(frozen=True)
class Limits:
    """全部上限的快照；一次读取内保持一致。"""

    package: PackageLimits = field(default_factory=PackageLimits)
    query: QueryLimits = field(default_factory=QueryLimits)
    agent: AgentLimitsConfig = field(default_factory=AgentLimitsConfig)
    timeout: TimeoutLimits = field(default_factory=TimeoutLimits)
    event: EventLimits = field(default_factory=EventLimits)
    retention_keep_revisions: int = 20

    def entries(self) -> list[LimitEntry]:
        rows = (self.package.entries() + self.query.entries()
                + self.agent.entries() + self.timeout.entries()
                + self.event.entries())
        rows.append(LimitEntry("retention.keep_revisions", self.retention_keep_revisions, "个",
                               "每个技能保留的最近修订数；仍被运行/共享版本引用的修订永不清理"))
        return rows


def load_limits() -> tuple[Limits, list[LimitEntry]]:
    """按环境变量构造上限快照与逐项来源；非法值回退默认并标记。

    故意不做缓存：只有十几次 getenv，相对一次模型/查询请求可忽略；不缓存
    才能让改环境变量后下一次调用即生效（也让测试能直接覆盖后断言）。
    """
    query_max_limit, qml_src = _int_env("QUERY_MAX_LIMIT", 200)
    query_timeout, qts_src = _float_env("QUERY_TIMEOUT_SECONDS", 10.0)

    rounds, rounds_src = _int_env("AGENT_MAX_MODEL_ROUNDS", 8)
    tools, tools_src = _int_env("AGENT_MAX_TOOL_CALLS", 16)
    budget, budget_src = _float_env("AGENT_TOTAL_BUDGET_SECONDS", 300.0)

    event_window, ew_src = _int_env("EVENT_RETENTION_DAYS", 30)
    batch, batch_src = _int_env("EVENT_BATCH_LIMIT", 200)
    keep, keep_src = _int_env("RETENTION_KEEP_REVISIONS", 20)

    package = PackageLimits()
    query = QueryLimits(max_limit=query_max_limit, timeout_seconds=query_timeout)
    agent = AgentLimitsConfig(max_model_rounds=rounds, max_tool_calls=tools,
                              total_budget_seconds=budget)
    timeout = TimeoutLimits()
    event = EventLimits(batch_limit=batch, retention_days=event_window)

    rows = [
        *package.entries(),
        *query.entries(),
        *agent.entries(),
        *timeout.entries(),
        *event.entries(),
        LimitEntry("retention.keep_revisions", keep, "个",
                   "每个技能保留的最近修订数；仍被运行/共享版本引用的修订永不清理"),
    ]
    sources = {
        "query.max_limit": qml_src,
        "query.timeout_seconds": qts_src,
        "agent.max_model_rounds": rounds_src,
        "agent.max_tool_calls": tools_src,
        "agent.total_budget_seconds": budget_src,
        "event.retention_days": ew_src,
        "event.batch_limit": batch_src,
        "retention.keep_revisions": keep_src,
    }
    overridden = [LimitEntry(r.key, r.value, r.unit, r.description,
                             sources.get(r.key, r.source)) for r in rows]
    limits = Limits(package=package, query=query, agent=agent, timeout=timeout,
                    event=event, retention_keep_revisions=keep)
    return limits, overridden


@dataclass(frozen=True)
class LimitsSnapshot:
    """对外呈现：分类上限 + 逐项来源。"""

    limits: Limits
    entries: list[LimitEntry]

    def as_dict(self) -> dict:
        return {
            "categories": {
                "package": self.limits.package.__dict__,
                "query": self.limits.query.__dict__,
                "agent": self.limits.agent.__dict__,
                "timeout": self.limits.timeout.__dict__,
                "event": self.limits.event.__dict__,
                "retention": {"keep_revisions": self.limits.retention_keep_revisions},
            },
            "entries": [e.as_dict() for e in self.entries],
            "overridden": [e.key for e in self.entries if e.source == "env"],
        }


def limits_snapshot() -> LimitsSnapshot:
    limits, entries = load_limits()
    return LimitsSnapshot(limits=limits, entries=list(entries))
