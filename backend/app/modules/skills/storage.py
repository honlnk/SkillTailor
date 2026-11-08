"""个人技能文本文件存储与受限读取（P06-05/P06-06）。

- 包文件保存在应用库（skill_files），以修订 ID + 规范化相对路径定位，不落磁盘；
  库内没有真实符号链接，绝对路径、Windows 盘符、反斜杠、.. 穿越与白名单外
  路径在路径规范化时即拒绝（覆盖"拒绝绝对路径、目录穿越、符号链接形态"）。
- 白名单文本文件：SKILL.md、workflow.json（必选），examples.json 与
  references/*.md|txt（可选）；限制单文件大小、references 数量、文件总数与
  总字节数（超限拒绝）。
- 修订不可变：save_revision/create_skill 只插入新修订与新文件行，任何代码
  路径不得 UPDATE 已有修订/文件；当前修订是 skills 指针。
- 保存时经统一校验器（workflow_validation + 本模块真实工具契约）做完整流程
  校验——模型生成、页面保存与执行共用同一校验结果（P06-04 契约）。
- 读取经归属校验（ensure_owned 语义）：先摘要（文件清单与大小，不含内容），
  后说明（SKILL.md/workflow.json），references 按需读取；白名单外路径与
  不存在路径同样返回"不存在"，不提供路径探测通道；不注册通用文件工具。
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.infrastructure.errors import (
    AppError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
)
from app.infrastructure.limits import load_limits
from app.modules.ownership import ensure_owned
from app.modules.skills import contracts as skill_contracts
from app.modules.skills import models
from app.modules.runtime.workflow_validation import validate_workflow

# ---------------------------------------------------------------- 路径与限制

ROOT_FILES = ("SKILL.md", "workflow.json", "examples.json")
REFERENCE_PATTERN = re.compile(
    r"^references/[A-Za-z0-9][A-Za-z0-9._-]{0,63}\.(?:md|txt)$")
_WORKFLOW_ID = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")
_WINDOWS_DRIVE = re.compile(r"^[A-Za-z]:")

# P10-08：包大小上限集中声明在 infrastructure/limits（六类上限一处可查），
# 此处保留同名模块常量供既有代码与测试引用，取值来自同一来源。
_PACKAGE_LIMITS = load_limits()[0].package
MAX_PATH_CHARS = _PACKAGE_LIMITS.max_path_chars
MAX_REFERENCE_FILES = _PACKAGE_LIMITS.max_reference_files
MAX_TOTAL_FILES = _PACKAGE_LIMITS.max_total_files
MAX_TOTAL_BYTES = _PACKAGE_LIMITS.max_total_bytes
# workflow.json 与校验器 MAX_BYTES（1 MiB）一致；SKILL.md 是说明正文，参考
# Agent Skills 常见规模取 64 KiB；examples 与单篇 references 取 256 KiB。
FILE_MAX_BYTES = {
    "SKILL.md": _PACKAGE_LIMITS.skill_md_max_bytes,
    "workflow.json": _PACKAGE_LIMITS.workflow_json_max_bytes,
    "examples.json": _PACKAGE_LIMITS.examples_json_max_bytes,
}
REFERENCE_MAX_BYTES = _PACKAGE_LIMITS.reference_max_bytes


class SkillFileRejected(AppError):
    """文件集不满足路径/类型/数量/大小或结构限制（保存侧拒绝）。

    issues：程序校验失败的结构化问题数组（与统一校验器 ValidationIssue.as_dict
    同构：code/node_id/config_path/reason/fix_hint），页面与模型工具用它回填
    与独立校验等价的原因及修正提示（F5/问题 8）；路径/大小等文件级拒绝为空。
    """

    def __init__(self, message: str, *, detail: str | None = None,
                 issues: list[dict] | None = None) -> None:
        super().__init__(message, detail=detail)
        self.issues = list(issues) if issues else []


@dataclass(frozen=True)
class FileSetInfo:
    files: dict[str, str]          # 规范化路径 -> 原文内容
    protocol_version: str
    workflow_id: str
    content_hash: str
    total_bytes: int


def check_path(path: object) -> str:
    """规范化并校验包内相对路径；不在白名单内即抛 SkillFileRejected。"""
    if not isinstance(path, str) or not path:
        raise SkillFileRejected("文件路径必须是非空字符串")
    if len(path) > MAX_PATH_CHARS:
        raise SkillFileRejected(f"文件路径超过 {MAX_PATH_CHARS} 字符上限")
    if "\\" in path:
        raise SkillFileRejected("文件路径必须使用 / 分隔")
    if path.startswith("/"):
        raise SkillFileRejected("文件路径必须是包内相对路径")
    if _WINDOWS_DRIVE.match(path):
        raise SkillFileRejected("文件路径必须是包内相对路径")
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in path):
        raise SkillFileRejected("文件路径包含控制字符")
    parts = path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise SkillFileRejected("文件路径不得包含空段、. 或 .. 段")
    if path not in ROOT_FILES and not REFERENCE_PATTERN.fullmatch(path):
        raise SkillFileRejected(
            "只接受 SKILL.md、workflow.json、examples.json 与 references/*.md|txt 文本文件")
    return path


def _check_content(path: str, content: object) -> str:
    if not isinstance(content, str):
        raise SkillFileRejected(f"{path} 的内容必须是文本（UTF-8 字符串）")
    if "\x00" in content:
        raise SkillFileRejected(f"{path} 的内容包含 NUL 字符")
    size = len(content.encode("utf-8"))
    limit = FILE_MAX_BYTES.get(path, REFERENCE_MAX_BYTES)
    if size > limit:
        raise SkillFileRejected(f"{path} 超过单文件大小上限（{limit} 字节）")
    return content


def _parse_workflow(content: str) -> tuple[str, str]:
    try:
        workflow = json.loads(content)
    except json.JSONDecodeError as exc:
        raise SkillFileRejected(f"workflow.json 不是合法 JSON：{exc.msg}") from exc
    if not isinstance(workflow, dict):
        raise SkillFileRejected("workflow.json 必须是 JSON 对象")
    version = workflow.get("schema_version")
    workflow_id = workflow.get("id")
    if not isinstance(version, str) or not version:
        raise SkillFileRejected("workflow.json 缺少字符串 schema_version")
    if not isinstance(workflow_id, str) or not _WORKFLOW_ID.fullmatch(workflow_id):
        raise SkillFileRejected("workflow.json 的 id 不符合流程 ID 规则")
    return version, workflow_id


def _check_examples(content: str) -> None:
    try:
        json.loads(content)
    except json.JSONDecodeError as exc:
        raise SkillFileRejected(f"examples.json 不是合法 JSON：{exc.msg}") from exc


def _issue(code: str, config_path: str, reason: str, fix_hint: str,
           node_id: str | None = None) -> dict:
    return {"code": code, "node_id": node_id, "config_path": config_path,
            "reason": reason, "fix_hint": fix_hint}


def collect_file_set_issues(files: object, *, run_graph_checks: bool = True) -> list[dict]:
    """逐项收集文件集与流程图校验问题（保存路径与独立校验的同一事实源）。

    返回 issue 列表（结构与统一校验器 ValidationIssue.as_dict 一致：
    code/node_id/config_path/reason/fix_hint），空列表 = 可通过保存校验。
    纯函数，不触库。run_graph_checks=False 时跳过流程图校验（草稿/导入场景）。
    validate_file_set 有问题即整体拒绝并携带同一列表——页面错误信封、模型
    工具回填与独立校验因此逐项等价（R3.2）。
    """
    issues: list[dict] = []
    if not isinstance(files, Mapping):
        return [_issue("file_set_invalid", "$files", "文件集必须是 路径 -> 内容 的映射",
                       "传入 JSON 对象：键为文件路径，值为文件内容字符串")]

    normalized: dict[str, str] = {}
    for raw_path, raw_content in files.items():
        try:
            path = check_path(raw_path)
            if path in normalized:
                raise SkillFileRejected(f"文件路径重复：{path}")
            normalized[path] = _check_content(path, raw_content)
        except SkillFileRejected as exc:
            issues.append(_issue(
                "file_rejected", str(raw_path), str(exc),
                "路径必须在文件白名单内（SKILL.md/workflow.json/examples.json/"
                "references/ 下文本文件）且内容为文本、不超单文件大小上限"))

    for required in ("SKILL.md", "workflow.json"):
        if required not in normalized:
            issues.append(_issue("missing_required_file", required,
                                 f"缺少必选文件 {required}",
                                 "技能包必须包含 SKILL.md 与 workflow.json"))
    if "SKILL.md" in normalized and not normalized["SKILL.md"].strip():
        issues.append(_issue("blank_skill_md", "SKILL.md", "SKILL.md 不能是空白内容",
                             "写入技能用途、输入与输出说明"))

    references = [p for p in normalized if p.startswith("references/")]
    if len(references) > MAX_REFERENCE_FILES:
        issues.append(_issue(
            "reference_limit", "references/",
            f"references 文件数量超过上限（{MAX_REFERENCE_FILES}）",
            "删除多余参考文件"))
    if len(normalized) > MAX_TOTAL_FILES:
        issues.append(_issue(
            "file_count_limit", "$files",
            f"文件总数超过上限（{MAX_TOTAL_FILES}）", "删除多余文件"))
    total = sum(len(c.encode("utf-8")) for c in normalized.values())
    if total > MAX_TOTAL_BYTES:
        issues.append(_issue(
            "total_size_limit", "$files",
            f"包总大小超过上限（{MAX_TOTAL_BYTES} 字节）", "缩减文件内容"))

    if "examples.json" in normalized:
        try:
            _check_examples(normalized["examples.json"])
        except SkillFileRejected as exc:
            issues.append(_issue("invalid_examples", "examples.json", str(exc),
                                 "examples.json 必须是合法 JSON"))

    if "workflow.json" in normalized:
        content = normalized["workflow.json"]
        try:
            workflow = json.loads(content)
            _parse_workflow(content)
        except json.JSONDecodeError as exc:
            # 与 _parse_workflow 的拒绝文案同口径（保存消息与独立校验一致）
            issues.append(_issue(
                "invalid_workflow_json", "workflow.json",
                f"workflow.json 不是合法 JSON：{exc.msg}",
                "workflow.json 必须是含字符串 schema_version 与合法 id 的 JSON 对象"))
        except SkillFileRejected as exc:
            issues.append(_issue(
                "invalid_workflow_json", "workflow.json", str(exc),
                "workflow.json 必须是含字符串 schema_version 与合法 id 的 JSON 对象"))
        else:
            if run_graph_checks:
                for i in validate_workflow(
                        workflow, tool_contracts=skill_contracts.tool_contracts()):
                    issues.append(i.as_dict())
    return issues


def validate_file_set(files: Mapping[str, str], *, run_graph_checks: bool = True) -> FileSetInfo:
    """文件集校验：与独立校验同一收集器，全部结构化问题随拒绝上行。

    collect_file_set_issues 收集路径白名单、必选文件、数量/大小限制、
    workflow 结构与（run_graph_checks=True 时）真实工具契约的统一流程校验
    问题；有问题即整体拒绝（调用方事务回滚，草稿不变），issues 数组与独立
    校验 validate_files_structured 逐项等价（R3.2，问题码/路径/原因/提示）。
    无问题时再规范化构建 FileSetInfo（第二遍不会再触发拒绝）。
    """
    issues = collect_file_set_issues(files, run_graph_checks=run_graph_checks)
    if issues:
        detail = "；".join(
            f"{i['code']}@{i['config_path'] or '$'}：{i['reason']}"
            + (f"（节点 {i['node_id']}）" if i["node_id"] else "")
            for i in issues[:10])
        raise SkillFileRejected(f"文件集未通过程序校验：{detail}", issues=issues)

    normalized: dict[str, str] = {}
    for raw_path, raw_content in files.items():
        path = check_path(raw_path)
        if path in normalized:
            raise SkillFileRejected(f"文件路径重复：{path}")
        normalized[path] = _check_content(path, raw_content)

    for required in ("SKILL.md", "workflow.json"):
        if required not in normalized:
            raise SkillFileRejected(f"缺少必选文件 {required}")
    if not normalized["SKILL.md"].strip():
        raise SkillFileRejected("SKILL.md 不能是空白内容")

    references = [p for p in normalized if p.startswith("references/")]
    if len(references) > MAX_REFERENCE_FILES:
        raise SkillFileRejected(f"references 文件数量超过上限（{MAX_REFERENCE_FILES}）")
    if len(normalized) > MAX_TOTAL_FILES:
        raise SkillFileRejected(f"文件总数超过上限（{MAX_TOTAL_FILES}）")
    total = sum(len(c.encode("utf-8")) for c in normalized.values())
    if total > MAX_TOTAL_BYTES:
        raise SkillFileRejected(f"包总大小超过上限（{MAX_TOTAL_BYTES} 字节）")

    if "examples.json" in normalized:
        _check_examples(normalized["examples.json"])
    protocol_version, workflow_id = _parse_workflow(normalized["workflow.json"])

    digest = hashlib.sha256()
    for path in sorted(normalized):
        digest.update(path.encode("utf-8"))
        digest.update(b"\x00")
        digest.update(hashlib.sha256(normalized[path].encode("utf-8")).digest())
    return FileSetInfo(files=normalized, protocol_version=protocol_version,
                       workflow_id=workflow_id, content_hash=digest.hexdigest(),
                       total_bytes=total)


# ---------------------------------------------------------------- 写入（不可变修订）


def _next_revision_no(session: Session, skill_id: str) -> int:
    current = session.execute(
        select(func.max(models.SkillRevision.revision_no))
        .where(models.SkillRevision.skill_id == skill_id)).scalar_one()
    return (current or 0) + 1


def _insert_revision(
    session: Session, skill: models.Skill, info: FileSetInfo, *,
    created_by: str, display_version: str | None,
) -> models.SkillRevision:
    revision = models.SkillRevision(
        id=uuid.uuid4().hex, skill_id=skill.id,
        revision_no=_next_revision_no(session, skill.id),
        protocol_version=info.protocol_version, workflow_id=info.workflow_id,
        display_version=display_version, content_hash=info.content_hash,
        file_count=len(info.files), total_bytes=info.total_bytes,
        created_by=created_by)
    session.add(revision)
    session.flush()
    session.add_all(
        models.SkillFile(revision_id=revision.id, path=path, content=content,
                         bytes=len(content.encode("utf-8")))
        for path, content in info.files.items())
    skill.current_revision_id = revision.id
    session.flush()
    return revision


def create_skill(
    session: Session, *, owner_user_id: str, name: str, files: Mapping[str, str],
    display_version: str | None = None,
    source_repository_version_id: str | None = None,
    run_graph_checks: bool = True,
) -> tuple[models.Skill, models.SkillRevision]:
    """创建个人技能并保存首个不可变修订；展示名同一所有者内唯一。"""
    name = name.strip() if isinstance(name, str) else ""
    if not name or len(name) > 200:
        raise SkillFileRejected("技能名称必须是 1~200 个字符")
    exists = session.execute(
        select(models.Skill.id).where(
            models.Skill.owner_user_id == owner_user_id,
            models.Skill.name == name)).scalar_one_or_none()
    if exists is not None:
        raise ConflictError("同名技能已存在")
    info = validate_file_set(files, run_graph_checks=run_graph_checks)
    skill = models.Skill(
        id=uuid.uuid4().hex, owner_user_id=owner_user_id, name=name,
        status="enabled", source_repository_version_id=source_repository_version_id)
    session.add(skill)
    session.flush()
    revision = _insert_revision(
        session, skill, info, created_by=owner_user_id,
        display_version=display_version)
    return skill, revision


def save_revision(
    session: Session, *, actor_user_id: str, skill_id: str,
    files: Mapping[str, str], display_version: str | None = None,
    run_graph_checks: bool = True,
) -> models.SkillRevision:
    """在技能行锁内保存新的不可变修订并移动当前指针（原子）。"""
    skill = _get_skill(session, skill_id, for_update=True)
    ensure_owned(owner_user_id=skill.owner_user_id, actor_user_id=actor_user_id,
                 what="技能", exc_factory=PermissionDeniedError)
    info = validate_file_set(files, run_graph_checks=run_graph_checks)
    return _insert_revision(
        session, skill, info, created_by=actor_user_id,
        display_version=display_version)


# ---------------------------------------------------------------- 读取（归属 + 摘要先行）


def _get_skill(session: Session, skill_id: str, *, for_update: bool = False) -> models.Skill:
    stmt = select(models.Skill).where(models.Skill.id == skill_id)
    if for_update:
        stmt = stmt.with_for_update()
    skill = session.execute(stmt).scalar_one_or_none()
    if skill is None:
        raise NotFoundError("技能不存在")
    return skill


def get_owned_skill(
    session: Session, *, actor_user_id: str, skill_id: str,
) -> models.Skill:
    """归属校验后的技能行（读取/启停/修订共用入口）。"""
    skill = _get_skill(session, skill_id)
    ensure_owned(owner_user_id=skill.owner_user_id, actor_user_id=actor_user_id,
                 what="技能", exc_factory=PermissionDeniedError)
    return skill


def _get_revision(
    session: Session, skill: models.Skill, revision_id: str | None,
) -> models.SkillRevision:
    if revision_id is None:
        target_id = skill.current_revision_id
        if target_id is None:
            raise NotFoundError("技能尚无修订")
        revision = session.get(models.SkillRevision, target_id)
    else:
        revision = session.execute(
            select(models.SkillRevision)
            .where(models.SkillRevision.id == revision_id,
                   models.SkillRevision.skill_id == skill.id)
        ).scalar_one_or_none()
    if revision is None:
        raise NotFoundError("技能修订不存在")
    return revision


def skill_summary(
    session: Session, *, actor_user_id: str, skill_id: str,
    revision_id: str | None = None,
) -> dict:
    """先摘要：技能与修订元数据 + 文件清单（路径与大小），不含文件内容。"""
    skill = get_owned_skill(session, actor_user_id=actor_user_id, skill_id=skill_id)
    revision = _get_revision(session, skill, revision_id)
    file_rows = session.execute(
        select(models.SkillFile.path, models.SkillFile.bytes)
        .where(models.SkillFile.revision_id == revision.id)
        .order_by(models.SkillFile.path)).all()
    return {
        "skill_id": skill.id,
        "name": skill.name,
        "status": skill.status,
        "has_draft": bool(skill.draft_files),
        "revision_id": revision.id,
        "revision_no": revision.revision_no,
        "protocol_version": revision.protocol_version,
        "workflow_id": revision.workflow_id,
        "display_version": revision.display_version,
        "content_hash": revision.content_hash,
        "total_bytes": revision.total_bytes,
        "created_at": revision.created_at.isoformat(),
        "files": [{"path": path, "bytes": size} for path, size in file_rows],
    }


def read_file(
    session: Session, *, actor_user_id: str, skill_id: str, path: str,
    revision_id: str | None = None,
) -> str:
    """按归属读取单个包文件；说明先读，references 按需（调用方决定顺序）。

    白名单外路径与不存在路径同样返回"不存在"，不提供路径探测通道。
    """
    skill = get_owned_skill(session, actor_user_id=actor_user_id, skill_id=skill_id)
    revision = _get_revision(session, skill, revision_id)
    try:
        normalized = check_path(path)
    except SkillFileRejected:
        raise NotFoundError("文件不存在") from None
    row = session.execute(
        select(models.SkillFile.content)
        .where(models.SkillFile.revision_id == revision.id,
               models.SkillFile.path == normalized)).scalar_one_or_none()
    if row is None:
        raise NotFoundError("文件不存在")
    return row


def read_workflow(
    session: Session, *, actor_user_id: str, skill_id: str,
    revision_id: str | None = None,
) -> dict:
    """读取并解析 workflow.json（保存时已校验，这里直接返回对象）。"""
    content = read_file(session, actor_user_id=actor_user_id, skill_id=skill_id,
                        path="workflow.json", revision_id=revision_id)
    return json.loads(content)
