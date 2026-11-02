"""认证路由：登录、退出、当前用户、本人改密。

P03-03 起登录在响应体保留令牌（API 客户端 Bearer 兼容）的同时，按用途下发
HttpOnly 会话 Cookie（用户端/管理台各一枚，见 infrastructure.security）。
所有变更操作（登录/退出/改密）在携带会话 Cookie 时执行来源白名单校验（CSRF）。
所有错误经统一信封（code 区分 login_failed / account_disabled /
admin_role_required / session_invalid / session_revoked / session_expired /
session_purpose_mismatch / csrf_origin_rejected）。
"""

from __future__ import annotations

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from app.infrastructure.db import session_scope
from app.infrastructure.errors import UnauthorizedError
from app.infrastructure.security import (
    clear_session_cookie,
    enforce_mutation_origin,
    request_token,
    set_session_cookie,
)
from app.modules.identity import models, service, sessions

router = APIRouter(prefix="/auth")


class LoginBody(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)
    purpose: str = Field(pattern="^(user|admin)$")


class LoginResponse(BaseModel):
    token: str
    user_id: str
    username: str
    role: str
    must_reset_password: bool
    expires_at: str


class MeResponse(BaseModel):
    user_id: str
    username: str
    display_name: str | None
    role: str
    must_reset_password: bool


class ChangePasswordBody(BaseModel):
    old_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=12, max_length=256)


@router.post("/login", response_model=LoginResponse)
async def login(body: LoginBody, request: Request, response: Response) -> LoginResponse:
    enforce_mutation_origin(request)
    with session_scope() as db:
        result = sessions.login(db, username=body.username, password=body.password, purpose=body.purpose)
    set_session_cookie(response, token=result.token, purpose=body.purpose)
    return LoginResponse(
        token=result.token,
        user_id=result.user_id,
        username=result.username,
        role=result.role,
        must_reset_password=result.must_reset_password,
        expires_at=result.expires_at.isoformat(),
    )


@router.post("/logout")
async def logout(request: Request, response: Response) -> dict:
    enforce_mutation_origin(request)
    token, _ = request_token(request)
    if token:
        with session_scope() as db:
            revoked = sessions.logout(db, token=token)
    else:
        revoked = False
    # 未携带用途信息（Bearer 退出）时两端 Cookie 一并清理，清空不存在的键无害
    for purpose in models.SESSION_PURPOSES:
        clear_session_cookie(response, purpose=purpose)
    return {"revoked": revoked}


@router.get("/me", response_model=MeResponse)
async def me(request: Request) -> MeResponse:
    # 自识别不限定会话用途；用途隔离由各端具体端点强制（user/admin 路由守卫）
    token, _ = request_token(request)
    if not token:
        raise UnauthorizedError("缺少会话凭据", detail="session_invalid")
    with session_scope() as db:
        user = sessions.authenticate(db, token=token, purpose=None)
        return MeResponse(
            user_id=user.id,
            username=user.username,
            display_name=user.display_name,
            role=user.role,
            must_reset_password=user.must_reset_password,
        )


@router.post("/password")
async def change_password(body: ChangePasswordBody, request: Request) -> dict:
    enforce_mutation_origin(request)
    token, _ = request_token(request)
    if not token:
        raise UnauthorizedError("缺少会话凭据", detail="session_invalid")
    with session_scope() as db:
        user = sessions.authenticate(db, token=token, purpose=None)
        service.change_own_password(
            db, user_id=user.id, old_password=body.old_password,
            new_password=body.new_password, current_token=token,
        )
    return {"changed": True, "kept_session": "current", "revoked": "other_sessions"}
