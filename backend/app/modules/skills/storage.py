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


def validate_file_set(files: Mapping[str, str], *, run_graph_checks: bool = True) -> FileSetInfo:
    """文件集校验：路径白名单、必选文件、数量/大小限制与 workflow 结构。

    run_graph_checks=True 时进一步以真实工具契约执行统一流程校验
    （validate_workflow），错误（码/节点/配置路径/原因/提示）随异常 detail
    返回，模型与页面使用相同程序校验结果。
    """
    if not isinstance(files, Mapping):
        raise SkillFileRejected("文件集必须是 路径 -> 内容 的映射")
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

    if run_graph_checks:
        issues = validate_workflow(
            json.loads(normalized["workflow.json"]),
            tool_contracts=skill_contracts.tool_contracts())
        if issues:
            detail = "; ".join(
                f"{i.code}@{i.config_path or '$'}"
                + (f"（节点 {i.node_id}）" if i.node_id else "")
                for i in issues[:10])
            # F5/问题 8：结构化问题数组随异常上行（错误信封与模型工具回填），
            # 与独立校验 validate_files_structured 等价；message 保持原样。
            raise SkillFileRejected(
                f"workflow.json 未通过程序校验：{detail}",
                issues=[i.as_dict() for i in issues])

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
