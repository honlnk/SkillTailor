"""F0 回归：测试清理语句必须携带过滤条件。"""

from __future__ import annotations

import ast
from pathlib import Path

TESTS = Path(__file__).resolve().parents[1]


def _sqlalchemy_delete_update_names(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "sqlalchemy":
            for alias in node.names:
                if alias.name in ("delete", "update"):
                    names.add(alias.asname or alias.name)
    return names


def _is_table_delete_or_update(call: ast.Call, names: set[str]) -> bool:
    """只认 SQLAlchemy 表级写法：Model.__table__.delete()/update() 或 sqlalchemy
    导入的 delete(Model)/update(Model)。dict.update、digest.update、
    httpx client.delete 等一律不算。"""
    func = call.func
    if isinstance(func, ast.Attribute) and func.attr in ("delete", "update"):
        return isinstance(func.value, ast.Attribute) and func.value.attr == "__table__"
    return isinstance(func, ast.Name) and func.id in names


def test_no_unfiltered_delete_or_update_in_tests():
    offenders: list[str] = []
    for path in TESTS.rglob("*.py"):
        if path.name in {"conftest.py", "test_cleanup_guard.py"}:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        names = _sqlalchemy_delete_update_names(tree)
        # 记录出现在某个 .where(...) 接收链里的节点 id：delete()/update() 只有
        # 作为 where 的接收者（如 table.delete().where(cond)）才算带过滤。
        guarded: set[int] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                    and node.func.attr == "where" and node.args:
                for child in ast.walk(node.func.value):
                    guarded.add(id(child))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and _is_table_delete_or_update(node, names) \
                    and id(node) not in guarded:
                offenders.append(f"{path.relative_to(TESTS)}:{node.lineno}")
    assert not offenders, "存在无过滤条件的整表删除/更新：" + ", ".join(offenders)
