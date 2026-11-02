"""P03-02 回归：登录/会话生命周期/凭据重置核心不变量（真实 MySQL）。

HTTP 层与更完整场景见 tests/p03_02_verify_auth.py（TestClient 真实请求）。
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import delete, select

from app.infrastructure.db import get_session_factory
from app.infrastructure.errors import PermissionDeniedError, UnauthorizedError
from app.modules.identity import models, service, sessions
from app.modules.identity.passwords import verify_password


def _cleanup(session, prefix: str) -> None:
    ids = list(
        session.execute(select(models.User.id).where(models.User.username.like(f"{prefix}%"))).scalars()
    )
    if ids:
        session.execute(
            delete(models.AuthSession).where(models.AuthSession.user_id.in_(ids))
        )
        session.execute(
            delete(models.UserCustomerScope).where(models.UserCustomerScope.user_id.in_(ids))
        )
        session.execute(delete(models.User).where(models.User.id.in_(ids)))
    session.commit()


@pytest.fixture()
def env():
    session = get_session_factory()()
    prefix = f"t-auth-{uuid.uuid4().hex[:8]}"
    yield session, prefix
    _cleanup(session, prefix)
    session.close()


def _mk_user(session, prefix, name, password="initial-pw-123456", **kwargs):
    user, _ = service.create_user(
        session, actor_role=models.ROLE_ADMIN, username=f"{prefix}-{name}",
        password=password, **kwargs,
    )
    return user


def test_login_stores_token_hash_not_raw(env):
    session, prefix = env
    user = _mk_user(session, prefix, "u1")
    result = sessions.login(session, username=user.username, password="initial-pw-123456", purpose="user")
    session.commit()

    raw_in_db = session.execute(
        select(models.AuthSession.token_hash).where(models.AuthSession.user_id == user.id)
    ).scalars().all()
    assert sessions.hash_token(result.token) in raw_in_db
    assert result.token not in raw_in_db

    assert user.last_login_at is not None


def test_login_failures_uniform(env):
    session, prefix = env
    _mk_user(session, prefix, "u1")
    with pytest.raises(UnauthorizedError) as wrong:
        sessions.login(session, username=f"{prefix}-u1", password="wrong-password-x", purpose="user")
    assert wrong.value.detail == "login_failed"
    with pytest.raises(UnauthorizedError) as unknown:
        sessions.login(session, username=f"{prefix}-ghost", password="whatever-pass-x", purpose="user")
    assert unknown.value.detail == "login_failed"


def test_login_disabled_account_rejected(env):
    session, prefix = env
    user = _mk_user(session, prefix, "u1")
    user.status = models.STATUS_DISABLED
    session.commit()
    with pytest.raises(PermissionDeniedError) as err:
        sessions.login(session, username=user.username, password="initial-pw-123456", purpose="user")
    assert err.value.detail == "account_disabled"


def test_authenticate_checks_purpose_expiry_revocation(env):
    session, prefix = env
    user = _mk_user(session, prefix, "u1")
    ok = sessions.login(session, username=user.username, password="initial-pw-123456", purpose="user")
    session.commit()

    me = sessions.authenticate(session, token=ok.token, purpose="user")
    assert me.id == user.id

    with pytest.raises(UnauthorizedError) as mismatch:
        sessions.authenticate(session, token=ok.token, purpose="admin")
    assert mismatch.value.detail == "session_purpose_mismatch"

    assert sessions.logout(session, token=ok.token) is True
    session.commit()
    with pytest.raises(UnauthorizedError) as revoked:
        sessions.authenticate(session, token=ok.token, purpose="user")
    assert revoked.value.detail == "session_revoked"

    assert sessions.logout(session, token=ok.token) is False  # 幂等

    expired = sessions.login(
        session, username=user.username, password="initial-pw-123456", purpose="user", ttl_hours=0
    )
    session.commit()
    with pytest.raises(UnauthorizedError) as exp:
        sessions.authenticate(session, token=expired.token, purpose="user")
    assert exp.value.detail == "session_expired"


def test_change_own_password_revokes_other_sessions(env):
    session, prefix = env
    user = _mk_user(session, prefix, "u1")
    s1 = sessions.login(session, username=user.username, password="initial-pw-123456", purpose="user")
    s2 = sessions.login(session, username=user.username, password="initial-pw-123456", purpose="user")
    session.commit()

    with pytest.raises(UnauthorizedError) as bad_old:
        service.change_own_password(
            session, user_id=user.id, old_password="wrong-old-pw-1", new_password="brand-new-pw-777",
            current_token=s1.token,
        )
    assert bad_old.value.detail == "old_password_mismatch"

    service.change_own_password(
        session, user_id=user.id, old_password="initial-pw-123456",
        new_password="brand-new-pw-777", current_token=s1.token,
    )
    session.commit()

    sessions.authenticate(session, token=s1.token, purpose="user")  # 当前会话保留
    with pytest.raises(UnauthorizedError) as gone:
        sessions.authenticate(session, token=s2.token, purpose="user")
    assert gone.value.detail == "session_revoked"

    row = session.execute(
        select(models.User.password_hash, models.User.must_reset_password)
        .where(models.User.id == user.id)
    ).one()
    assert verify_password(row.password_hash, "brand-new-pw-777")
    assert row.must_reset_password is False


def test_admin_reset_revokes_all_and_requires_reset(env):
    session, prefix = env
    target = _mk_user(session, prefix, "u1")
    live = sessions.login(session, username=target.username, password="initial-pw-123456", purpose="user")
    session.commit()

    with pytest.raises(PermissionDeniedError):
        service.admin_reset_password(session, actor_role=models.ROLE_USER, user_id=target.id)

    _, generated = service.admin_reset_password(session, actor_role=models.ROLE_ADMIN, user_id=target.id)
    session.commit()
    assert generated is not None and len(generated) >= 20

    with pytest.raises(UnauthorizedError) as gone:
        sessions.authenticate(session, token=live.token, purpose="user")
    assert gone.value.detail == "session_revoked"

    relogin = sessions.login(session, username=target.username, password=generated, purpose="user")
    assert relogin.must_reset_password is True

    row = session.execute(
        select(models.User.must_reset_password).where(models.User.id == target.id)
    ).scalar_one()
    assert row is True


def test_admin_reset_writes_must_reset_even_with_stale_identity_map(env):
    """跨会话改密后再由旧会话重置：must_reset 必须真实落库（列 UPDATE 语义）。"""
    session, prefix = env
    target = _mk_user(session, prefix, "u1")

    # 另一会话（等价 HTTP 端点）先把 must_reset 清为 False 并提交
    other = get_session_factory()()
    try:
        service.change_own_password(
            other, user_id=target.id, old_password="initial-pw-123456",
            new_password="changed-in-other-9",
        )
    finally:
        other.close()
    session.commit()  # 结束旧快照

    _, generated = service.admin_reset_password(session, actor_role=models.ROLE_ADMIN, user_id=target.id)
    session.commit()

    # 用全新会话（等价下一个 HTTP 请求）从 DB 读真实值
    fresh = get_session_factory()()
    try:
        row = fresh.execute(
            select(models.User.must_reset_password, models.User.password_hash)
            .where(models.User.id == target.id)
        ).one()
        from app.modules.identity.passwords import verify_password as vp
        assert row[0] is True, "must_reset_password 未真实写入（身份映射同值赋值漏写）"
        assert vp(row[1], generated)
        relogin = sessions.login(fresh, username=target.username, password=generated, purpose="user")
        assert relogin.must_reset_password is True
    finally:
        fresh.close()
