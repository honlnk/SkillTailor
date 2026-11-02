"""P03-01 回归：口令哈希/生成不变量（离线）与身份服务核心语义（真实 MySQL）。

完整在线验收见 tests/p03_01_verify_identity.py（迁移结构、downgrade/upgrade、
无公开注册面）。
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import delete, select

from app.infrastructure.db import get_session_factory
from app.infrastructure.errors import ConflictError, PermissionDeniedError, ValidationAppError
from app.modules.identity import models, service
from app.modules.identity.passwords import (
    generate_password,
    hash_password,
    validate_password_strength,
    verify_password,
)


# ---------- 离线：口令原语 ----------

def test_password_hash_verify_roundtrip():
    h = hash_password("correct horse battery staple")
    assert h.startswith("$argon2id$")
    assert verify_password(h, "correct horse battery staple") is True
    assert verify_password(h, "wrong password entirely!") is False


def test_password_malformed_hash_fails_closed():
    assert verify_password("not-a-hash", "whatever") is False
    assert verify_password("", "whatever") is False


def test_password_same_password_different_hash():
    h1 = hash_password("same-password-1234")
    h2 = hash_password("same-password-1234")
    assert h1 != h2
    assert verify_password(h1, "same-password-1234") and verify_password(h2, "same-password-1234")


def test_password_strength_rejects_short():
    with pytest.raises(ValidationAppError):
        validate_password_strength("short")
    with pytest.raises(ValidationAppError):
        hash_password("short")


def test_generate_password_properties():
    p1, p2 = generate_password(), generate_password()
    for p in (p1, p2):
        assert len(p) >= 20
        assert all(c.isalnum() or c in "-_" for c in p)
    assert p1 != p2
    assert p1.lower() not in {"admin", "password", "admin123", "123456"}


# ---------- 在线：服务语义（真实 MySQL） ----------

def _cleanup(session, prefix: str) -> None:
    user_ids = list(
        session.execute(
            select(models.User.id).where(models.User.username.like(f"{prefix}%"))
        ).scalars()
    )
    if user_ids:
        session.execute(
            delete(models.UserCustomerScope).where(models.UserCustomerScope.user_id.in_(user_ids))
        )
        session.execute(
            delete(models.AuthSession).where(models.AuthSession.user_id.in_(user_ids))
        )
        session.execute(delete(models.User).where(models.User.id.in_(user_ids)))
    session.commit()


def test_bootstrap_idempotent_keeps_existing_password():
    session = get_session_factory()()
    prefix = f"t-ident-{uuid.uuid4().hex[:8]}"
    name = f"{prefix}-admin"
    try:
        first = service.bootstrap_default_admin(session, username=name, password="bootstrap-pw-123456")
        assert first.created is True
        assert first.generated_password is None
        hash_before = session.execute(
            select(models.User.password_hash).where(models.User.username == name)
        ).scalar_one()

        again = service.bootstrap_default_admin(session, username=name, password="other-pw-654321")
        assert again.created is False
        hash_after = session.execute(
            select(models.User.password_hash).where(models.User.username == name)
        ).scalar_one()
        assert hash_after == hash_before
    finally:
        _cleanup(session, prefix)
        session.close()


def test_bootstrap_generated_password_requires_reset():
    session = get_session_factory()()
    prefix = f"t-ident-{uuid.uuid4().hex[:8]}"
    name = f"{prefix}-admin"
    try:
        result = service.bootstrap_default_admin(session, username=name, password=None)
        assert result.created is True
        assert result.generated_password is not None and len(result.generated_password) >= 20

        row = session.execute(
            select(
                models.User.password_hash, models.User.must_reset_password, models.User.role
            ).where(models.User.username == name)
        ).one()
        assert row.role == models.ROLE_ADMIN
        assert row.must_reset_password is True
        assert verify_password(row.password_hash, result.generated_password) is True
        assert result.generated_password != name
    finally:
        _cleanup(session, prefix)
        session.close()


def test_create_user_requires_admin_actor():
    session = get_session_factory()()
    prefix = f"t-ident-{uuid.uuid4().hex[:8]}"
    try:
        with pytest.raises(PermissionDeniedError):
            service.create_user(
                session, actor_role=models.ROLE_USER,
                username=f"{prefix}-u1", password="initial-pw-123456",
            )
        with pytest.raises(PermissionDeniedError):
            service.create_user(
                session, actor_role="anonymous",
                username=f"{prefix}-u2", password="initial-pw-123456",
            )
    finally:
        _cleanup(session, prefix)
        session.close()


def test_create_user_conflict_and_scope_rows():
    session = get_session_factory()()
    prefix = f"t-ident-{uuid.uuid4().hex[:8]}"
    name = f"{prefix}-u1"
    try:
        user, generated = service.create_user(
            session, actor_role=models.ROLE_ADMIN, username=name,
            password="initial-pw-123456", display_name="测试用户",
            customer_ids=[27, 1, 27],
        )
        assert generated is None
        assert user.role == models.ROLE_USER and user.status == models.STATUS_ACTIVE
        assert user.must_reset_password is True
        assert service.get_customer_scope(session, user.id) == [1, 27]

        with pytest.raises(ConflictError):
            service.create_user(
                session, actor_role=models.ROLE_ADMIN, username=name,
                password="another-pw-654321",
            )
    finally:
        _cleanup(session, prefix)
        session.close()


def test_replace_customer_scope_is_idempotent_set():
    session = get_session_factory()()
    prefix = f"t-ident-{uuid.uuid4().hex[:8]}"
    name = f"{prefix}-u1"
    try:
        user, _ = service.create_user(
            session, actor_role=models.ROLE_ADMIN, username=name,
            password="initial-pw-123456", customer_ids=[3, 1],
        )
        assert service.replace_customer_scope(session, user_id=user.id, customer_ids=[27, 1, 27]) == [1, 27]
        assert service.get_customer_scope(session, user.id) == [1, 27]
        assert service.replace_customer_scope(session, user_id=user.id, customer_ids=[]) == []
    finally:
        _cleanup(session, prefix)
        session.close()
