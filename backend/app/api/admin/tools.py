"""管理端工具路由：P05 的 Agent 工具调用共用服务层。

P03-04 起以正式执行上下文运行：管理台路由级会话守卫（require_admin_access）放行后，
缺省为不受限管理路径；请求体 actor_user_id 指定目标用户时按其真实客户范围解析
（用户维护 API/身份表为唯一事实源），未知/停用/无授权用户 403 fail-closed。
P01/P02 的 X-Debug-User 调试头已移除。
"""

from __future__ import annotations

from fastapi import APIRouter

from app.infrastructure.errors import PermissionDeniedError
from app.modules.tools.authorization import get_actor_scope, unrestricted_actor
from app.modules.tools.query_database import (
    QueryDatabaseInput,
    QueryDatabaseResult,
    run_query_database,
)

router = APIRouter(prefix="/tools")


class AdminQueryBody(QueryDatabaseInput):
    """管理端查询：可带 actor_user_id 以目标用户的真实授权范围执行（审计/排障）。"""

    actor_user_id: str | None = None


@router.post("/query-database", response_model=QueryDatabaseResult)
async def query_database(body: AdminQueryBody) -> QueryDatabaseResult:
    """结构化查询演示业务库（demo-business）。错误统一走 {"error":{code,...}} 信封。"""
    if body.actor_user_id:
        actor = get_actor_scope(body.actor_user_id)
        if actor is None:
            raise PermissionDeniedError(
                "目标用户不存在、已停用或无授权范围", detail="actor_unresolvable"
            )
    else:
        actor = unrestricted_actor()
    query = QueryDatabaseInput(**body.model_dump(exclude={"actor_user_id"}))
    return await run_query_database(query, actor=actor)
