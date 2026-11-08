"""F0 回归：显式测试库、门禁结构化汇总与快速模式外部访问保护。"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from app.infrastructure.testing import TestDatabaseRequired, require_test_database

TestDatabaseRequired.__test__ = False
ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(autouse=True)
def clear_test_database(monkeypatch):
    for key in list(os.environ):
        if key.startswith(("TEST_MYSQL", "TEST_CHECKPOINT")):
            monkeypatch.delenv(key, raising=False)
    monkeypatch.delenv("SKILLTAILOR_TEST_DATABASE_ACK", raising=False)
    monkeypatch.delenv("SKILLTAILOR_TEST_MODE", raising=False)


@pytest.fixture()
def fresh_db():
    from app.infrastructure import db

    db._engine = None
    db._session_factory = None
    yield db
    db._engine = None
    db._session_factory = None


def test_project_identity_defaults(monkeypatch):
    from app.infrastructure.config import Settings

    monkeypatch.setenv("SKILLTAILOR_TEST_MODE", "1")
    for key in ("MYSQL_DATABASE", "MYSQL_USER", "USER_COOKIE_NAME", "ADMIN_COOKIE_NAME"):
        monkeypatch.delenv(key, raising=False)
    settings = Settings()
    assert (settings.mysql_database, settings.mysql_user) == ("skilltailor", "skilltailor_app")
    assert settings.user_cookie_name == "skilltailor_user_session"
    assert settings.admin_cookie_name == "skilltailor_admin_session"


def test_missing_test_database_fails_before_connect(monkeypatch, fresh_db):
    monkeypatch.setenv("SKILLTAILOR_TEST_MODE", "1")
    with patch("app.infrastructure.db.create_engine") as engine:
        with pytest.raises(TestDatabaseRequired):
            fresh_db.get_engine()
    engine.assert_not_called()


def test_application_database_and_shared_checkpoint_rejected(monkeypatch):
    values = {
        "TEST_MYSQL_DATABASE": "skilltailor", "SKILLTAILOR_TEST_DATABASE_ACK": "skilltailor",
        "TEST_CHECKPOINT_MYSQL_DATABASE": "skilltailor", "TEST_MYSQL_USER": "test_user",
        "TEST_MYSQL_PASSWORD": "synthetic-only",
    }
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    with pytest.raises(TestDatabaseRequired, match="独立测试库"):
        require_test_database()
    monkeypatch.setenv("TEST_MYSQL_DATABASE", "skilltailor_f0_test")
    monkeypatch.setenv("SKILLTAILOR_TEST_DATABASE_ACK", "skilltailor_f0_test")
    with pytest.raises(TestDatabaseRequired, match="一致"):
        require_test_database()


def test_valid_test_database_is_explicit(monkeypatch):
    values = {
        "TEST_MYSQL_DATABASE": "skilltailor_f0_test",
        "SKILLTAILOR_TEST_DATABASE_ACK": "skilltailor_f0_test",
        "TEST_CHECKPOINT_MYSQL_DATABASE": "skilltailor_f0_test",
        "TEST_MYSQL_USER": "test_user", "TEST_MYSQL_PASSWORD": "synthetic-only",
    }
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    assert require_test_database().database == "skilltailor_f0_test"


def test_test_mode_does_not_load_application_settings(monkeypatch, fresh_db):
    values = {
        "TEST_MYSQL_DATABASE": "skilltailor_f0_test",
        "SKILLTAILOR_TEST_DATABASE_ACK": "skilltailor_f0_test",
        "TEST_CHECKPOINT_MYSQL_DATABASE": "skilltailor_f0_test",
        "TEST_MYSQL_USER": "test_user", "TEST_MYSQL_PASSWORD": "synthetic-only",
    }
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("SKILLTAILOR_TEST_MODE", "1")
    with patch("app.infrastructure.db.get_settings", side_effect=AssertionError("读取了应用配置")):
        with patch("app.infrastructure.db.create_engine") as engine:
            fresh_db.get_engine()
    assert engine.call_args.args[0].database == "skilltailor_f0_test"


def test_ci_summary_distinguishes_pass_skip_and_failure(tmp_path):
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from scripts.ci import _pytest

    case = ROOT / "backend" / "tests" / "unit" / "test_ci_temp_case.py"
    case.write_text(
        "import pytest\n"
        "def test_ok(): assert True\n"
        "def test_skipped(): pytest.skip('环境缺失样例')\n",
        encoding="utf-8",
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join([str(ROOT / "backend"), str(ROOT), str(ROOT / "backend" / "tests")])
    env["SKILLTAILOR_CI_RESULTS"] = str(tmp_path / "results.json")
    env["PYTEST_PLUGINS"] = "scripts.pytest_result_plugin"
    env.pop("SKILLTAILOR_QUICK", None)
    try:
        result = _pytest(["-q", "tests/unit/test_ci_temp_case.py"], env,
                         tmp_path / "results.json", "临时用例")
        assert result.status == "incomplete" and "跳过=1" in result.detail
        case.write_text("def test_ok(): assert True\n", encoding="utf-8")
        result = _pytest(["-q", "tests/unit/test_ci_temp_case.py"], env,
                         tmp_path / "results.json", "临时用例")
        assert result.status == "passed"
        case.write_text("def test_bad(): raise AssertionError('样例失败')\n", encoding="utf-8")
        result = _pytest(["-q", "tests/unit/test_ci_temp_case.py"], env,
                         tmp_path / "results.json", "临时用例")
        assert result.status == "failed"
    finally:
        case.unlink(missing_ok=True)


def test_online_http_server_error_fails_but_unreachable_skips():
    from tests.online.test_online_http_smoke import _require
    import httpx

    with patch("tests.online.test_online_http_smoke.httpx.get", return_value=httpx.Response(500)):
        with pytest.raises(pytest.fail.Exception):
            _require("http://synthetic.invalid", "合成服务")
    with patch("tests.online.test_online_http_smoke.httpx.get",
               side_effect=httpx.ConnectError("环境未启动")):
        with pytest.raises(pytest.skip.Exception):
            _require("http://synthetic.invalid", "合成服务")


def test_guard_rejects_project_env_read():
    code = (f"from tests.quick_guard import install; install(); "
            f"from pathlib import Path; Path({str(ROOT / '.env')!r}).read_text()")
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "backend")
    result = subprocess.run([sys.executable, "-c", code], cwd=ROOT,
                            capture_output=True, text=True, env=env)
    assert result.returncode != 0
    assert "凭据" in result.stderr
