"""应用配置加载。

配置优先级：环境变量 > .env 文件 > 默认值。敏感值不写入日志。
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv


def _env_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


class Settings:
    """进程配置。API 与 Worker 共用同一应用数据库；DB2Rest 仅由 API/Worker 内部访问。"""

    def __init__(self) -> None:
        if os.getenv("SKILLTAILOR_TEST_MODE") == "1":
            # 测试进程只认显式 TEST_* / 环境变量，绝不加载项目凭据文件。
            pass
        else:
            # 优先加载项目根目录 .env（backend/app/infrastructure/config.py -> 根目录为 parents[3]）
            root = Path(__file__).resolve().parents[3]
            load_dotenv(root / ".env")
            load_dotenv(root / ".env.local", override=True)

        self.env: str = os.getenv("APP_ENV", "development")

        # 应用数据库（skilltailor）
        self.mysql_host: str = os.getenv("APP_MYSQL_HOST", "127.0.0.1")
        self.mysql_port: int = int(os.getenv("MYSQL_PORT", "3306"))
        self.mysql_database: str = os.getenv("MYSQL_DATABASE", "skilltailor")
        self.mysql_user: str = os.getenv("MYSQL_USER", "skilltailor_app")
        self.mysql_password: str = os.getenv("MYSQL_PASSWORD", "")

        # API
        self.api_host: str = os.getenv("API_HOST", "127.0.0.1")
        self.api_port: int = int(os.getenv("API_PORT", "8000"))

        # 会话与加密
        self.session_secret: str = os.getenv("SESSION_SECRET", "")
        self.master_key: str = os.getenv("MASTER_KEY", "")
        self.session_ttl_hours: int = int(os.getenv("SESSION_TTL_HOURS", "24"))

        # 会话 Cookie（P03-03）：用户端与管理台各自名称，正式环境各自主机限定
        self.user_cookie_name: str = os.getenv("USER_COOKIE_NAME", "skilltailor_user_session")
        self.admin_cookie_name: str = os.getenv("ADMIN_COOKIE_NAME", "skilltailor_admin_session")
        # 空 = 不设 Domain（仅当前主机，最严格）；生产填各自主机域
        self.user_cookie_domain: str = os.getenv("USER_COOKIE_DOMAIN", "")
        self.admin_cookie_domain: str = os.getenv("ADMIN_COOKIE_DOMAIN", "")
        self.cookie_secure: bool = _env_bool(os.getenv("COOKIE_SECURE"), False)
        # 变更操作的来源校验白名单（scheme://host[:port] 精确匹配）
        self.allowed_origins: set[str] = {
            o.strip()
            for o in os.getenv(
                "ALLOWED_ORIGINS",
                "http://localhost:5173,http://localhost:5174,"
                "http://127.0.0.1:5173,http://127.0.0.1:5174,"
                "http://localhost:8000,http://127.0.0.1:8000",
            ).split(",")
            if o.strip()
        }

        # DB2Rest（内部服务）
        self.db2rest_url: str = os.getenv("DB2REST_URL", "http://127.0.0.1:8080")
        self.db2rest_datasource: str = os.getenv("DB2REST_DATASOURCE", "demo-business")
        # 与 compose 侧 .env 的 DB2REST_API_KEY 同名；DB2REST_TOKEN 为旧名兼容
        self.db2rest_api_key: str = os.getenv("DB2REST_API_KEY", "") or os.getenv("DB2REST_TOKEN", "")
        # P10-08：查询上限与超时改由 infrastructure/limits 读同名环境变量并实际执行
        # （此前这两项定义了却无人读取）。这里保留给既有读取方，新代码用
        # limits.load_limits()。
        self.query_timeout_seconds: float = float(os.getenv("QUERY_TIMEOUT_SECONDS", "10"))
        self.query_max_limit: int = int(os.getenv("QUERY_MAX_LIMIT", "200"))

        # Worker
        self.worker_poll_interval: float = float(os.getenv("WORKER_POLL_INTERVAL", "1.0"))
        self.worker_lease_seconds: int = int(os.getenv("WORKER_LEASE_SECONDS", "60"))
        self.worker_concurrency: int = int(os.getenv("WORKER_CONCURRENCY", "2"))

        # 默认管理员初始化（P03 落地；仅初始化命令读取）
        self.bootstrap_admin_username: str = os.getenv("BOOTSTRAP_ADMIN_USERNAME", "admin")
        self.bootstrap_admin_password: str = os.getenv("BOOTSTRAP_ADMIN_PASSWORD", "")

    @property
    def sqlalchemy_url(self) -> str:
        return (
            f"mysql+pymysql://{self.mysql_user}:{self.mysql_password}"
            f"@{self.mysql_host}:{self.mysql_port}/{self.mysql_database}?charset=utf8mb4"
        )

    def validate_runtime(self, *, require_secrets: bool = True) -> None:
        """启动前检查必需配置；缺失时给出可行动的错误而不是运行时崩溃。"""
        problems: list[str] = []
        if not self.mysql_password:
            problems.append("MYSQL_PASSWORD 未设置（检查根目录 .env）")
        if require_secrets:
            if not self.session_secret:
                problems.append("SESSION_SECRET 未设置")
            if not self.master_key:
                problems.append("MASTER_KEY 未设置")
        if problems:
            raise RuntimeError("配置缺失: " + "; ".join(problems))


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
