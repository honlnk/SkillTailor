"""测试数据库隔离。业务启动不读取此模块；测试与迁移共用同一校验。"""

from __future__ import annotations

import os
from dataclasses import dataclass


class TestDatabaseRequired(RuntimeError):
    """测试缺少独立连接，或连接不符合隔离要求。"""


@dataclass(frozen=True)
class TestDatabase:
    database: str
    checkpoint_database: str


def require_test_database() -> TestDatabase:
    """每次测试连接建立前调用，绝不回退到应用库配置。"""
    database = os.getenv("TEST_MYSQL_DATABASE", "").strip()
    checkpoint_database = os.getenv("TEST_CHECKPOINT_MYSQL_DATABASE", "").strip()
    if os.getenv("SKILLTAILOR_TEST_DATABASE_ACK") != database or not database:
        raise TestDatabaseRequired(
            "必须显式设置 TEST_MYSQL_DATABASE，并将 SKILLTAILOR_TEST_DATABASE_ACK "
            "设为同一独立测试库名；不得使用应用库。"
        )
    if database == "skilltailor" or not database.endswith("_test"):
        raise TestDatabaseRequired("TEST_MYSQL_DATABASE 必须是名称以 _test 结尾的独立测试库。")
    if checkpoint_database != database:
        raise TestDatabaseRequired("TEST_CHECKPOINT_MYSQL_DATABASE 必须与独立测试库一致。")
    if os.getenv("TEST_MYSQL_USER", "").strip() in ("", "skilltailor_app", "root"):
        raise TestDatabaseRequired("TEST_MYSQL_USER 必须是仅可访问测试库的专用账号。")
    if not os.getenv("TEST_MYSQL_PASSWORD"):
        raise TestDatabaseRequired("TEST_MYSQL_PASSWORD 必须由环境显式提供。")
    return TestDatabase(database=database, checkpoint_database=checkpoint_database)
