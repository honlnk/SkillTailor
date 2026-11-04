"""技能提示段（P06-10）：向对话 Agent 暴露该用户可调用的技能列表。

只列出 enabled 且已有当前修订的技能（可被 run_workflow 发起的集合），
描述取 SKILL.md 首个非空行；列表为空时返回空串（不注入空段落）。
提示只含技能 ID/名称/描述，不含文件内容或用户业务数据。
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.skills.models import Skill, SkillFile

MAX_SKILLS = 50
MAX_DESCRIPTION = 120


def _first_meaningful_line(text: str) -> str:
    for line in text.splitlines():
        stripped = line.strip().lstrip("#").strip()
        if stripped:
            return stripped[:MAX_DESCRIPTION]
    return ""


def skills_prompt(session: Session, *, owner_user_id: str) -> str:
    """生成 system prompt 的技能段；无可用技能返回空串。"""
    rows = session.execute(
        select(Skill)
        .where(Skill.owner_user_id == owner_user_id,
               Skill.status == "enabled",
               Skill.current_revision_id.is_not(None))
        .order_by(Skill.name)
        .limit(MAX_SKILLS + 1)
    ).scalars().all()
    if not rows:
        return ""

    revision_ids = [s.current_revision_id for s in rows]
    docs: dict[str, str] = {}
    for file in session.execute(
            select(SkillFile).where(
                SkillFile.revision_id.in_(revision_ids),
                SkillFile.path == "SKILL.md")).scalars():
        docs[file.revision_id] = file.content

    lines = []
    for skill in rows[:MAX_SKILLS]:
        description = _first_meaningful_line(docs.get(skill.current_revision_id, ""))
        lines.append(f"- id: {skill.id} | 名称: {skill.name}"
                     + (f" | 说明: {description}" if description else ""))
    if len(rows) > MAX_SKILLS:  # 防提示膨胀：超出部分不进入提示
        lines.append(f"（另有 {len(rows) - MAX_SKILLS} 个技能未列出）")

    return (
        "\n\n## 可用技能（run_workflow 工具）\n"
        "以下技能可通过 run_workflow 工具发起，参数 skill_id 用下方 id，"
        "inputs 按技能说明提供；子技能运行会暂停本对话直到其结束，"
        "结果以 {child_run_id, status, output|error} 回填：\n"
        + "\n".join(lines))
