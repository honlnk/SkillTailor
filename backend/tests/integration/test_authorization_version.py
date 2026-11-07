"""P21/F1 回归：持久化授权版本与订单白名单缓存的版本隔离（失败先行）。

问题：订单白名单进程内缓存仅按用户 id 命中，改权只清当前进程——独立
Worker 进程可无限期沿用旧范围。修复口径：客户范围/账号状态变化在同一
事务递增 users.authorization_version；缓存键必须含授权版本与当前范围，
跨进程经版本号自然失效。
"""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import uuid

import pytest
from sqlalchemy import select

from app.infrastructure.db import get_session_factory
from app.modules.identity import models as identity_models
from app.modules.identity import service as identity_service
from app.modules.tools.authorization import (
    ActorScope,
    actor_conditions,
    get_actor_scope,
)

PASSWORD = "t-P21f1-pw-abcdef-123456"
CUSTOMER_A, CUSTOMER_B = 1, 3  # 演示数据：客户1→订单{44,71}，客户3→{36,63,81}，不相交


@pytest.fixture()
def user():
    session = get_session_factory()()
    prefix = f"t-p21f1-{uuid.uuid4().hex[:8]}"
    account, _ = identity_service.create_user(
        session, actor_role="admin", username=f"{prefix}-u",
        password=PASSWORD, display_name="P21/F1 用户",
        customer_ids=[CUSTOMER_A])
    session.commit()
    yield account.id
    from tests.fixtures import cleanup_runs
    session.rollback()
    cleanup_runs(session, [account.id])
    session.execute(identity_models.UserCustomerScope.__table__.delete().where(
        identity_models.UserCustomerScope.user_id == account.id))
    session.execute(identity_models.User.__table__.delete().where(
        identity_models.User.id == account.id))
    session.commit()
    session.close()


def _version(session, user_id: str) -> int:
    return session.execute(select(
        identity_models.User.authorization_version).where(
        identity_models.User.id == user_id)).scalar_one()


# ---------------------------------------------------------------- 版本递增


def test_user_row_has_authorization_version_starting_at_one(user):
    session = get_session_factory()()
    try:
        assert _version(session, user) == 1  # 既有/新数据从初始版本开始
    finally:
        session.close()


def test_scope_replacement_bumps_version_in_same_transaction(user):
    session = get_session_factory()()
    try:
        before = _version(session, user)
        identity_service.replace_customer_scope(
            session, user_id=user, customer_ids=[CUSTOMER_B])
        session.commit()
        assert _version(session, user) == before + 1
    finally:
        session.close()


def test_status_change_bumps_version(user):
    session = get_session_factory()()
    try:
        before = _version(session, user)
        identity_service.set_user_status(
            session, actor_role="admin", actor_user_id="someone-else",
            target_user_id=user, status="disabled")
        assert _version(session, user) == before + 1
        identity_service.set_user_status(
            session, actor_role="admin", actor_user_id="someone-else",
            target_user_id=user, status="active")
        assert _version(session, user) == before + 2
        session.commit()
    finally:
        session.close()


# ---------------------------------------------------------------- 上下文与缓存


def test_actor_scope_carries_version_and_customers(user):
    scope = get_actor_scope(user)
    assert scope is not None
    assert scope.authorization_version == 1
    assert scope.customer_ids == frozenset({CUSTOMER_A})


@pytest.mark.asyncio
async def test_order_cache_isolated_by_version_not_user_only(user):
    """缓存命中必须含版本：改权后同进程内也不得沿用旧订单白名单。"""
    calls: list[ActorScope] = []

    async def fetch(actor: ActorScope) -> frozenset[int]:
        calls.append(actor)
        return frozenset({44, 71}) if CUSTOMER_A in actor.customer_ids \
            else frozenset({36, 63, 81})

    from app.modules.tools import data_catalog
    details = next(r for r in data_catalog.DEMO_BUSINESS.resources
                    if r.name == "order_details")

    scope_v1 = get_actor_scope(user)
    cond_v1 = await actor_conditions(details, scope_v1, fetch_order_ids=fetch)
    assert cond_v1[0].value == [44, 71]

    session = get_session_factory()()
    identity_service.replace_customer_scope(
        session, user_id=user, customer_ids=[CUSTOMER_B])
    session.commit()
    session.close()

    scope_v2 = get_actor_scope(user)
    assert scope_v2.authorization_version == scope_v1.authorization_version + 1
    cond_v2 = await actor_conditions(details, scope_v2, fetch_order_ids=fetch)
    assert cond_v2[0].value == [36, 63, 81]
    assert len(calls) == 2  # 新版本未命中旧缓存：每个版本各推导一次


def test_cleared_scope_rejected_fail_closed(user):
    session = get_session_factory()()
    try:
        identity_service.replace_customer_scope(
            session, user_id=user, customer_ids=[])
        session.commit()
    finally:
        session.close()
    with pytest.raises(Exception) as exc:
        from app.modules.tools.authorization import require_actor_scope
        require_actor_scope(user)
    assert exc.value.status_code == 403


# ---------------------------------------------------------------- 跨进程（阶段门禁 1）


def test_worker_process_stale_cache_not_reused_after_scope_change(user):
    """两个真实 OS 进程：Worker 预热旧缓存 → API 进程改权 → Worker 复查。

    Worker 进程的订单白名单缓存与 API 进程完全隔离；改权提交后 Worker
    重新解析必须立刻只见新客户订单（旧客户订单立即不可见）。
    """
    workdir = pathlib.Path(tempfile.mkdtemp(prefix="p21f1-"))
    ready, go = workdir / "ready", workdir / "go"
    helper = pathlib.Path(__file__).parent / "authz_worker_proc.py"
    env = dict(os.environ)
    backend = str(pathlib.Path(__file__).resolve().parents[2])
    env["PYTHONPATH"] = backend + (os.pathsep + env["PYTHONPATH"]
                                   if env.get("PYTHONPATH") else "")
    child = subprocess.Popen(
        [sys.executable, str(helper), user, str(ready), str(go)],
        cwd=backend, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True)
    try:
        for _ in range(300):  # 最多等 30s 预热
            if ready.exists():
                break
            assert child.poll() is None, child.stderr.read()
            import time
            time.sleep(0.1)

        # API 进程改权（与线上同一代码路径），并提交
        session = get_session_factory()()
        identity_service.replace_customer_scope(
            session, user_id=user, customer_ids=[CUSTOMER_B])
        session.commit()
        session.close()
        go.write_text("go", encoding="utf-8")

        out, err = child.communicate(timeout=60)
        assert child.returncode == 0, err
        result = json.loads(out.strip().splitlines()[-1])
        assert result["before"] == [44, 71]      # 预热时只见客户 A 订单
        assert result["after"] == [36, 63, 81]   # 改权后立刻只见客户 B 订单
        assert 44 not in result["after"]
    finally:
        if child.poll() is None:
            child.kill()
