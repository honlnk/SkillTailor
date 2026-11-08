"""R3.4 离线回归：测试库创建脚本的账号主机通配符转义与凭据参数化。

脚本本体在仓库 scripts/ 下，需要真实 MySQL 管理员连接才能执行；这里按
pymysql 的格式化语义离线锁定 SQL 构造：带参数执行的语句必须经得起
pymysql 的 % 插值（主机通配符 %%），口令一律走参数不进 SQL 模板，
脚本只认 TEST_DB_ADMIN_* 环境变量不读项目 .env。
真实建库执行依赖管理员凭据与独立 MySQL 实例，归 R4.6。
"""

from __future__ import annotations

import importlib.util
import pathlib
import sys

import pytest

_SCRIPT = pathlib.Path(__file__).resolve().parents[3] / "scripts" / "create_test_database.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("create_test_database", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _pymysql_interpolate(sql: str, args: tuple | None) -> str:
    """按 pymysql Cursor.execute 的语义插值（args 为真值才格式化）。"""
    if not args:
        return sql
    return sql % tuple(f"'{a}'" for a in args)  # 最小转义替身：只为验证 % 语法可活


def test_create_user_statement_survives_pymysql_interpolation():
    """CREATE USER 带参数执行：主机通配符必须转义为 %%，服务器端收到 '%'。"""
    script = _load_script()
    statements = script.build_statements(test_password="s3cret-口令")
    create_user = next(
        (sql, args) for sql, args in statements if "CREATE USER" in sql and args)
    final_sql = _pymysql_interpolate(create_user[0], create_user[1])
    assert "'%' IDENTIFIED BY" in final_sql  # 服务器端仍用主机通配符
    assert "%%" not in final_sql  # 转义只到驱动层，不落服务器
    assert create_user[1] == ("s3cret-口令",)  # 口令走参数


def test_password_never_inlined_into_sql_template():
    script = _load_script()
    statements = script.build_statements(test_password="p%ss'w\"d\\")
    for sql, args in statements:
        assert "p%ss" not in sql  # 口令不进模板（含 % 也不破坏占位符结构）
        if args:
            assert args == ("p%ss'w\"d\\",)


def test_argless_statements_keep_raw_host_wildcard():
    """无参数执行的语句不做 % 插值：主机通配符保持原样 '%'。"""
    script = _load_script()
    statements = script.build_statements(test_password="x")
    for sql, args in statements:
        if "CREATE USER" in sql and "%s" in sql:
            continue
        assert args in (None, ()), f"带字面量 % 的语句不得带参数执行：{sql}"
        if "@'%'" in sql:
            assert "'%'" in sql


def test_recreate_flag_only_touches_test_database():
    script = _load_script()
    plain = script.build_statements(test_password="x")
    again = script.build_statements(test_password="x", recreate=True)
    assert not any("DROP DATABASE" in sql for sql, _ in plain)
    dropped = [sql for sql, _ in again if "DROP DATABASE" in sql]
    assert dropped == [f"DROP DATABASE IF EXISTS `{script.TEST_DATABASE}`"]


def test_main_rejects_missing_credentials(monkeypatch, capsys):
    script = _load_script()
    monkeypatch.setattr(sys, "argv", ["create_test_database.py"])
    for name in ("TEST_DB_ADMIN_USER", "TEST_DB_ADMIN_PASSWORD", "TEST_DB_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    assert script.main() == 2
    assert "TEST_DB_ADMIN_USER" in capsys.readouterr().err


class _FakeCursor:
    def __init__(self, captured: dict):
        self._captured = captured

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, args=None):
        self._captured.setdefault("statements", []).append((sql, args))


class _FakeConnection:
    def __init__(self, captured: dict, **kw):
        self._captured = captured
        captured["connect_kw"] = kw

    def cursor(self):
        return _FakeCursor(self._captured)

    def close(self):
        self._captured["closed"] = True


def test_main_runs_all_statements_without_dotenv(monkeypatch):
    """脚本只认 TEST_DB_ADMIN_* 环境变量；注入假 pymysql 验证全程可执行。"""
    script = _load_script()
    monkeypatch.setattr(sys, "argv", ["create_test_database.py"])
    captured: dict = {}
    monkeypatch.setenv("TEST_DB_ADMIN_HOST", "127.0.0.1")
    monkeypatch.setenv("TEST_DB_ADMIN_PORT", "3306")
    monkeypatch.setenv("TEST_DB_ADMIN_USER", "admin")
    monkeypatch.setenv("TEST_DB_ADMIN_PASSWORD", "admin-pass")
    monkeypatch.setenv("TEST_DB_PASSWORD", "test-pass")

    fake_pymysql = type(sys)("pymysql")
    fake_pymysql.connect = lambda **kw: _FakeConnection(captured, **kw)
    # 脚本模块在加载时已绑定真实 pymysql：直接替换模块属性
    monkeypatch.setattr(script, "pymysql", fake_pymysql)

    assert script.main() == 0
    assert captured["connect_kw"]["user"] == "admin"
    assert captured["closed"] is True
    executed = [sql for sql, _ in captured["statements"]]
    assert any("CREATE USER" in sql for sql in executed)
    assert captured["statements"][-1] == ("FLUSH PRIVILEGES", None)
