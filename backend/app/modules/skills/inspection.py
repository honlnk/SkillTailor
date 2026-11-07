"""技能检查视图服务（P07-04）：运行列表（执行路径对照）与内容差异。

只读服务，与 storage/crud 同层：归属语义一致（get_owned_skill → 他人
permission_denied、不存在 404）。差异对照的两个内容版本是「草稿或任一修订」，
输出分两层——业务摘要（workflow 结构变化：节点/入口/输入/依赖）与文件级
差异（unified diff 文本，带行数统计与截断标记）；运行列表按技能聚合正式与
试运行（试运行锁草稿快照，经 skill_snapshot.skill_id 关联，修订运行经
skill_revision_id 关联）。
"""

from __future__ import annotations

import difflib
import json
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.infrastructure.errors import NotFoundError
from app.modules.runtime_models import Run, RunStep, UserQuestion
from app.modules.skills import models, runner, storage

# 差异负载上限：防大文件/多文件撑爆响应；截断时如实标记，不静默丢内容。
MAX_DIFF_FILES = 50
MAX_DIFF_LINES_PER_FILE = 400
MAX_DIFF_LINE_CHARS = 2000
MAX_RUNS_LIMIT = 50

DRAFT_REF = "draft"


def draft_files_of(session: Session, *, actor_user_id: str,
                   skill_id: str) -> dict[str, str]:
    """草稿文件集；无草稿 404（供草稿流程/文件/试运行对照视图）。"""
    skill = storage.get_owned_skill(
        session, actor_user_id=actor_user_id, skill_id=skill_id)
    if not skill.draft_files:
        raise NotFoundError("草稿不存在")
    return dict(skill.draft_files)


def read_draft_file(session: Session, *, actor_user_id: str, skill_id: str,
                    path: str) -> str:
    """按归属读取草稿单个包文件；白名单外与不存在同样 404（同 read_file）。"""
    files = draft_files_of(session, actor_user_id=actor_user_id, skill_id=skill_id)
    try:
        normalized = storage.check_path(path)
    except storage.SkillFileRejected:
        raise NotFoundError("文件不存在") from None
    content = files.get(normalized)
    if content is None:
        raise NotFoundError("文件不存在")
    return content


def read_draft_workflow(session: Session, *, actor_user_id: str,
                        skill_id: str) -> dict:
    """草稿的 workflow.json（保存草稿不做全图校验，解析失败如实 404 语义）。"""
    return json.loads(read_draft_file(
        session, actor_user_id=actor_user_id, skill_id=skill_id,
        path="workflow.json"))


def list_skill_runs(session: Session, *, actor_user_id: str, skill_id: str,
                    limit: int = 20) -> list[dict]:
    """本人该技能的运行列表（新在前）：执行路径对照与运行态速览。

    关联两条：修订运行 skill_revision_id ∈ 本技能修订；试运行（草稿快照）
    revision_id 为空，经快照内 skill_id 关联（JSON 路径查询）。
    """
    skill = storage.get_owned_skill(
        session, actor_user_id=actor_user_id, skill_id=skill_id)
    bounded = min(max(limit, 1), MAX_RUNS_LIMIT)
    stmt = (
        select(Run)
        .where(
            Run.owner_user_id == actor_user_id,
            Run.kind == runner.RUN_KIND,
            or_(
                Run.skill_revision_id.in_(
                    select(models.SkillRevision.id).where(
                        models.SkillRevision.skill_id == skill.id)),
                Run.skill_snapshot["skill_id"].as_string() == skill.id,
            ),
        )
        .order_by(Run.created_at.desc(), Run.id.desc())
        .limit(bounded)
    )
    return [_run_row(run) for run in session.execute(stmt).scalars().all()]


def list_all_skill_runs(session: Session, *, actor_user_id: str,
                        limit: int = 20) -> list[dict]:
    """本人全部技能运行（跨技能聚合，P07-08 运行记录列表；新在前）。

    行内容与单技能列表一致（技能名取自运行自带快照——技能可能已删）。"""
    bounded = min(max(limit, 1), MAX_RUNS_LIMIT)
    stmt = (
        select(Run)
        .where(Run.owner_user_id == actor_user_id,
               Run.kind == runner.RUN_KIND)
        .order_by(Run.created_at.desc(), Run.id.desc())
        .limit(bounded)
    )
    return [_run_row(run) for run in session.execute(stmt).scalars().all()]


def _run_row(run: Run) -> dict:
    """运行行（列表与详情共用的摘要字段）。"""
    snapshot = run.skill_snapshot or {}
    error = run.error if isinstance(run.error, dict) else None
    return {
        "run_id": run.id,
        "skill_id": snapshot.get("skill_id"),
        "skill_name": snapshot.get("skill_name"),
        "status": run.status,
        "mode": run.mode,
        "source": snapshot.get("source"),
        "revision_no": snapshot.get("revision_no"),
        "executed_path": list(run.executed_path or []),
        "error_code": error.get("code") if error else None,
        "conversation_id": run.conversation_id,
        "created_at": run.created_at.isoformat() if run.created_at else None,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
    }


def _open_question(session: Session, run: Run) -> dict | None:
    """waiting_user 时的未决问题（最新一条；供运行详情返回原问题）。"""
    if run.status != "waiting_user":
        return None
    question = session.execute(
        select(UserQuestion)
        .where(UserQuestion.run_id == run.id, UserQuestion.status == "open")
        .order_by(UserQuestion.created_at.desc(), UserQuestion.id)
        .limit(1)
    ).scalar_one_or_none()
    if question is None:
        return None
    from app.modules.runtime.records import question_action_summary

    return {
        "question_id": question.id,
        "node_id": question.node_id,
        "kind": question.kind,
        "question": question.question_text,
        "options": question.options,
        "response_schema": question.response_schema,  # F4：答案结构
        "action": question_action_summary(question.action),  # F4/R-01
    }


def _detail_payload(session: Session, run: Run) -> dict:
    snapshot = run.skill_snapshot or {}
    steps = session.execute(
        select(RunStep).where(RunStep.run_id == run.id)
        .order_by(RunStep.order_index, RunStep.id)
    ).scalars().all()
    return {
        **_run_row(run),
        "inputs": run.inputs,
        "output": run.output,
        "error": run.error if isinstance(run.error, dict) else None,
        "snapshot": {
            "skill_id": snapshot.get("skill_id"),
            "skill_name": snapshot.get("skill_name"),
            "source": snapshot.get("source"),
            "revision_no": snapshot.get("revision_no"),
            "display_version": snapshot.get("display_version"),
        },
        "open_question": _open_question(session, run),
        "steps": [{
            "node_id": step.node_id,
            "node_type": step.node_type,
            "status": step.status,
            "input_summary": step.input_summary,
            "output_summary": step.output_summary,
            "error": step.error if isinstance(step.error, dict) else None,
            "started_at": step.started_at.isoformat() if step.started_at else None,
            "finished_at": step.finished_at.isoformat() if step.finished_at else None,
        } for step in steps],
    }


def _get_owned_run(session: Session, *, actor_user_id: str,
                   run_id: str) -> Run:
    run = session.get(Run, run_id)
    if (run is None or run.owner_user_id != actor_user_id
            or run.kind != runner.RUN_KIND):
        raise NotFoundError("运行不存在")
    return run


def skill_run_detail(session: Session, *, actor_user_id: str, skill_id: str,
                     run_id: str) -> dict:
    """单个运行详情（P07-05 试运行结果）：摘要 + 输入/输出/错误 + 步骤明细。

    归属=本人运行且属于该技能（修订关联或快照关联），不满足统一 404
    （不给可探测边界）。步骤按 order_index 排序（同节点重试多行保留）。
    """
    skill = storage.get_owned_skill(
        session, actor_user_id=actor_user_id, skill_id=skill_id)
    run = _get_owned_run(session, actor_user_id=actor_user_id, run_id=run_id)
    snapshot = run.skill_snapshot or {}
    linked = snapshot.get("skill_id") == skill.id
    if not linked and run.skill_revision_id:
        revision = session.get(models.SkillRevision, run.skill_revision_id)
        linked = revision is not None and revision.skill_id == skill.id
    if not linked:
        raise NotFoundError("运行不存在")
    return _detail_payload(session, run)


def owned_skill_run_detail(session: Session, *, actor_user_id: str,
                           run_id: str) -> dict:
    """运行详情（P07-08 运行记录页）：不经过技能路径——技能可能已被删除，
    详情依赖运行自带快照；归属=本人运行 + 技能运行类型，否则 404。"""
    run = _get_owned_run(session, actor_user_id=actor_user_id, run_id=run_id)
    return _detail_payload(session, run)


# ---------------------------------------------------------------- 复制源文件集


def revision_files_for_copy(
    session: Session, *, revision: models.SkillRevision | None,
) -> dict[str, str]:
    """复制源：读取修订的全部文件内容（path -> content），供复制为本人
    新技能（P07-07 复制修改）。调用方已完成归属校验。"""
    if revision is None:
        return {}
    rows = session.execute(
        select(models.SkillFile.path, models.SkillFile.content)
        .where(models.SkillFile.revision_id == revision.id)
        .order_by(models.SkillFile.path)).all()
    return {path: content for path, content in rows}


# ---------------------------------------------------------------- 内容差异


def _revision_meta(revision: models.SkillRevision) -> dict:
    return {
        "ref": revision.id,
        "revision_no": revision.revision_no,
        "display_version": revision.display_version,
        "created_at": revision.created_at.isoformat() if revision.created_at else None,
    }


def revision_diff(session: Session, *, actor_user_id: str, skill_id: str,
                  from_ref: str | None = None,
                  to_ref: str | None = None) -> dict:
    """两个内容版本（draft 或修订 ID）的差异：业务摘要 + 文件差异。

    默认对照制作中视角：有草稿 → 当前修订 → 草稿；无草稿 → 前一修订 →
    当前修订（首个修订无前序时对自身对比，差异为空，如实呈现）。
    """
    skill = storage.get_owned_skill(
        session, actor_user_id=actor_user_id, skill_id=skill_id)
    revisions = session.execute(
        select(models.SkillRevision)
        .where(models.SkillRevision.skill_id == skill.id)
        .order_by(models.SkillRevision.revision_no)
    ).scalars().all()
    by_id = {r.id: r for r in revisions}

    def _resolve(ref: str) -> tuple[str, dict[str, str], dict]:
        """ref → (角色, 文件集, 元数据)；draft 引用无草稿时 404。"""
        if ref == DRAFT_REF:
            files = draft_files_of(
                session, actor_user_id=actor_user_id, skill_id=skill_id)
            return DRAFT_REF, files, {"ref": DRAFT_REF, "revision_no": None,
                                      "display_version": None,
                                      "created_at": None}
        revision = by_id.get(ref)
        if revision is None:
            raise NotFoundError("技能修订不存在")
        return ("revision",
                {f.path: f.content for f in revision.files},
                _revision_meta(revision))

    if to_ref is None:
        to_ref = DRAFT_REF if skill.draft_files else (
            revisions[-1].id if revisions else DRAFT_REF)
    if from_ref is None:
        if to_ref == DRAFT_REF:
            current = (skill.current_revision_id
                       or (revisions[-1].id if revisions else None))
            if current is None or current not in by_id:
                # 无已保存修订的纯草稿技能：与空文件集对比（全部为新增）。
                _, after_files, after_meta = _resolve(to_ref)
                return _diff_payload(
                    {"ref": "empty", "revision_no": None,
                     "display_version": None, "created_at": None},
                    {}, after_files, after_meta)
            from_ref = current
        else:
            to_no = by_id[to_ref].revision_no
            prev = next((r for r in reversed(revisions)
                         if r.revision_no < to_no), None)
            from_ref = prev.id if prev else to_ref
    _, before_files, before_meta = _resolve(from_ref)
    _, after_files, after_meta = _resolve(to_ref)
    return _diff_payload(before_meta, before_files, after_files, after_meta)


def _diff_payload(before_meta: dict, before_files: dict[str, str],
                  after_files: dict[str, str], after_meta: dict) -> dict:
    all_paths = sorted(set(before_files) | set(after_files))
    files = [
        _file_diff(path, before_files.get(path), after_files.get(path))
        for path in all_paths
        if before_files.get(path) != after_files.get(path)
    ]
    truncated = len(files) > MAX_DIFF_FILES
    return {
        "from": before_meta,
        "to": after_meta,
        "summary": _workflow_summary(
            _try_json(before_files.get("workflow.json")),
            _try_json(after_files.get("workflow.json"))),
        "files": files[:MAX_DIFF_FILES],
        "truncated": truncated,
    }


def _try_json(content: str | None) -> dict | None:
    if content is None:
        return None
    try:
        parsed = json.loads(content)
    except (TypeError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _file_diff(path: str, before: str | None, after: str | None) -> dict:
    """单文件 unified diff（带行数统计）；超限截断并标记，不静默丢。"""
    change = ("added" if before is None
              else "removed" if after is None else "modified")
    lines_a = before.splitlines() if before is not None else []
    lines_b = after.splitlines() if after is not None else []
    diff = list(difflib.unified_diff(
        lines_a, lines_b, fromfile=f"a/{path}", tofile=f"b/{path}",
        lineterm=""))
    added = sum(1 for line in diff
                if line.startswith("+") and not line.startswith("+++"))
    removed = sum(1 for line in diff
                  if line.startswith("-") and not line.startswith("---"))
    truncated = len(diff) > MAX_DIFF_LINES_PER_FILE
    body = [line[:MAX_DIFF_LINE_CHARS] for line in diff[:MAX_DIFF_LINES_PER_FILE]]
    return {
        "path": path,
        "change": change,
        "lines_added": added,
        "lines_removed": removed,
        "diff": "\n".join(body),
        "truncated": truncated,
    }


def _workflow_summary(before: dict | None, after: dict | None) -> dict:
    """业务摘要：节点/入口/输入规范/依赖的结构变化（不含文件原文）。"""
    if before is None or after is None:
        return {"available": before is not None and after is not None,
                "nodes_added": [], "nodes_removed": [], "nodes_modified": [],
                "entry": None, "inputs_added": [], "inputs_removed": [],
                "inputs_modified": [], "required_added": [],
                "required_removed": [], "dependencies_added": [],
                "dependencies_removed": []}

    def _nodes(workflow: dict) -> dict[str, Any]:
        return {n.get("id"): n for n in workflow.get("nodes", [])
                if isinstance(n, dict) and n.get("id")}

    nodes_before, nodes_after = _nodes(before), _nodes(after)
    entry = None
    if before.get("entry") != after.get("entry"):
        entry = {"from": before.get("entry"), "to": after.get("entry")}

    def _schema(workflow: dict) -> tuple[dict, set[str]]:
        schema = workflow.get("inputs_schema") or {}
        properties = schema.get("properties") or {}
        required = schema.get("required") or []
        return properties, set(required)

    props_before, req_before = _schema(before)
    props_after, req_after = _schema(after)

    def _deps(workflow: dict) -> dict[str, Any]:
        return {d.get("tool"): d.get("contract_version")
                for d in workflow.get("dependencies", [])
                if isinstance(d, dict) and d.get("tool")}

    deps_before, deps_after = _deps(before), _deps(after)
    return {
        "available": True,
        "nodes_added": sorted(i for i in nodes_after if i not in nodes_before),
        "nodes_removed": sorted(i for i in nodes_before if i not in nodes_after),
        "nodes_modified": sorted(i for i in nodes_after
                                 if i in nodes_before
                                 and nodes_after[i] != nodes_before[i]),
        "entry": entry,
        "inputs_added": sorted(k for k in props_after if k not in props_before),
        "inputs_removed": sorted(k for k in props_before if k not in props_after),
        "inputs_modified": sorted(k for k in props_after
                                  if k in props_before
                                  and props_after[k] != props_before[k]),
        "required_added": sorted(req_after - req_before),
        "required_removed": sorted(req_before - req_after),
        "dependencies_added": sorted(k for k in deps_after if k not in deps_before),
        "dependencies_removed": sorted(k for k in deps_before if k not in deps_after),
    }
