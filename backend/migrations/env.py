"""Alembic 环境：迁移只作用于应用库 skilltailor，不触碰 Northwind。"""

from __future__ import annotations

import os
import sys
from logging.config import fileConfig
from pathlib import Path

# 让 env.py 能导入 backend/app
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import URL

from app.infrastructure.config import get_settings
from app.infrastructure.db import Base

# 导入所有模型以便 autogenerate 可以发现表
from app.modules import identity  # noqa: F401
from app.modules.audit import models as audit_models  # noqa: F401
from app.modules import jobs_models  # noqa: F401
from app.modules import runtime_models  # noqa: F401
from app.modules.conversations import models as conversations_models  # noqa: F401
from app.modules.models import provider_models  # noqa: F401
from app.modules.skills import models as skills_models  # noqa: F401

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

# LangGraph checkpointer 自建自管的表（P02 由 saver.setup() 创建），不参与迁移
EXCLUDED_TABLES = {
    "checkpoints",
    "checkpoint_blobs",
    "checkpoint_writes",
    "checkpoint_migrations",
}

if os.getenv("SKILLTAILOR_TEST_MODE") == "1":
    from app.infrastructure.testing import require_test_database

    test_settings = require_test_database()
    sqlalchemy_url = URL.create(
        "mysql+pymysql", username=os.environ["TEST_MYSQL_USER"],
        password=os.environ["TEST_MYSQL_PASSWORD"],
        host=os.getenv("TEST_MYSQL_HOST", "127.0.0.1"),
        port=int(os.getenv("TEST_MYSQL_PORT", "3306")), database=test_settings.database,
        query={"charset": "utf8mb4"},
    )
else:
    settings = get_settings()
    sqlalchemy_url = settings.sqlalchemy_url
if isinstance(sqlalchemy_url, URL):
    sqlalchemy_url = sqlalchemy_url.render_as_string(hide_password=False)
config.set_main_option("sqlalchemy.url", sqlalchemy_url)


def run_migrations_offline() -> None:
    context.configure(
        url=sqlalchemy_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "format"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def include_object(object_, name, type_, reflected, compare_to):
    """LangGraph checkpointer 自管建表（saver.setup()），迁移不得触碰。"""
    if type_ == "table" and name in EXCLUDED_TABLES:
        return False
    return True


def run_migrations_online() -> None:
    from sqlalchemy import create_engine

    connectable = create_engine(
        sqlalchemy_url,
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            include_object=include_object,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
