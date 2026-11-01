"""结构化日志与敏感字段脱敏。"""

from __future__ import annotations

import logging
import re
from typing import Any

import structlog

# 需要脱敏的键名（大小写不敏感，子串匹配）。
SENSITIVE_KEYS = re.compile(
    r"(password|passwd|secret|token|api_key|apikey|authorization|cookie|session_id)",
    re.IGNORECASE,
)


def mask_value(value: Any) -> str:
    text = str(value)
    if len(text) <= 4:
        return "***"
    return text[:2] + "***" + text[-2:]


def redact(event: dict[str, Any]) -> dict[str, Any]:
    """递归脱敏事件字典中的敏感字段；不改变原对象。"""
    cleaned: dict[str, Any] = {}
    for key, value in event.items():
        if isinstance(value, dict):
            cleaned[key] = redact(value)
        elif isinstance(value, list):
            cleaned[key] = [redact(item) if isinstance(item, dict) else item for item in value]
        elif SENSITIVE_KEYS.search(str(key)):
            cleaned[key] = mask_value(value)
        else:
            cleaned[key] = value
    return cleaned


def configure_logging(level: str = "INFO") -> None:
    logging.basicConfig(format="%(message)s", level=getattr(logging, level.upper(), logging.INFO))
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            lambda _logger, _method, event: redact(event),
            structlog.processors.JSONRenderer(ensure_ascii=False),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, level.upper(), logging.INFO)
        ),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    return structlog.get_logger(name)
