"""R4.1 离线回归：发布聚合门禁——默认、在线、真实模型分别执行与结构化记录。

只测 scripts/ci.py 的调度与聚合语义，不真跑 pytest：替换模块属性
（_default/_online/_real_model）为受控结果，锁定——
- --release 依序执行三类门禁且不短路（一类失败其余照跑）；
- 失败返回 1、缺环境/跳过/空结果返回未完成（2）、全过返回 0；
- 三类各自成组（group 标签），在线烟测的记录组与默认门禁分离，
  不得宣称在线烟测属于默认门禁；
- 默认模式缺快照前置环境即未完成，不执行任何测试子进程。
"""

from __future__ import annotations

import importlib.util
import json
import pathlib
import sys

import pytest

_SCRIPT = pathlib.Path(__file__).resolve().parents[3] / "scripts" / "ci.py"
_SUMMARY = _SCRIPT.parents[1] / ".tmp" / "ci-summary.json"


def _load_script():
    spec = importlib.util.spec_from_file_location("ci_release_gate", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _fake(results, rows, calls, label):
    def run(results_, _env, _artifact):
        calls.append(label)
        results_.extend(rows)
    return run


def _read_summary() -> list[dict]:
    return json.loads(_SUMMARY.read_text(encoding="utf-8"))


def test_release_runs_all_three_groups_without_short_circuit(monkeypatch, capsys):
    """默认失败后在线与真实模型仍须执行：聚合不短路，失败返回 1。"""
    script = _load_script()
    calls: list[str] = []
    step = script.StepResult(name="某检查", status="failed", detail="d")
    monkeypatch.setattr(script, "_default",
                        _fake(script, [step], calls, "default"))
    monkeypatch.setattr(script, "_online", _fake(
        script, [script.StepResult(name="在线烟测", status="passed", detail="d")],
        calls, "online"))
    monkeypatch.setattr(script, "_real_model", _fake(
        script, [script.StepResult(name="真实模型", status="passed", detail="d")],
        calls, "real_model"))

    assert script.main(["--release"]) == 1
    assert calls == ["default", "online", "real_model"]
    rows = _read_summary()
    assert [r["name"] for r in rows] == ["某检查", "在线烟测", "真实模型"]


def test_release_missing_environment_is_incomplete_not_pass(monkeypatch):
    """缺环境/跳过（incomplete）不得记为通过：聚合返回 2。"""
    script = _load_script()
    monkeypatch.setattr(script, "_default", _fake(script, [
        script.StepResult(name="独立测试库前置检查", status="incomplete", detail="缺凭据")],
        [], "default"))
    monkeypatch.setattr(script, "_online", _fake(script, [
        script.StepResult(name="在线 HTTP 烟测", status="incomplete", detail="跳过")],
        [], "online"))
    monkeypatch.setattr(script, "_real_model", _fake(script, [
        script.StepResult(name="真实模型任务", status="passed", detail="d")],
        [], "real_model"))

    assert script.main(["--release"]) == 2
    statuses = {r["name"]: r["status"] for r in _read_summary()}
    assert statuses["独立测试库前置检查"] == "incomplete"
    assert statuses["在线 HTTP 烟测"] == "incomplete"


def test_release_all_groups_passed_returns_zero(monkeypatch):
    script = _load_script()
    for name, label in (("_default", "default"), ("_online", "online"),
                        ("_real_model", "real_model")):
        monkeypatch.setattr(script, name, _fake(script, [
            script.StepResult(name=f"{label}-检查", status="passed", detail="d")],
            [], label))
    assert script.main(["--release"]) == 0


def test_release_groups_labeled_and_online_separate_from_default(monkeypatch, capsys):
    """结构化分组：在线烟测记录组与默认门禁分离，输出不得混同。"""
    script = _load_script()
    monkeypatch.setattr(script, "_default", _fake(script, [
        script.StepResult(name="离线与独立库后端测试", status="passed", detail="d")],
        [], "default"))
    monkeypatch.setattr(script, "_online", _fake(script, [
        script.StepResult(name="在线 HTTP 烟测", status="passed", detail="d")],
        [], "online"))
    monkeypatch.setattr(script, "_real_model", _fake(script, [
        script.StepResult(name="真实模型任务", status="passed", detail="d")],
        [], "real_model"))

    assert script.main(["--release"]) == 0
    rows = _read_summary()
    groups = {r["name"]: r.get("group") for r in rows}
    assert groups["离线与独立库后端测试"] == "默认门禁"
    assert groups["在线 HTTP 烟测"] == "在线烟测"
    assert groups["真实模型任务"] == "真实模型"
    out = capsys.readouterr().out
    assert "在线烟测不属于默认门禁" in out


def test_release_group_without_results_is_incomplete(monkeypatch):
    """某类门禁未产出任何结构化结果（如静默跳过）：聚合按未完成处理。"""
    script = _load_script()
    monkeypatch.setattr(script, "_default", _fake(script, [
        script.StepResult(name="离线与独立库后端测试", status="passed", detail="d")],
        [], "default"))
    monkeypatch.setattr(script, "_online", _fake(script, [], [], "online"))
    monkeypatch.setattr(script, "_real_model", _fake(script, [
        script.StepResult(name="真实模型任务", status="passed", detail="d")],
        [], "real_model"))

    assert script.main(["--release"]) == 2
    rows = _read_summary()
    assert any(r["name"].startswith("在线烟测") and r["status"] == "incomplete"
               for r in rows)


def test_default_mode_missing_snapshot_env_is_incomplete_without_running_tests(
        monkeypatch, capsys):
    """真实默认路径：缺快照前置环境 → 未完成，不执行任何测试子进程。"""
    script = _load_script()
    for name in ("APP_DB_SNAPSHOT_URL", "TEST_MYSQL_USER", "TEST_MYSQL_PASSWORD",
                 "TEST_MYSQL_DATABASE"):
        monkeypatch.delenv(name, raising=False)

    def _bomb(*_a, **_kw):  # pragma: no cover - 被调用即失败
        raise AssertionError("缺前置环境时不得执行测试")

    monkeypatch.setattr(script, "_pytest", _bomb)
    monkeypatch.setattr(script, "_frontend", _bomb)

    assert script.main([]) == 2
    rows = _read_summary()
    assert rows and rows[-1]["status"] == "incomplete"
