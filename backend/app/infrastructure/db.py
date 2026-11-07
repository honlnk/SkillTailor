"""应用数据库会话与模型基类。

业务数据经 DB2Rest 只读访问，不在此建立第二连接。
"""

from __future__ import annotations

import os
from collections.abc import Generator
from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.infrastructure.config import get_settings


class Base(DeclarativeBase):
    """所有应用表的声明基类。"""


_engine = None
_session_factory: sessionmaker[Session] | None = None


def get_engine():
    global _engine
    if _engine is None:
        if os.getenv("SKILLTAILOR_TEST_MODE") == "1":
            from sqlalchemy.engine import URL
            from app.infrastructure.testing import require_test_database

            require_test_database()
            _engine = create_engine(URL.create(
                "mysql+pymysql", username=os.environ["TEST_MYSQL_USER"],
                password=os.environ["TEST_MYSQL_PASSWORD"],
                host=os.getenv("TEST_MYSQL_HOST", "127.0.0.1"),
                port=int(os.getenv("TEST_MYSQL_PORT", "3306")),
                database=os.environ["TEST_MYSQL_DATABASE"], query={"charset": "utf8mb4"},
            ), pool_pre_ping=True, future=True)
            return _engine
        settings = get_settings()
        _engine = create_engine(
            settings.sqlalchemy_url,
            pool_pre_ping=True,
            pool_recycle=1800,
            pool_size=10,
            max_overflow=10,
            future=True,
        )
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False, future=True)
    return _session_factory


@contextmanager
def session_scope() -> Generator[Session, None, None]:
    """事务作用域：with 块正常退出提交、异常回滚。"""
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
