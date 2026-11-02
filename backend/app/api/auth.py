"""认证路由：登录、退出、当前用户、本人改密。

P03-02 为 JSON 令牌形态（Authorization: Bearer）；P03-03 落地两端分离的
安全 Cookie、CSRF 与来源检查后由 Cookie 承载同一会话。
所有错误经统一信封（code 区分 login_failed / account_disabled /
session_invalid / session_revoked / session_expired / session_purpose_mismatch）。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field

from app.infrastructure.db import session_scope
from app.infrastructure.errors import UnauthorizedError
from app.modules.identity import service, sessions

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


def bearer_token(authorization: str | None = Header(default=None)) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise UnauthorizedError("缺少 Bearer 凭据", detail="session_invalid")
    return authorization[len("Bearer "):]


@router.post("/login", response_model=LoginResponse)
async def login(body: LoginBody) -> LoginResponse:
    with session_scope() as db:
        result = sessions.login(db, username=body.username, password=body.password, purpose=body.purpose)
        return LoginResponse(
            token=result.token,
            user_id=result.user_id,
            username=result.username,
            role=result.role,
            must_reset_password=result.must_reset_password,
            expires_at=result.expires_at.isoformat(),
        )


@router.post("/logout")
async def logout(token: str = Depends(bearer_token)) -> dict:
    with session_scope() as db:
        revoked = sessions.logout(db, token=token)
    return {"revoked": revoked}


@router.get("/me", response_model=MeResponse)
async def me(token: str = Depends(bearer_token)) -> MeResponse:
    # 自识别不限定会话用途；用途隔离由各端具体端点强制（P03-03 路由守卫）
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
async def change_password(body: ChangePasswordBody, token: str = Depends(bearer_token)) -> dict:
    with session_scope() as db:
        user = sessions.authenticate(db, token=token, purpose=None)
        service.change_own_password(
            db, user_id=user.id, old_password=body.old_password,
            new_password=body.new_password, current_token=token,
        )
    return {"changed": True, "kept_session": "current", "revoked": "other_sessions"}
