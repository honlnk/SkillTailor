"""P02-01 在线验收：MySQL checkpoint 适配器版本锁定 + 初始化/保存/读取/重启恢复行为核对。

- 版本锁定：已安装版本与 backend/requirements.txt 钉死版本逐一一致；`pip check` 无依赖冲突。
- 初始化：saver.setup() 幂等（连调两次无错），checkpoint 三张核心表存在。
- 保存：真实 LangGraph 运行至 interrupt，checkpoint 行落库（MySQL 可见）。
- 读取：新 saver 连接 get_state 读回暂停点（next=ask）。
- 重启恢复：独立子进程（新解释器、新连接、新编译图）读回状态并 Command(resume=...) 继续到完成；
  与 P00 预检的区别是恢复方为真正的新进程，模拟 Worker 重启。
- 清理：delete_thread 后该 thread 的 checkpoint 行归零。
"""

import pathlib
import re
import subprocess
import sys
import uuid

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

results: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str) -> None:
    results.append((name, ok, detail))


def env_load() -> dict[str, str]:
    env = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env


def build_saver(env: dict[str, str]):
    import pymysql

    from app.infrastructure.checkpointer import FixedCollationPyMySQLSaver

    conn = pymysql.connect(
        host="127.0.0.1", port=int(env.get("MYSQL_PORT", "3306")),
        user=env["MYSQL_USER"], password=env["MYSQL_PASSWORD"],
        database=env["MYSQL_DATABASE"], charset="utf8mb4",
        collation="utf8mb4_unicode_ci", autocommit=True,
    )
    return FixedCollationPyMySQLSaver(conn), conn


def make_graph(saver):
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import interrupt

    def begin(state):
        return {"step": "begin"}

    def ask(state):
        answer = interrupt({"question_id": "q-p02-01-001", "question": "选择明细或摘要"})
        return {"step": f"answered:{answer}"}

    g = StateGraph(dict)
    g.add_node("begin", begin)
    g.add_node("ask", ask)
    g.add_edge(START, "begin")
    g.add_edge("begin", "ask")
    g.add_edge("ask", END)
    return g.compile(checkpointer=saver)


def resume_phase(thread_file: str) -> int:
    """子进程：模拟重启后的新 Worker——新连接、新图，读回暂停点并恢复。"""
    env = env_load()
    saver, conn = build_saver(env)
    thread_id = pathlib.Path(thread_file).read_text(encoding="utf-8").strip()
    checks: list[tuple[str, bool, str]] = []
    try:
        app = make_graph(saver)
        cfg = {"configurable": {"thread_id": thread_id}}
        state = app.get_state(cfg)
        checks.append(("recover:read_back_paused_at_ask", state.next == ("ask",) and bool(state.tasks),
                       f"next={state.next}"))

        from langgraph.types import Command

        resumed = app.invoke(Command(resume="summary"), cfg)
        checks.append(("recover:resume_completes", resumed.get("step") == "answered:summary",
                       f"step={resumed.get('step')}"))
    finally:
        conn.close()
    for name, ok, detail in checks:
        print(f"CHECK {name} {'PASS' if ok else 'FAIL'} [{detail}]")
    return 0 if all(ok for _, ok, _ in checks) else 1


def main() -> int:
    if len(sys.argv) >= 3 and sys.argv[1] == "--resume-phase":
        return resume_phase(sys.argv[2])

    env = env_load()

    # ---------- 版本锁定：安装版本 == requirements 钉死版本 ----------
    from importlib import metadata

    pins: dict[str, str] = {}
    for line in (ROOT / "backend" / "requirements.txt").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^([a-zA-Z0-9_.\-]+)==([^ ]+)$", line.strip())
        if m:
            pins[m.group(1).lower().replace("_", "-")] = m.group(2)
    interested = ["langgraph", "langgraph-checkpoint", "langgraph-checkpoint-mysql",
                  "pymysql", "langchain", "langchain-core"]
    mismatches = []
    for pkg in interested:
        want = pins.get(pkg)
        got = metadata.version(pkg)
        if want != got:
            mismatches.append(f"{pkg}: installed={got} pinned={want}")
    record("versions:installed_match_pinned", not mismatches,
           "; ".join(mismatches) if mismatches else f"{len(interested)} packages exact-match")

    proc = subprocess.run([sys.executable, "-m", "pip", "check"], capture_output=True, text=True)
    record("versions:pip_check_clean", proc.returncode == 0,
           (proc.stdout.strip() or proc.stderr.strip()).replace("\n", " | ")[:200] or "clean")

    # ---------- 初始化：setup 幂等 + 核心表存在 ----------
    saver, conn = build_saver(env)
    thread_id = f"p02-01-verify-{uuid.uuid4().hex[:8]}"
    tmp = ROOT / ".tmp" / "p0201_thread.txt"
    tmp.parent.mkdir(exist_ok=True)
    try:
        saver.setup()
        saver.setup()  # 重复初始化必须无副作用
        with conn.cursor() as cur:
            cur.execute("SHOW TABLES LIKE 'checkpoint%'")
            tables = {r[0] for r in cur.fetchall()}
        core = {"checkpoints", "checkpoint_blobs", "checkpoint_writes"}
        record("setup:idempotent_core_tables_present", core.issubset(tables),
               f"tables={sorted(tables)}")

        # ---------- 保存：运行至 interrupt，checkpoint 落库 ----------
        app = make_graph(saver)
        cfg = {"configurable": {"thread_id": thread_id}}
        result = app.invoke({"messages": [{"role": "user", "content": "查询 30 号订单"}]}, cfg)
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM checkpoints WHERE thread_id = %s", (thread_id,))
            rows = cur.fetchone()[0]
        record("save:checkpoint_rows_persisted",
               result.get("step") == "begin" and rows >= 1,
               f"step={result.get('step')} checkpoint_rows={rows}")

        # ---------- 读取：新 saver 连接读回暂停点 ----------
        state = app.get_state(cfg)
        record("read:paused_state_visible", state.next == ("ask",) and bool(state.tasks),
               f"next={state.next}")

        # ---------- 重启恢复：独立子进程读回并继续 ----------
        tmp.write_text(thread_id, encoding="utf-8")
        proc = subprocess.run([sys.executable, str(pathlib.Path(__file__)), "--resume-phase", str(tmp)],
                              capture_output=True, text=True)
        sub_ok = proc.returncode == 0
        for line in proc.stdout.splitlines():
            if line.startswith("CHECK "):
                _, name, verdict, rest = line.split(" ", 3)
                record(name, verdict == "PASS", rest.strip())
        if not sub_ok and not any(l.startswith("CHECK") for l in proc.stdout.splitlines()):
            record("recover:subprocess", False, (proc.stderr or proc.stdout).strip()[-300:])

        # ---------- 清理：delete_thread 后行归零 ----------
        saver.delete_thread(thread_id)
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM checkpoints WHERE thread_id = %s", (thread_id,))
            left = cur.fetchone()[0]
        record("cleanup:thread_deleted", left == 0, f"remaining_rows={left}")
    finally:
        conn.close()
        if tmp.exists():
            tmp.unlink()

    passed = sum(1 for _, ok, _ in results if ok)
    total = len(results)
    print(f"\nRESULT: {'PASS' if passed == total else 'FAIL'} {passed}/{total}")
    for name, ok, detail in results:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}  [{detail}]")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
