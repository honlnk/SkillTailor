"""管理端用户维护 API（P03-04 创建/查询/范围/重置口令；P03-05 账号启停）。

全部经管理台路由级会话守卫（require_admin_access：管理台用途会话 + 管理员角色；
变更操作同时做来源白名单校验）。停用即撤销目标全部会话并失效授权缓存——
旧会话、旧执行上下文都不能继续操作。P09-07 起四类账号操作成败均落
admin_audit_log（审计 detail 不落口令，只记 password_generated 布尔值）。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.infrastructure.db import session_scope
from app.infrastructure.errors import AppError, NotFoundError
from app.infrastructure.security import require_admin_session
from app.modules.audit import service as audit
from app.modules.identity import models, service

router = APIRouter(prefix="/users")


class CreateUserBody(BaseModel):
    username: str = Field(min_length=2, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
    password: str | None = Field(default=None, min_length=12, max_length=256)
    display_name: str | None = Field(default=None, max_length=64)
    role: str = Field(pattern="^(user|admin)$")
    customer_ids: list[int] = Field(default_factory=list, max_length=500)


class UserView(BaseModel):
    user_id: str
    username: str
    display_name: str | None
    role: str
    status: str
    must_reset_password: bool
    customer_ids: list[int]


class CreateUserResponse(BaseModel):
    user: UserView
    initial_password: str | None  # 仅生成口令路径返回一次


class ReplaceScopesBody(BaseModel):
    customer_ids: list[int] = Field(max_length=500)


class ResetPasswordBody(BaseModel):
    password: str | None = Field(default=None, min_length=12, max_length=256)


class SetStatusBody(BaseModel):
    status: str = Field(pattern="^(active|disabled)$")


class SetStatusResponse(BaseModel):
    user: UserView
    revoked_sessions: int  # 本次停用撤销的会话数（重复停用为 0）


def _view(session, user: models.User) -> UserView:
    return UserView(
        user_id=user.id,
        username=user.username,
        display_name=user.display_name,
        role=user.role,
        status=user.status,
        must_reset_password=user.must_reset_password,
        customer_ids=service.get_customer_scope(session, user.id),
    )


def _get_user_or_404(session, user_id: str) -> models.User:
    user = session.execute(
        select(models.User).where(models.User.id == user_id)
    ).scalar_one_or_none()
    if user is None:
        raise NotFoundError("用户不存在", detail="user_not_found")
    return user


@router.post("", response_model=CreateUserResponse, status_code=201)
async def create_user(body: CreateUserBody, admin: models.User = Depends(require_admin_session)) -> CreateUserResponse:
    try:
        with session_scope() as db:
            user, generated = service.create_user(
                db,
                actor_role=admin.role,
                username=body.username,
                password=body.password,
                display_name=body.display_name,
                role=body.role,
                customer_ids=body.customer_ids,
            )
            db.refresh(user)
            view = CreateUserResponse(user=_view(db, user), initial_password=generated)
        audit.record(actor=admin, action="user.create", target_type="user",
                     target_id=user.id, target_label=user.username, ok=True,
                     detail={"role": user.role,
                             "customer_ids": body.customer_ids,
                             "password_generated": generated is not None})
        return view
    except AppError as exc:
        audit.record(actor=admin, action="user.create", target_type="user",
                     target_id="", target_label=body.username, ok=False,
                     error=exc, detail={"role": body.role})
        raise


@router.get("", response_model=list[UserView])
async def list_users(admin: models.User = Depends(require_admin_session)) -> list[UserView]:
    with session_scope() as db:
        users = db.execute(select(models.User).order_by(models.User.username)).scalars().all()
        return [_view(db, u) for u in users]


@router.get("/{user_id}", response_model=UserView)
async def get_user(user_id: str, admin: models.User = Depends(require_admin_session)) -> UserView:
    with session_scope() as db:
        return _view(db, _get_user_or_404(db, user_id))


@router.put("/{user_id}/scopes", response_model=UserView)
async def replace_scopes(
    user_id: str, body: ReplaceScopesBody, admin: models.User = Depends(require_admin_session)
) -> UserView:
    try:
        with session_scope() as db:
            user = _get_user_or_404(db, user_id)
            service.replace_customer_scope(db, user_id=user_id, customer_ids=body.customer_ids)
            db.commit()
            view = _view(db, user)
        audit.record(actor=admin, action="user.scopes", target_type="user",
                     target_id=user_id, target_label=user.username, ok=True,
                     detail={"customer_ids": body.customer_ids})
        return view
    except AppError as exc:
        audit.record(actor=admin, action="user.scopes", target_type="user",
                     target_id=user_id, ok=False, error=exc,
                     detail={"customer_ids": body.customer_ids})
        raise


@router.put("/{user_id}/status", response_model=SetStatusResponse)
async def set_status(
    user_id: str, body: SetStatusBody, admin: models.User = Depends(require_admin_session)
) -> SetStatusResponse:
    """账号启停（P03-05）：停用撤销全部会话 + 失效授权缓存；不允许停用自己。"""
    try:
        with session_scope() as db:
            _get_user_or_404(db, user_id)
            user, revoked = service.set_user_status(
                db,
                actor_user_id=admin.id,
                actor_role=admin.role,
                target_user_id=user_id,
                status=body.status,
            )
            view = SetStatusResponse(user=_view(db, user), revoked_sessions=revoked)
        audit.record(actor=admin, action="user.status", target_type="user",
                     target_id=user_id, target_label=user.username, ok=True,
                     detail={"status": body.status, "revoked_sessions": revoked})
        return view
    except AppError as exc:
        audit.record(actor=admin, action="user.status", target_type="user",
                     target_id=user_id, ok=False, error=exc,
                     detail={"status": body.status})
        raise


@router.post("/{user_id}/reset-password")
async def reset_password(
    user_id: str, body: ResetPasswordBody, admin: models.User = Depends(require_admin_session)
) -> dict:
    try:
        with session_scope() as db:
            _get_user_or_404(db, user_id)  # 归属校验 + 404 语义
            user, generated = service.admin_reset_password(
                db, actor_role=admin.role, user_id=user_id, new_password=body.password
            )
        audit.record(actor=admin, action="user.reset_password",
                     target_type="user", target_id=user_id,
                     target_label=user.username, ok=True,
                     detail={"password_generated": generated is not None})
        return {
            "reset": True,
            "initial_password": generated,  # 未显式指定口令时一次性返回
            "revoked_sessions": "all",
            "must_reset_password": True,
        }
    except AppError as exc:
        audit.record(actor=admin, action="user.reset_password",
                     target_type="user", target_id=user_id, ok=False,
                     error=exc)
        raise
