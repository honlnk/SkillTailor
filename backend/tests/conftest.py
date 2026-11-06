"""P10-09 测试分组：自动给「真的连 MySQL」的模块打 integration 标记。

维护成本考虑：不要求 36 个模块各写一行 `pytestmark`——按模块源码是否引用
会话工厂 / 应用工厂 / 会话作用域来判定，新增同类测试自动归类。真实模型与
浏览器测试用显式 marker（`real_model` / `browser`），由 CI 脚本显式调度。

判定是保守的：只要模块里出现数据库落地入口就按集成对待，宁可多标也不会
把真连库的用例漏进「快速门禁」。
"""

from __future__ import annotations

import pathlib

DB_MARKERS = (
    "get_session_factory",
    "create_app(",
    "session_scope",
)


def pytest_collection_modifyitems(config, items):
    cache: dict[str, bool] = {}
    for item in items:
        path = pathlib.Path(str(item.fspath))
        key = str(path)
        if key not in cache:
            try:
                source = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                source = ""
            cache[key] = any(marker in source for marker in DB_MARKERS)
        if cache[key] and not item.get_closest_marker("integration"):
            item.add_marker("integration")
