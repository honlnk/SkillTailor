"""MySQL checkpoint 适配层。

langgraph-checkpoint-mysql 3.0.0 的 SELECT 在 MySQL 8.4 上存在 collation 冲突：
json_table 生成的 channel 列默认使用服务器默认 collation（utf8mb4_0900_ai_ci），
而适配器建表继承数据库默认 collation（utf8mb4_unicode_ci），两者 join 时报
`Illegal mix of collations (1267)`。

本模块通过子类覆写 `_select_sql`，在 CTE 输出前将 channel 显式转换为
utf8mb4_unicode_ci，消除混合比较。该修复已在 P00 使用真实 MySQL 验证
（见 docs/technical-validation.md）。P02 将在此适配器上完成中断恢复验证。
"""

from __future__ import annotations

import os
from typing import Any

import langgraph.checkpoint.mysql.base as _mysql_base
from langgraph.checkpoint.mysql.pymysql import PyMySQLSaver


class FixedCollationPyMySQLSaver(PyMySQLSaver):
    """修复 json_table channel 列 collation 冲突的同步 saver。"""

    @staticmethod
    def _select_sql(where: str) -> str:
        original = _mysql_base.SELECT_SQL.replace("{WHERE}", where)
        return original.replace(
            "select thread_id, checkpoint_ns_hash, checkpoint_id, channel, json_unquote(",
            "select thread_id, checkpoint_ns_hash, checkpoint_id, "
            "convert(channel using utf8mb4) collate utf8mb4_unicode_ci as channel, json_unquote(",
            1,
        )


def build_checkpointer_from_settings() -> FixedCollationPyMySQLSaver:
    """按应用配置构建 checkpoint saver；连接 collation 与库默认保持一致。"""
    from app.infrastructure.config import get_settings

    import pymysql

    if os.getenv("SKILLTAILOR_TEST_MODE") == "1":
        from app.infrastructure.testing import require_test_database

        test_settings = require_test_database()
        conn = pymysql.connect(
            host=os.getenv("TEST_MYSQL_HOST", "127.0.0.1"),
            port=int(os.getenv("TEST_MYSQL_PORT", "3306")),
            user=os.environ["TEST_MYSQL_USER"],
            password=os.environ["TEST_MYSQL_PASSWORD"],
            database=test_settings.checkpoint_database,
            charset="utf8mb4",
            collation="utf8mb4_unicode_ci",
            autocommit=True,
        )
        saver = FixedCollationPyMySQLSaver(conn)
        saver.setup()
        return saver

    settings = get_settings()
    conn = pymysql.connect(
        host=settings.mysql_host,
        port=settings.mysql_port,
        user=settings.mysql_user,
        password=settings.mysql_password,
        database=settings.mysql_database,
        charset="utf8mb4",
        collation="utf8mb4_unicode_ci",
        autocommit=True,
    )
    saver = FixedCollationPyMySQLSaver(conn)
    saver.setup()
    return saver


def checkpointer_ready(saver: Any) -> bool:
    """saver.setup() 完成即视为就绪；供健康检查使用。"""
    return hasattr(saver, "get_tuple")
