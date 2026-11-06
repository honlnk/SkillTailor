"""元信息与健康检查。

区分存活（进程可响应）与依赖就绪（应用数据库、DB2Rest 网关可达）。
P10-08 增加 /limits：返回六类上限的实际生效值与来源，便于核对配置确实
被读取（此前 QUERY_MAX_LIMIT / QUERY_TIMEOUT_SECONDS 定义了却无人读取）。
"""

from __future__ import annotations

import time

import httpx
from fastapi import APIRouter
from pydantic import BaseModel

from app.infrastructure.config import get_settings
from app.infrastructure.db import get_engine
from app.infrastructure.limits import limits_snapshot

router = APIRouter(tags=["meta"])


class Liveness(BaseModel):
    status: str = "ok"
    process: str = "api"


class Dependency(BaseModel):
    name: str
    ready: bool
    detail: str | None = None


class Readiness(BaseModel):
    status: str
    dependencies: list[Dependency]


@router.get("/health/live", response_model=Liveness)
async def liveness() -> Liveness:
    return Liveness()


@router.get("/limits")
async def limits() -> dict:
    """六类运行上限的实际生效值与来源（default / env）。只读、无敏感值。"""
    return limits_snapshot().as_dict()


@router.get("/health/ready", response_model=Readiness)
async def readiness() -> Readiness:
    deps: list[Dependency] = []

    # 应用数据库
    try:
        start = time.monotonic()
        with get_engine().connect() as conn:
            conn.exec_driver_sql("SELECT 1")
        deps.append(Dependency(name="mysql", ready=True, detail=f"{(time.monotonic() - start) * 1000:.0f}ms"))
    except Exception as exc:  # noqa: BLE001
        deps.append(Dependency(name="mysql", ready=False, detail=str(exc)[:200]))

    # DB2Rest 网关：/actuator/health 无需鉴权（网关侧已显式排除）
    start = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            resp = await client.get(f"{get_settings().db2rest_url}/actuator/health")
        gateway_up = resp.status_code == 200 and resp.json().get("status") == "UP"
        detail = f"HTTP {resp.status_code}, {(time.monotonic() - start) * 1000:.0f}ms"
        deps.append(Dependency(name="db2rest", ready=gateway_up, detail=detail))
    except Exception as exc:  # noqa: BLE001
        deps.append(Dependency(name="db2rest", ready=False, detail=str(exc)[:200]))

    ready = all(d.ready for d in deps)
    return Readiness(status="ok" if ready else "unavailable", dependencies=deps)
