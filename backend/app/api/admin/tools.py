"""管理端工具调试路由：P01 验收与运维排查用的真实 HTTP 入口。

与 P05 的 Agent 工具调用共用服务层；开发环境可用 X-Debug-User 模拟测试用户 A/B
（见 authorization.resolve_request_actor），缺省为管理台不受限路径。
P03 身份认证落地后改为会话角色解析。
"""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.modules.tools.authorization import resolve_request_actor
from app.modules.tools.query_database import (
    QueryDatabaseInput,
    QueryDatabaseResult,
    run_query_database,
)

router = APIRouter(prefix="/tools")


@router.post("/query-database", response_model=QueryDatabaseResult)
async def query_database(body: QueryDatabaseInput, request: Request) -> QueryDatabaseResult:
    """结构化查询演示业务库（demo-business）。错误统一走 {"error":{code,...}} 信封。"""
    actor = resolve_request_actor(request)
    return await run_query_database(body, actor=actor)
