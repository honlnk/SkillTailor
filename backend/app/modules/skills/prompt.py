"""技能提示段：向对话 Agent 暴露技能信息。

- skills_prompt（P06-10）：该用户可调用的技能列表（run_workflow 发起集合），
  只列 enabled 且已有当前修订的技能，描述取 SKILL.md 首个非空行；列表为空
  返回空串（不注入空段落）；
- authoring_prompt（P07-02）：技能制作段——制作循环纪律、文件规范与次数
  上限（数值运行时取自 storage/skill_tools 常量，单一事实来源）。
提示只含目录/规范性内容，不含用户业务数据。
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


def authoring_prompt() -> str:
    """技能制作段（P07-02）：制作循环纪律、文件规范与次数上限。

    数值取自 storage/skill_tools 的同一常量（运行时插值，不复制字面量，
    避免上限漂移）。只描述规范与纪律，不含任何用户业务数据。
    """
    from app.modules.agent.skill_tools import (
        MAX_SUBMISSIONS_PER_RUN,
        MAX_VALIDATIONS_PER_RUN,
    )
    from app.modules.skills import storage

    return f"""

## 制作技能（manage_workflows / validate_workflow 工具）
用户想创建或修改技能时，按「起草 → 校验 → 修正 → 保存」循环执行：
1. 按需求起草文件集（不足的需求信息用 ask_user 向用户追问，不要假设）；
2. validate_workflow 校验文件集——返回的 issues 含 code/config_path/reason/
   fix_hint，逐项按 fix_hint 修正文件后重新校验，直到 valid 为 true；
3. 新技能用 manage_workflows 的 create（create 自带同一校验，必须先校验通过
   再创建）；修改已有技能用 save_draft 存草稿，确认后 save_revision 保存为新
   修订。已保存的修订不可变，修改=存新修订；
4. 每轮校验与修改都占额度：本轮最多 {MAX_VALIDATIONS_PER_RUN} 次校验、
   {MAX_SUBMISSIONS_PER_RUN} 次文件提交（create/save_draft）。收到
   validation_limit_reached / correction_limit_reached 即停止修改，向用户如实
   说明当前未通过的校验问题与已尝试的修正，不要假装成功。

技能包文件规范（超出即被拒绝）：
- 必选 SKILL.md（技能说明：用途/输入/输出）与 workflow.json（流程定义）；
  可选 examples.json 与 references/ 下文本文件；
- 路径必须是白名单内的相对路径；单文件上限 SKILL.md
  {storage.FILE_MAX_BYTES["SKILL.md"] // 1024} KiB、workflow.json
  {storage.FILE_MAX_BYTES["workflow.json"] // 1024} KiB、examples.json 与单篇
  references {storage.REFERENCE_MAX_BYTES // 1024} KiB、全包
  {storage.MAX_TOTAL_BYTES // 1024} KiB；references 最多
  {storage.MAX_REFERENCE_FILES} 个文件、全包最多 {storage.MAX_TOTAL_FILES} 个文件。

workflow.json 要点（以真实工具契约为准，不虚构工具）：
- 顶层：schema_version（"1.0"）、id、inputs_schema（JSON Schema 对象）、
  dependencies、entry、nodes；
- 节点四类：tool（业务工具仅 query_database，参数与系统说明的资源目录一致）、
  condition（true/false 二路）、ask_user（向用户提问，等待答案）、output；
- 引用语法：{{"ref": "inputs#/字段名"}} 取输入、{{"ref": "steps.节点id#/路径"}}
  取上游节点结果；分支汇合须满足跨分支引用约束（校验器把关）；
- 流程必须是可终止的有限图：入口到每个输出节点可达，无循环。"""
