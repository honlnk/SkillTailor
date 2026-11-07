"""P03-03 会话 Cookie、来源校验与端点会话守卫。

设计：
- 用户端与管理台各一枚 Cookie（不同名称；同主机不同端口的开发环境也可共存），
  HttpOnly + SameSite=Lax；正式环境 COOKIE_SECURE=true 走 Secure，并可用
  USER/ADMIN_COOKIE_DOMAIN 限定各自主机域。
- 变更操作（非 GET/HEAD/OPTIONS）在携带会话 Cookie 时强制 Origin/Referer
  白名单校验（csrf_origin_rejected）；无 Cookie 的请求（纯 API 客户端）不受影响。
- require_user_session / require_admin_session 依赖：purpose 域 + （管理端）角色
  双重校验；用户端令牌过不了管理端校验，普通账号的管理台会话也过不了角色关。
"""

from __future__ import annotations

from fastapi import Request, Response
from fastapi.security.utils import get_authorization_scheme_param

from app.infrastructure.config import get_settings
from app.infrastructure.db import session_scope
from app.infrastructure.errors import PermissionDeniedError, UnauthorizedError
from app.modules.identity import models, sessions

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
CSRF_REASON = "csrf_origin_rejected"


def cookie_name(purpose: str) -> str:
    settings = get_settings()
    if purpose == models.SESSION_PURPOSE_ADMIN:
        return settings.admin_cookie_name
    if purpose == models.SESSION_PURPOSE_USER:
        return settings.user_cookie_name
    raise ValueError(f"unknown purpose: {purpose}")


def set_session_cookie(response: Response, *, token: str, purpose: str) -> None:
    settings = get_settings()
    kwargs: dict = {
        "key": cookie_name(purpose),
        "value": token,
        "httponly": True,
        "samesite": "lax",
        "secure": settings.cookie_secure,
        "path": "/",
        "max_age": settings.session_ttl_hours * 3600,
    }
    domain = (
        settings.admin_cookie_domain
        if purpose == models.SESSION_PURPOSE_ADMIN
        else settings.user_cookie_domain
    )
    if domain:
        kwargs["domain"] = domain
    response.set_cookie(**kwargs)


def clear_session_cookie(response: Response, *, purpose: str) -> None:
    settings = get_settings()
    # delete_cookie 内部按 max_age=0/expires=0 下发清空指令
    kwargs: dict = {"key": cookie_name(purpose), "path": "/", "httponly": True}
    domain = (
        settings.admin_cookie_domain
        if purpose == models.SESSION_PURPOSE_ADMIN
        else settings.user_cookie_domain
    )
    if domain:
        kwargs["domain"] = domain
    response.delete_cookie(**kwargs)


def read_session_token(request: Request, purpose: str) -> str | None:
    return request.cookies.get(cookie_name(purpose))


def request_token(request: Request) -> tuple[str | None, str | None]:
    """取请求凭据：优先 Cookie（任一用途），其次 Authorization: Bearer。

    返回 (token, purpose_or_None)；Cookie 按 名称→用途 解析，Bearer 无法判用途
    （/me 自识别与既有的 Bearer 兼容路径用 None）。
    """
    for purpose in models.SESSION_PURPOSES:
        token = read_session_token(request, purpose)
        if token:
            return token, purpose
    auth = request.headers.get("Authorization")
    if auth:
        scheme, param = get_authorization_scheme_param(auth)
        if scheme.lower() == "bearer" and param:
            return param, None
    return None, None


def enforce_mutation_origin(request: Request) -> None:
    """携带会话 Cookie 的变更操作必须通过来源白名单（CSRF 纵深防御）。

    无会话 Cookie 的请求没有可伪造的凭据，直接放行（登录等首次请求、纯 API 客户端）。
    """
    if request.method in SAFE_METHODS:
        return
    has_session_cookie = any(read_session_token(request, p) for p in models.SESSION_PURPOSES)
    if not has_session_cookie:
        return
    origin = request.headers.get("Origin") or _referer_origin(request)
    allowed = get_settings().allowed_origins
    if origin not in allowed:
        raise PermissionDeniedError(
            "变更操作的来源不被信任", detail=CSRF_REASON
        )


def _referer_origin(request: Request) -> str | None:
    referer = request.headers.get("Referer")
    if not referer:
        return None
    # 提取 scheme://host[:port]
    from urllib.parse import urlsplit
    parts = urlsplit(referer)
    if not parts.scheme or not parts.netloc:
        return None
    return f"{parts.scheme}://{parts.netloc}"


def _authenticate_request(request: Request, purpose: str) -> models.User:
    """按指定用途认证：优先该用途 Cookie，其次 Bearer（用途由 authenticate 强制）。

    待改密会话（must_reset_password，问题 26/F1）在此统一拒绝：用户端与管理台
    的全部业务读写只凭有效会话不得放行，否则首登改密只剩前端路由限制。
    /auth/*（me/password/logout）直接用 sessions.authenticate，不经本守卫，
    保留必要身份信息、改密与退出三条通道；改密后本检查自然恢复放行。
    """
    token = read_session_token(request, purpose)
    if not token:
        auth = request.headers.get("Authorization")
        if auth:
            scheme, param = get_authorization_scheme_param(auth)
            if scheme.lower() == "bearer" and param:
                token = param
    if not token:
        raise UnauthorizedError("缺少会话凭据", detail="session_invalid")
    with session_scope() as db:
        user = sessions.authenticate(db, token=token, purpose=purpose)
        if user.must_reset_password:
            raise PermissionDeniedError(
                "待改密会话仅允许改密与退出", detail="password_reset_required"
            )
        db.expunge(user)  # 脱离会话，路由层访问属性时不再触达已关闭的会话
        return user


def require_user_session(request: Request) -> models.User:
    """用户端会话守卫：仅接受用户端用途 Cookie。"""
    return _authenticate_request(request, models.SESSION_PURPOSE_USER)


def require_admin_session(request: Request) -> models.User:
    """管理台会话守卫：管理台用途 Cookie + 管理员角色，缺一不可。"""
    user = _authenticate_request(request, models.SESSION_PURPOSE_ADMIN)
    if user.role != models.ROLE_ADMIN:
        raise PermissionDeniedError("仅管理员可访问管理台接口", detail="admin_role_required")
    return user


def require_admin_access(request: Request) -> None:
    """管理台路由级访问控制（P03-03 建立；P03-04 起无凭据一律 401）。

    - 管理台会话凭据（admin Cookie / Bearer）→ 用途 + 角色双重校验；
    - 仅用户端会话 Cookie（已登录的非管理上下文）→ 直接 401；
    - 完全无凭据 → 401（P01/P02 的 X-Debug-User 调试回退已随正式执行上下文移除）。
    """
    enforce_mutation_origin(request)
    token = read_session_token(request, models.SESSION_PURPOSE_ADMIN)
    if not token:
        auth = request.headers.get("Authorization")
        if auth:
            scheme, param = get_authorization_scheme_param(auth)
            if scheme.lower() == "bearer" and param:
                token = param
    if not token:
        if read_session_token(request, models.SESSION_PURPOSE_USER):
            # 已持用户端会话的客户端同样拒绝（且不泄露可登录性差异）
            raise UnauthorizedError("用户端会话不能访问管理台接口", detail="session_purpose_mismatch")
        raise UnauthorizedError("缺少管理台会话凭据", detail="session_invalid")
    require_admin_session(request)
