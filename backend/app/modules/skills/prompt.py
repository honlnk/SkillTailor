"""技能提示段：向对话 Agent 暴露技能信息。

- skills_prompt（P06-10）：该用户可调用的技能列表（run_workflow 发起集合），
  只列 enabled 且已有当前修订的技能，描述取 SKILL.md 首个非空行；列表为空
  返回空串（不注入空段落）；
- authoring_prompt（P07-02）：技能制作段——制作循环纪律、文件规范与次数
  上限（数值运行时取自 storage/skill_tools 常量，单一事实来源）；
- repository_prompt（P08-10）：共享仓库段——三工具使用边界与共享意图纪律。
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


def repository_prompt() -> str:
    """共享仓库段（P08-10）：三工具的使用边界与共享意图纪律。

    只描述规范，不含用户业务数据；安装/升级/上传的具体语义在工具描述里，
    这里只放跨工具的纪律（先兼容检查、共享意图必须来自用户）。
    """
    return """

## 共享技能仓库（browse_skill_repository / install_skill / upload_skill 工具）
- 用户想找现成技能时先用 browse_skill_repository 的 search；向用户介绍技能时
  以 skill_detail/version_detail 的真实结果为准，不要编造内容或版本；
- 安装或升级前先用 compatibility 检查（以当前工具契约重校验）；安装/升级的
  结果与错误如实转述（如「已安装其它版本，需用升级切换」），不假装成功；
- upload_skill 只在用户明确提出「共享/上传到仓库」时调用，且必须显式传
  confirm_share=true 并绑定明确选定的修订（revision_id）与共享版本号——
  保存、试运行、修改技能都不等于共享意图；缺少明确意图时先向用户确认。"""


def authoring_example() -> dict:
    """制作提示内嵌的完整样例（P07 验收发现：真实模型无法仅凭要点描述写出
    schema 合法的 workflow.json，五轮校验全败）。

    结构必须与 workflow.schema.json 完全一致（有回归测试锁定）；业务内容
    （资源/字段/问题）按需求替换。
    """
    return {
        "schema_version": "1.0",
        "id": "order-query-example",
        "inputs_schema": {
            "type": "object",
            "properties": {"order_id": {"type": "integer", "minimum": 1}},
            "required": ["order_id"],
            "additionalProperties": False,
        },
        "dependencies": [
            {"tool": "query_database", "contract_version": "1"},
        ],
        "entry": "lookup",
        "nodes": [
            {"id": "lookup", "type": "tool", "tool": "query_database",
             "arguments": {
                 "datasource": "demo-business", "resource": "orders",
                 "filters": [{"field": "id", "op": "eq",
                              "value": {"ref": "inputs#/order_id"}}],
                 "fields": ["id", "customer_id", "order_date"], "limit": 1},
             "next": "check"},
            {"id": "check", "type": "condition",
             "test": {"op": "exists",
                      "value": {"ref": "steps.lookup#/data/0"}},
             "true": "ask", "false": "missing"},
            {"id": "ask", "type": "ask_user", "kind": "selection",
             "question": "需要订单明细还是摘要？",
             "response_schema": {"type": "string",
                                 "enum": ["details", "summary"]},
             "options": [{"value": "details", "label": "明细"},
                         {"value": "summary", "label": "摘要"}],
             "routes": {"details": "details", "summary": "summary"}},
            {"id": "missing", "type": "output",
             "value": {"mode": "not_found",
                       "order_id": {"ref": "inputs#/order_id"}}},
            {"id": "details", "type": "tool", "tool": "query_database",
             "arguments": {
                 "datasource": "demo-business", "resource": "order_details",
                 "filters": [{"field": "order_id", "op": "eq",
                              "value": {"ref": "steps.lookup#/data/0/id"}}],
                 "fields": ["product_id", "quantity"], "limit": 100},
             "next": "out-details"},
            {"id": "out-details", "type": "output",
             "value": {"mode": "details",
                       "order_id": {"ref": "steps.lookup#/data/0/id"},
                       "rows": {"ref": "steps.details#/data"}}},
            {"id": "summary", "type": "output",
             "value": {"mode": "summary",
                       "order": {"ref": "steps.lookup#/data/0"}}},
        ],
    }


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

    import json as _json
    example_text = _json.dumps(authoring_example(), ensure_ascii=False, indent=1)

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

workflow.json 结构必须严格符合协议（多余字段/缺字段都会被拒）。以下完整样例
覆盖四类节点与全部必填字段，结构照此写，业务内容（资源/字段/问题/分支条件）
按用户需求替换；query_database 的参数以系统说明的资源目录为准：

```json
{example_text}
```

要点补充：
- dependencies 每项必含 tool 与 contract_version（当前 "1"），依赖里没声明的
  工具不能出现在节点里；业务工具仅 query_database；
- ask_user 按 kind 定形：information 必填 next；selection 必填 options+routes；
  confirmation 必填 action+on_accept（可加 on_reject）；
- condition 的 test 支持 {{"op","left","right"}}（eq/ne/gt/gte/lt/lte/in）、
  {{"op":"exists","value"}}、{{"op":"all"/"any","conditions":[…]}} 三形；
- 引用语法：{{"ref": "inputs#/字段名"}} 取输入、{{"ref": "steps.节点id#/路径"}}
  取上游节点结果；分支汇合须满足跨分支引用约束（校验器把关）；
- 流程必须是可终止的有限图：入口到每个输出节点可达，无循环。"""
