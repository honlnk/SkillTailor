"""测试边界：目录即分类，未声明的新目录拒绝收集。"""

from __future__ import annotations

import os
import pathlib

import pytest

from app.infrastructure import db
from app.infrastructure.testing import require_test_database

if os.getenv("SKILLTAILOR_QUICK") == "1":
    from tests.quick_guard import install
    install()

# 测试模式使用固定合成主密钥（32 字节 urlsafe base64，可入库可复现，非任何
# 真实凭据）；绝不读取项目 .env 的 MASTER_KEY。缺密钥路径的测试自行 monkeypatch。
if os.getenv("SKILLTAILOR_TEST_MODE") == "1":
    os.environ.setdefault("MASTER_KEY", "U2tpbGxUYWlsb3JUZXN0T25seTAwMDAwMDAwMDAwMDA")

CATEGORIES = {"unit", "integration", "online", "real_model"}


def _category(path: pathlib.Path) -> str | None:
    try:
        relative = path.resolve().relative_to(pathlib.Path(__file__).parent)
    except ValueError:
        return None
    return relative.parts[0] if relative.parts else None


def pytest_ignore_collect(collection_path, config):
    category = _category(collection_path)
    if category not in CATEGORIES:
        return False
    expression = str(config.getoption("markexpr") or config.getini("addopts") or "")
    selected = [pathlib.Path(value) for value in config.getoption("file_or_dir")]
    # 按 -m 或明确目录调度时，其他类别的模块连导入都不允许。
    if expression:
        import shlex
        tokens = shlex.split(expression)
        selected_marker = None
        for index, token in enumerate(tokens):
            if token == "-m" and index + 1 < len(tokens):
                selected_marker = tokens[index + 1]
            elif token.startswith("-m="):
                selected_marker = token[3:]
        if selected_marker:
            return category not in selected_marker
    selected_categories = {
        value.parts[1] for value in selected
        if len(value.parts) > 1 and value.parts[0] == "tests"
        and value.parts[1] in CATEGORIES
    }
    if len(selected_categories) == 1:
        return category not in selected_categories
    if selected_categories:
        return False
    return category in ("online", "real_model")


def pytest_collection_modifyitems(config, items):
    for item in items:
        category = _category(pathlib.Path(str(item.fspath)))
        if category not in CATEGORIES:
            pytest.fail(f"测试未声明分类，拒绝收集：{item.nodeid}", pytrace=False)
        item.add_marker(category)


def pytest_runtest_setup(item):
    if _category(pathlib.Path(str(item.fspath))) != "integration":
        return
    require_test_database()
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.engine import URL

    engine = create_engine(URL.create(
        "mysql+pymysql", username=os.environ["TEST_MYSQL_USER"],
        password=os.environ["TEST_MYSQL_PASSWORD"],
        host=os.getenv("TEST_MYSQL_HOST", "127.0.0.1"),
        port=int(os.getenv("TEST_MYSQL_PORT", "3306")),
        database=os.environ["TEST_MYSQL_DATABASE"], query={"charset": "utf8mb4"},
    ), pool_pre_ping=True, future=True)
    db._engine = engine
    db._session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_teardown(item):
    """夹具收尾（finalizer）先跑完，之后才做引擎回收与连接清扫。

    普通钩子实现先于 finalizer 执行——在夹具仍在用连接时强杀会产生整批
    2013 Lost connection，清理没跑完又污染后续用例。hookwrapper 保证
    清扫发生在最后，finalizer 抛错也会先被记录、再走兜底。
    """
    yield
    if _category(pathlib.Path(str(item.fspath))) != "integration":
        return
    if db._engine is not None:
        db._engine.dispose()
    db._engine = None
    db._session_factory = None
    # 兜底：强杀本测试账号名下的全部其余连接。夹具收尾异常可能留下持有
    # 未提交事务（行锁/间隙锁）的会话，dispose 关不掉已借出的连接，锁会
    # 跨用例存活并让后续插入全部 1205。每用例后清零，锁无法外溢。
    import pymysql

    sweeper = pymysql.connect(
        host=os.getenv("TEST_MYSQL_HOST", "127.0.0.1"),
        port=int(os.getenv("TEST_MYSQL_PORT", "3306")),
        user=os.environ["TEST_MYSQL_USER"],
        password=os.environ["TEST_MYSQL_PASSWORD"],
        database=os.environ["TEST_MYSQL_DATABASE"],
        charset="utf8mb4", autocommit=True,
    )
    try:
        with sweeper.cursor() as cursor:
            cursor.execute(
                "SELECT id FROM information_schema.processlist "
                "WHERE user = %s AND id <> CONNECTION_ID()",
                (os.environ["TEST_MYSQL_USER"],))
            for (conn_id,) in cursor.fetchall():
                try:
                    cursor.execute(f"KILL {int(conn_id)}")
                except Exception:  # noqa: BLE001 - 连接可能恰在此时自行退出
                    pass
            # 队列清扫：任务队列是全局共享的易失状态，失败/中断用例留下的
            # queued/running 任务会被后续用例的 claim_next_job 抢先认领，
            # 让「期望领到自己的任务」的调度断言全部错位。终态任务不可认领，
            # 保留作核对证据。测试库专属，无生产进程在此队列上运行。
            cursor.execute(
                "DELETE FROM jobs WHERE status IN ('queued', 'running')")
            # 孤儿运行清扫：runs.owner_user_id 无外键，夹具删用户漏清运行时
            # 不报错、只留脏行。owner 已不存在的运行没有任何用例还会关心，
            # 连同子行一并清掉，防止测试库跨次运行持续累积。
            cursor.execute(
                "CREATE TEMPORARY TABLE _orphan_runs AS "
                "SELECT r.id FROM runs r LEFT JOIN users u ON u.id = r.owner_user_id "
                "WHERE u.id IS NULL")
            cursor.execute(
                "UPDATE conversation_messages m JOIN _orphan_runs t "
                "ON m.run_id = t.id SET m.run_id = NULL")
            cursor.execute(
                "UPDATE runs x JOIN _orphan_runs t ON x.waiting_on_run_id = t.id "
                "SET x.waiting_on_run_id = NULL")
            for sql in (
                "DELETE e FROM run_events e JOIN _orphan_runs t ON e.task_id = t.id",
                "DELETE s FROM run_steps s JOIN _orphan_runs t ON s.run_id = t.id",
                "DELETE q FROM user_questions q JOIN _orphan_runs t ON q.run_id = t.id",
                "DELETE j FROM jobs j JOIN _orphan_runs t ON j.run_id = t.id",
                "DELETE n FROM task_notifications n JOIN _orphan_runs t ON n.run_id = t.id",
                "DELETE r FROM runs r JOIN _orphan_runs t ON r.id = t.id",
            ):
                cursor.execute(sql)
            cursor.execute("DROP TEMPORARY TABLE _orphan_runs")
    finally:
        sweeper.close()
