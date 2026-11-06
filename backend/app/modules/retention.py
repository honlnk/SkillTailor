"""P10-08 保留与清理策略。

两件事，分开执行、各自可干跑：

1. `prune_run_events`：删除终态运行（succeeded/failed/cancelled）超过事件
   窗口（EVENT_RETENTION_DAYS，默认 30 天）的事件行。进行中/等待中的运行
   一律跳过——它们的流仍需从事件表补发。运行行本身、步骤、问题、消息与
   计费记录不删：账目与历史结论必须留存。
2. `prune_skill_revisions`：每个技能只保留最近 N 个修订（RETENTION_KEEP_
   REVISIONS，默认 20），更旧的删除。**引用保护**：仍被运行
   （runs.skill_revision_id）、当前指针（skills.current_revision_id）、
   共享版本来源（repository_versions.source_revision_id）或安装记录指向的
   修订永不删除——这是 P10-08 计划要求的「清理策略不删除仍被运行引用的修订」。
   被保护的旧修订即使超出保留数也留下，因此实际保留数可能大于 N。

两者都返回明细（考虑过的数量、删除数、被保护而留下的数量），供命令行与
测试断言；默认 dry_run=True，显式传 dry_run=False 才真正删除。
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.infrastructure.limits import load_limits
from app.modules.repository.models import RepositoryVersion
from app.modules.runtime_models import Run, RunEvent
from app.modules.skills import models as skill_models

TERMINAL_STATUSES = ("succeeded", "failed", "cancelled")


@dataclass
class PruneReport:
    """一次清理的结果；dry_run 时 deleted 恒为 0。"""

    kind: str
    dry_run: bool
    considered: int = 0
    deleted: int = 0
    protected: int = 0
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "kind": self.kind,
            "dry_run": self.dry_run,
            "considered": self.considered,
            "deleted": self.deleted,
            "protected": self.protected,
            "notes": self.notes,
        }


def _cutoff(days: int) -> dt.datetime:
    return dt.datetime.utcnow() - dt.timedelta(days=days)


# ---------------------------------------------------------------- 事件窗口


def prune_run_events(session: Session, *, dry_run: bool = True,
                     retention_days: int | None = None) -> PruneReport:
    """删除终态运行超过窗口的事件；进行中运行的事件一律保留。"""
    days = retention_days if retention_days is not None else load_limits()[0].event.retention_days
    cutoff = _cutoff(days)
    report = PruneReport(kind="run_events", dry_run=dry_run,
                         notes=[f"窗口 {days} 天，截止 {cutoff.isoformat(timespec='seconds')}"])

    # 只考虑终态且已结束的运行；进行中/等待中的事件流仍需补发。
    finished_ids = select(Run.id).where(
        Run.status.in_(TERMINAL_STATUSES),
        Run.finished_at.is_not(None),
        Run.finished_at < cutoff,
    )
    # 运行行可能已被外部删除（run_id 可空），这类事件同样超出窗口即可清理。
    target = (
        RunEvent.occurred_at < cutoff,
    )

    candidates = select(func.count()).select_from(RunEvent).where(*target)
    report.considered = int(session.scalar(candidates) or 0)

    if report.considered == 0:
        return report

    deletable = delete(RunEvent).where(
        *target,
        (RunEvent.run_id.is_(None)) | (RunEvent.run_id.in_(finished_ids)),
    )
    if dry_run:
        # 干跑也要给出可删数量，用 count 复现同一条件
        count_stmt = select(func.count()).select_from(RunEvent).where(
            *target,
            (RunEvent.run_id.is_(None)) | (RunEvent.run_id.in_(finished_ids)),
        )
        report.deleted = 0
        report.protected = report.considered - int(session.scalar(count_stmt) or 0)
        return report

    result = session.execute(deletable)
    report.deleted = int(result.rowcount or 0)
    report.protected = report.considered - report.deleted
    return report


# ---------------------------------------------------------------- 修订保留


def _referenced_revision_ids(session: Session) -> set[str]:
    """仍被运行、当前指针或共享版本来源引用的修订 ID。

    安装记录不直接引用个人修订（它指向共享版本），因此不在此列；共享版本
    的来源修订经 repository_versions.source_revision_id 覆盖。
    """
    referenced: set[str] = set()
    queries = (
        select(Run.skill_revision_id).where(Run.skill_revision_id.is_not(None)),
        select(skill_models.Skill.current_revision_id).where(
            skill_models.Skill.current_revision_id.is_not(None)),
        select(RepositoryVersion.source_revision_id).where(
            RepositoryVersion.source_revision_id.is_not(None)),
    )
    for stmt in queries:
        referenced.update(str(row[0]) for row in session.execute(stmt) if row[0])
    return referenced


def prune_skill_revisions(session: Session, *, dry_run: bool = True,
                          keep: int | None = None) -> PruneReport:
    """每技能保留最近 N 个修订；被引用的修订永不删除。

    实际保留数可能大于 N——多出来的就是被保护的历史修订，报告里计入
    protected，便于核对策略确实生效。
    """
    keep_n = keep if keep is not None else load_limits()[0].retention_keep_revisions
    report = PruneReport(kind="skill_revisions", dry_run=dry_run,
                         notes=[f"每技能保留最近 {keep_n} 个修订；被引用的修订受保护"])

    referenced = _referenced_revision_ids(session)

    skill_ids = [str(row[0]) for row in session.execute(select(skill_models.Skill.id))]
    to_delete: list[str] = []
    for skill_id in skill_ids:
        rows = list(session.execute(
            select(skill_models.SkillRevision.id)
            .where(skill_models.SkillRevision.skill_id == skill_id)
            .order_by(skill_models.SkillRevision.revision_no.desc())
        ))
        revision_ids = [str(row[0]) for row in rows]
        report.considered += len(revision_ids)
        for revision_id in revision_ids[keep_n:]:
            if revision_id in referenced:
                report.protected += 1
            else:
                to_delete.append(revision_id)

    if dry_run or not to_delete:
        return report

    # 文件行随修订级联（skill_files.revision_id ON DELETE CASCADE）。
    session.execute(delete(skill_models.SkillRevision).where(
        skill_models.SkillRevision.id.in_(to_delete)))
    report.deleted = len(to_delete)
    return report


# ---------------------------------------------------------------- 组合入口


def run_retention(session: Session | None = None, *, dry_run: bool = True) -> dict:
    """执行两段清理并汇总；供命令行与测试共用。"""
    from app.infrastructure.db import session_scope

    if session is not None:
        return {
            "events": prune_run_events(session, dry_run=dry_run).as_dict(),
            "revisions": prune_skill_revisions(session, dry_run=dry_run).as_dict(),
        }

    with session_scope() as owned:
        return {
            "events": prune_run_events(owned, dry_run=dry_run).as_dict(),
            "revisions": prune_skill_revisions(owned, dry_run=dry_run).as_dict(),
        }
