"""用户端运行记录路由（P07-08）：跨技能的技能运行列表。

与 /skills/{id}/runs 同一 inspection 服务（行结构一致）；此处不经过技能
路径——技能可能已被删除，运行行自带内容快照（skill_id/skill_name/版本）
保证历史可查。单运行详情复用 GET /runs/{run_id}（conversations 路由，
技能运行分支返回 inspection 详情——含等待中的原问题）；答案仍经对话问题
端点提交（详情返回 conversation_id 供前端定位）。重新执行 = 再次
POST /skills/{id}/runs（创建新运行，不复用旧运行）。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from app.infrastructure.db import session_scope
from app.infrastructure.security import require_user_session
from app.modules.identity import models
from app.modules.conversations import service as conversation_service
from app.modules.skills import inspection

router = APIRouter()


@router.get("/runs")
async def my_runs(
    limit: int = Query(20, ge=1, le=50),
    user: models.User = Depends(require_user_session),
) -> dict:
    """本人全部技能运行（跨技能聚合，新在前）：状态/模式/版本/执行路径。"""
    with session_scope() as session:
        return {"runs": inspection.list_all_skill_runs(
            session, actor_user_id=user.id, limit=limit)}


@router.post("/runs/{run_id}/stop")
async def stop_run(
    run_id: str,
    user: models.User = Depends(require_user_session),
) -> dict:
    """运行记录页取消入口（R3.6）：待确认/等待运行即时取消，运行中受理为
    停止中。与对话停止同一取消语义（问题失效、任务作废、事件落库、子运行
    传播）；确认、拒绝走答案端点，三者语义分离。他人运行 404。"""
    with session_scope() as session:
        return conversation_service.stop_run(
            session, run_id=run_id, owner_user_id=user.id)
