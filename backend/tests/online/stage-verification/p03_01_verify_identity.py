"""P03-01 在线验收：身份数据迁移与默认管理员初始化。

前置：`alembic upgrade head`（脚本自核 alembic_version）。
覆盖：
  1) users / user_customer_scopes / auth_sessions 迁移结构（列、唯一键、外键）；
  2) 迁移可逆：downgrade -1 只删身份三表、不动既有运行表，upgrade head 恢复；
  3) bootstrap 命令实测（子进程，真实 CLI）：未配置口令 → 生成一次性口令仅打印
     一次并标记必须首登重置；重复执行幂等跳过、不重置口令；
     BOOTSTRAP_ADMIN_PASSWORD 显式设置 → 不生成、不强制重置；
  4) 数据库中只有哈希，无明文口令列/值；
  5) 无公开注册面：OpenAPI 路径不含 register/signup，POST 用户端点（P03-04 起
     /api/admin/users）均须凭管理台会话、匿名访问 401/403；
  6) auth_sessions 约束：token_hash 唯一、user_id 外键强制。

运行：backend 下 `.venv\\Scripts\\python.exe tests\\p03_01_verify_identity.py`
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import uuid
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND))

from sqlalchemy import delete, insert, select, text  # noqa: E402

from app.infrastructure.db import get_session_factory  # noqa: E402
from app.modules.identity import models, service  # noqa: E402
from app.modules.identity.passwords import verify_password  # noqa: E402

PY = sys.executable
PREFIX = f"p301-vfy-{uuid.uuid4().hex[:8]}"
HEAD_REV = "5f7632725ca7"
RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, note: str = "") -> None:
    RESULTS.append((name, bool(ok), note))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" —— {note}" if note else ""))


def run_cli(env_extra: dict[str, str]) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("BOOTSTRAP_ADMIN")}
    env["PYTHONIOENCODING"] = "utf-8"
    env["BOOTSTRAP_ADMIN_PASSWORD"] = ""  # 显式清空，防止外部环境带入
    env.update(env_extra)
    proc = subprocess.run(
        [PY, "-m", "app.modules.identity.bootstrap"],
        cwd=str(BACKEND), env=env, capture_output=True, text=True, encoding="utf-8",
    )
    if proc.returncode != 0:
        raise RuntimeError(f"bootstrap CLI 失败: {proc.stderr[-500:]}")
    return proc.stdout


def cleanup(session) -> None:
    ids = list(
        session.execute(select(models.User.id).where(models.User.username.like(f"{PREFIX}%"))).scalars()
    )
    if ids:
        session.execute(delete(models.AuthSession).where(models.AuthSession.user_id.in_(ids)))
        session.execute(delete(models.UserCustomerScope).where(models.UserCustomerScope.user_id.in_(ids)))
        session.execute(delete(models.User).where(models.User.id.in_(ids)))
    session.commit()


def main() -> int:
    factory = get_session_factory()
    session = factory()
    try:
        print("== 1) 迁移结构 ==")
        version = session.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        check("alembic_version 指向 P03 迁移头", version == HEAD_REV, f"version={version}")

        def columns(table: str) -> set[str]:
            rows = session.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema = DATABASE() AND table_name = :t"
                ),
                {"t": table},
            ).scalars().all()
            return set(rows)

        users_cols = columns("users")
        expect_users = {
            "id", "username", "display_name", "role", "status", "password_hash",
            "password_updated_at", "must_reset_password", "last_login_at",
            "created_at", "updated_at",
        }
        check("users 列齐备", expect_users <= users_cols, f"missing={sorted(expect_users - users_cols)}")
        check(
            "users 无明文口令列",
            not any("plain" in c or c.endswith("_clear") for c in users_cols),
            sorted(users_cols),
        )

        def index_names(table: str) -> set[str]:
            return set(
                session.execute(
                    text(
                        "SELECT index_name FROM information_schema.statistics "
                        "WHERE table_schema = DATABASE() AND table_name = :t"
                    ),
                    {"t": table},
                ).scalars().all()
            )

        check("users.username 唯一键", "uq_users_username" in index_names("users"))
        check(
            "auth_sessions 列齐备（token_hash/purpose/expires_at/revoked_*）",
            {"token_hash", "purpose", "expires_at", "revoked_at", "revoked_reason", "last_seen_at"}
            <= columns("auth_sessions"),
        )
        check("auth_sessions.token_hash 唯一键", "uq_auth_sessions_token" in index_names("auth_sessions"))
        check(
            "user_customer_scopes 唯一键 (user_id, customer_id)",
            "uq_user_customer_scope" in index_names("user_customer_scopes"),
        )

        def fks(table: str) -> set[tuple[str, str, str]]:
            rows = session.execute(
                text(
                    "SELECT column_name, referenced_table_name, referenced_column_name "
                    "FROM information_schema.key_column_usage "
                    "WHERE table_schema = DATABASE() AND table_name = :t "
                    "AND referenced_table_name IS NOT NULL"
                ),
                {"t": table},
            ).all()
            return {(r[0], r[1], r[2]) for r in rows}

        check(
            "外键：auth_sessions.user_id / user_customer_scopes.user_id → users.id",
            ("user_id", "users", "id") in fks("auth_sessions")
            and ("user_id", "users", "id") in fks("user_customer_scopes"),
        )

        print("== 2) 迁移可逆（downgrade -1 → upgrade head）==")
        session.commit()  # 结束快照：DDL 子进程与父会话快照不能并存（MySQL 1412）
        sub_env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        down = subprocess.run(
            [PY, "-m", "alembic", "downgrade", "-1"], cwd=str(BACKEND),
            capture_output=True, text=True, encoding="utf-8", env=sub_env,
        )
        session.commit()  # 重新开始新快照后才能读到 DDL 后的表结构
        check("alembic downgrade -1 成功", down.returncode == 0, down.stderr[-200:] if down.returncode else "")
        gone = columns("users") == set() and columns("auth_sessions") == set() and columns("user_customer_scopes") == set()
        check("身份三表已删除", gone)
        still = columns("runs") != set() and columns("jobs") != set()
        check("既有运行表未受影响", still)
        session.commit()
        up = subprocess.run(
            [PY, "-m", "alembic", "upgrade", "head"], cwd=str(BACKEND),
            capture_output=True, text=True, encoding="utf-8", env=sub_env,
        )
        session.commit()
        check("alembic upgrade head 恢复", up.returncode == 0 and columns("users") >= expect_users)
        session.commit()

        print("== 3) bootstrap 命令实测 ==")
        admin_name = f"{PREFIX}-admin"
        out1 = run_cli({"BOOTSTRAP_ADMIN_USERNAME": admin_name})
        session.commit()  # 子进程已写入，读回前结束本会话旧快照
        gen_pw = None
        for line in out1.splitlines():
            if line.strip().startswith("[bootstrap]   "):
                gen_pw = line.strip()[len("[bootstrap]   "):].strip()
        check("未配置口令 → 生成一次性口令且只打印一次", bool(gen_pw) and len(gen_pw) >= 20, f"len={len(gen_pw or '')}")
        check("生成的口令不是常见默认值", gen_pw not in {"admin", "admin123", "password", "123456", admin_name})
        row = session.execute(
            select(models.User.password_hash, models.User.must_reset_password, models.User.role)
            .where(models.User.username == admin_name)
        ).one()
        session.commit()
        check("库中哈希可验证该口令（argon2id）", row.password_hash.startswith("$argon2id$") and verify_password(row.password_hash, gen_pw))
        check("生成路径标记必须首登重置", row.must_reset_password is True)
        check("默认角色 admin", row.role == models.ROLE_ADMIN)

        out2 = run_cli({"BOOTSTRAP_ADMIN_USERNAME": admin_name})
        session.commit()
        row2 = session.execute(
            select(models.User.password_hash, models.User.must_reset_password)
            .where(models.User.username == admin_name)
        ).one()
        session.commit()
        check("重复执行跳过且不重置口令", "跳过" in out2 and row2.password_hash == row.password_hash, out2.strip()[:80])

        admin2 = f"{PREFIX}-admin2"
        out3 = run_cli({
            "BOOTSTRAP_ADMIN_USERNAME": admin2,
            "BOOTSTRAP_ADMIN_PASSWORD": "explicit-op-pw-654321",
        })
        session.commit()
        row3 = session.execute(
            select(models.User.password_hash, models.User.must_reset_password)
            .where(models.User.username == admin2)
        ).one()
        session.commit()
        check(
            "显式 BOOTSTRAP_ADMIN_PASSWORD → 用其创建且不强制重置",
            verify_password(row3.password_hash, "explicit-op-pw-654321") and row3.must_reset_password is False,
            out3.strip()[:80],
        )

        print("== 4) 用户创建语义（管理侧唯一入口）==")
        user, user_gen = service.create_user(
            session, actor_role=models.ROLE_ADMIN, username=f"{PREFIX}-user",
            password=None, display_name="验收用户", customer_ids=[27, 1],
        )
        check("管理员代设生成口令 + 必须首登重置", bool(user_gen) and user.must_reset_password is True)
        check("普通用户角色/状态", user.role == models.ROLE_USER and user.status == models.STATUS_ACTIVE)
        check("客户范围落表（去重排序）", service.get_customer_scope(session, user.id) == [1, 27])

        from app.infrastructure.errors import PermissionDeniedError
        rejected = False
        try:
            service.create_user(session, actor_role=models.ROLE_USER, username=f"{PREFIX}-x", password=None)
        except PermissionDeniedError:
            rejected = True
            session.rollback()
        check("非管理员 actor 创建用户被服务层拒绝", rejected)

        print("== 5) 无公开注册面 ==")
        from app.main import create_app
        app = create_app(process="api")
        openapi = app.openapi()
        paths = list(openapi["paths"])
        public_registration = [p for p in paths if any(k in p.lower() for k in ("register", "signup", "sign-up"))]
        user_post_paths = [
            p for p in paths
            if p.rstrip("/").endswith("/users") and "post" in openapi["paths"][p]
        ]
        check("OpenAPI 无 register/signup 路径", not public_registration, str(public_registration))
        # P03-04 起 /api/admin/users 存在，但必须凭管理台会话：匿名 POST 必须 401
        from fastapi.testclient import TestClient
        anon_accessible = []
        with TestClient(app) as client:
            for p in user_post_paths:
                if client.post(p, json={}).status_code not in (401, 403):
                    anon_accessible.append(p)
        check(
            "POST 用户端点均拒绝匿名访问",
            not anon_accessible,
            f"paths={user_post_paths} 匿名可访问={anon_accessible}",
        )

        print("== 6) auth_sessions 约束 ==")
        tomorrow = session.execute(text("SELECT NOW() + INTERVAL 1 DAY")).scalar_one()
        raw = uuid.uuid4().hex + uuid.uuid4().hex
        token_hash = hashlib.sha256(raw.encode()).hexdigest()
        session.add(models.AuthSession(
            id=uuid.uuid4().hex, token_hash=token_hash, user_id=user.id,
            purpose=models.SESSION_PURPOSE_USER, expires_at=tomorrow,
        ))
        session.commit()
        dup_rejected = False
        try:
            session.add(models.AuthSession(
                id=uuid.uuid4().hex, token_hash=token_hash, user_id=user.id,
                purpose=models.SESSION_PURPOSE_ADMIN, expires_at=tomorrow,
            ))
            session.commit()
        except Exception:
            dup_rejected = True
            session.rollback()
        check("token_hash 唯一（重复插入被拒）", dup_rejected)
        fk_rejected = False
        try:
            session.execute(insert(models.AuthSession).values(
                id=uuid.uuid4().hex, token_hash=hashlib.sha256(b"fk-test").hexdigest(),
                user_id="no-such-user-0000", purpose=models.SESSION_PURPOSE_USER,
                expires_at=session.execute(text("SELECT NOW()")).scalar_one(),
            ))
            session.commit()
        except Exception:
            fk_rejected = True
            session.rollback()
        check("user_id 外键强制（伪造用户被拒）", fk_rejected)
    finally:
        cleanup(session)
        session.close()

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"\nRESULT: {'PASS' if passed == len(RESULTS) else 'FAIL'} ({passed}/{len(RESULTS)})")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
