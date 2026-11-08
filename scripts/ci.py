"""统一 CI 入口：快速、默认、在线烟测、真实模型与发布聚合五类显式调度。

发布聚合（--release，R4.1）依序执行默认、在线烟测、真实模型三类门禁，
各自成组结构化记录、不短路；失败返回 1，缺环境、跳过或某类未产出结果
返回未完成（2）。在线烟测是独立记录组，不属于默认门禁。
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import subprocess
import sys
from dataclasses import asdict, dataclass

ROOT = pathlib.Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"


@dataclass
class StepResult:
    name: str
    status: str  # passed / failed / incomplete
    detail: str = ""
    group: str = ""  # 发布聚合的记录组（默认门禁 / 在线烟测 / 真实模型）


def _pytest(args: list[str], env: dict[str, str], artifact: pathlib.Path, name: str) -> StepResult:
    artifact.unlink(missing_ok=True)
    completed = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", *args], cwd=BACKEND, env=env
    )
    rows = json.loads(artifact.read_text(encoding="utf-8")) if artifact.exists() else []
    calls = [row for row in rows if row["when"] == "call"]
    failures = [row for row in rows if row["outcome"] == "failed" or row["when"] == "setup" and row["outcome"] == "failed"]
    skips = [row for row in rows if row["outcome"] == "skipped"]
    detail = f"exit={completed.returncode}, 结构化结果={len(rows)}, 通过={len([r for r in calls if r['outcome'] == 'passed'])}, 跳过={len(skips)}"
    if completed.returncode != 0 or failures or not rows:
        return StepResult(name, "failed", detail)
    if skips:
        return StepResult(name, "incomplete", detail + "；跳过不是通过")
    return StepResult(name, "passed", detail)


def _frontend(results: list[StepResult], env: dict[str, str]) -> None:
    for name, command in (("前端类型检查", ["npm", "run", "typecheck"]),
                          ("双前端构建", ["npm", "run", "build"])):
        code = subprocess.run(command, cwd=ROOT, env=env).returncode
        results.append(StepResult(name, "passed" if code == 0 else "failed", f"exit={code}"))


def _snapshot(label: str, env: dict[str, str], output: pathlib.Path) -> StepResult | None:
    if not env.get("APP_DB_SNAPSHOT_URL", "").strip():
        return StepResult("应用库快照前置", "incomplete",
                          "缺少 APP_DB_SNAPSHOT_URL，无法证明默认应用库未被测试修改")
    code = subprocess.run([sys.executable, str(ROOT / "scripts" / "app_db_snapshot.py"), str(output)],
                          cwd=ROOT, env=env, capture_output=True, text=True).returncode
    return None if code == 0 else StepResult(label, "failed", f"exit={code}")


def _default(results: list[StepResult], env: dict[str, str], artifact: pathlib.Path) -> None:
    sys.path.insert(0, str(BACKEND))
    env["SKILLTAILOR_TEST_MODE"] = "1"
    before = ROOT / ".tmp" / "app-db-before.json"
    after = ROOT / ".tmp" / "app-db-after.json"
    failed_snapshot = _snapshot("应用库前置快照", env, before)
    if failed_snapshot is not None:
        results.append(failed_snapshot)
        return
    from app.infrastructure.testing import TestDatabaseRequired, require_test_database

    try:
        require_test_database()
    except TestDatabaseRequired as exc:
        results.append(StepResult("独立测试库前置检查", "incomplete", str(exc)))
        return

    from sqlalchemy import create_engine, inspect, text
    from sqlalchemy.engine import URL

    engine = create_engine(URL.create(
        "mysql+pymysql", username=env["TEST_MYSQL_USER"], password=env["TEST_MYSQL_PASSWORD"],
        host=env.get("TEST_MYSQL_HOST", "127.0.0.1"), port=int(env.get("TEST_MYSQL_PORT", "3306")),
        database=env["TEST_MYSQL_DATABASE"], query={"charset": "utf8mb4"},
    ))
    try:
        with engine.connect() as conn:
            grants = [row[0] for row in conn.execute(text("SHOW GRANTS FOR CURRENT_USER()"))]
            if any("*.*" in grant and any(word in grant.upper() for word in
                   ("ALL PRIVILEGES", "INSERT", "UPDATE", "DELETE", "CREATE", "DROP")) for grant in grants):
                results.append(StepResult("测试账号权限边界", "failed",
                                          "测试账号持有跨库写权限，禁止用于集成测试"))
                return
            tables = [row[0] for row in conn.execute(text(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = DATABASE() AND table_name != 'alembic_version'"))]
    finally:
        engine.dispose()
    if tables:
        results.append(StepResult("独立测试库全新检查", "failed",
                                  f"测试库已有业务表：{', '.join(sorted(tables)[:8])}"))
        return

    for _ in range(2):
        code = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"],
                              cwd=BACKEND, env=env).returncode
        if code != 0:
            results.append(StepResult("迁移与幂等", "failed", f"exit={code}"))
            return
    results.append(StepResult("迁移与幂等", "passed", "upgrade head 连续两次成功"))
    results.append(_pytest(["tests/unit", "tests/integration"],
                           env, artifact, "离线与独立库后端测试"))
    _frontend(results, env)
    failed_snapshot = _snapshot("应用库后置快照", env, after)
    if failed_snapshot is not None:
        results.append(failed_snapshot)
        return
    if before.read_text(encoding="utf-8") != after.read_text(encoding="utf-8"):
        results.append(StepResult("默认应用库不变性", "failed", "前后快照不一致"))
    else:
        results.append(StepResult("默认应用库不变性", "passed", "表清单与 CHECKSUM 前后一致"))


def _online(results: list[StepResult], env: dict[str, str], artifact: pathlib.Path) -> None:
    results.append(_pytest(["tests/online"], env, artifact, "在线 HTTP 烟测"))


def _real_model(results: list[StepResult], env: dict[str, str], artifact: pathlib.Path) -> None:
    results.append(_pytest(["tests/real_model"], env, artifact, "真实模型任务"))


def _release(results: list[StepResult], env: dict[str, str], artifact: pathlib.Path) -> None:
    """发布聚合（R4.1）：三类门禁依序执行、不短路，各自成组结构化记录。"""
    sections = (("默认门禁", _default), ("在线烟测", _online), ("真实模型", _real_model))
    for label, run in sections:
        before = len(results)
        run(results, env, artifact)
        if len(results) == before:
            results.append(StepResult(f"{label}结果", "incomplete",
                                      "该类门禁未产出任何结构化结果"))
        for row in results[before:]:
            row.group = label


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    gate = parser.add_mutually_exclusive_group()
    gate.add_argument("--quick", action="store_true", help="仅离线测试与前端静态检查")
    gate.add_argument("--online", action="store_true", help="在线 HTTP 烟测")
    gate.add_argument("--real-model", action="store_true", help="真实模型显式任务")
    gate.add_argument("--release", action="store_true",
                      help="发布聚合：默认+在线+真实模型依序执行，分别结构化记录")
    args = parser.parse_args(argv)

    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join([str(BACKEND), str(ROOT), str(BACKEND / "tests")])
    env["SKILLTAILOR_CI_RESULTS"] = str(ROOT / ".tmp" / "ci-results.json")
    env["PYTEST_PLUGINS"] = "scripts.pytest_result_plugin"
    env.pop("PYTEST_ADDOPTS", None)
    artifact = ROOT / ".tmp" / "ci-results.json"
    artifact.parent.mkdir(exist_ok=True)
    results: list[StepResult] = []

    if args.quick:
        env["SKILLTAILOR_QUICK"] = "1"
        results.append(_pytest(["-m", "unit", "tests/unit"], env, artifact, "离线后端测试"))
        _frontend(results, env)
    elif args.release:
        _release(results, env, artifact)
    elif args.online:
        _online(results, env, artifact)
    elif args.real_model:
        _real_model(results, env, artifact)
    else:
        _default(results, env, artifact)

    summary = ROOT / ".tmp" / "ci-summary.json"
    summary.write_text(json.dumps([asdict(row) for row in results], ensure_ascii=False, indent=2),
                       encoding="utf-8")
    for row in results:
        group = f" [{row.group}]" if row.group else ""
        print(f"[{row.status.upper()}]{group} {row.name}: {row.detail}")
    if any(row.status == "failed" for row in results):
        return 1
    if any(row.status == "incomplete" for row in results):
        print("CI INCOMPLETE：存在跳过或必需环境缺失，不能记为通过。")
        return 2
    if args.release:
        print("发布聚合：默认门禁 + 在线烟测 + 真实模型 三类分别结构化记录；"
              "在线烟测不属于默认门禁。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
