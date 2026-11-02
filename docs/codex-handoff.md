# P06-01 至 P06-04：Codex 交接

日期：2026-11-01

分支：`codex/workflow-validation`

独立目录：`C:\Users\Administrator\.codex\worktrees\workflow-validation\Work1`

基线：`2e5ea37`（P00 工程及公共契约）、`28bb21a`（接手范围和协作说明，当前分支起点）。本提交自身哈希以 `git log -1` 为准，主线可用 `git log main..codex/workflow-validation --oneline` 查看。

## 完成范围与文件

- `backend/app/modules/runtime/workflow_validation/workflow.schema.json`：workflow 1.0 Draft 2020-12 结构 Schema。
- `backend/app/modules/runtime/workflow_validation/validation.py`、`__init__.py`：纯校验、受限值绑定、条件求值及结构化错误；`requirements.txt` 列出模块依赖。
- `backend/tests/workflow_validation/`：架构原样订单示例、正反例、边界和测试配置。
- `docs/contracts/workflow.md`：与定稿架构一致的唯一协议、Schema 子集、条件/引用/交互语义和限制。

实现 P06-01 至 P06-04 离线模块，未实现数据库、查询工具、技能存储、Worker、执行器、账号权限或端到端集成。共享开发计划中的 P06 尚未整体验收或勾选。

## Python 接口

在 `backend` 可导入路径中使用：

```python
from app.modules.runtime.workflow_validation import (
    BindingError, ToolContract, evaluate_condition, get_workflow_schema,
    resolve_value, validate_inputs, validate_tool_arguments, validate_workflow,
)

# 生产目录应由主线提供；input_schema 和 output_schema 均为受限 JSON Schema。
catalog = {"query_database": ToolContract(
    input_schema=query_input_schema,
    output_schema=query_output_schema,
    contract_version="1",
)}
errors = validate_workflow(workflow, tool_contracts=catalog)
if errors:
    payload = [issue.as_dict() for issue in errors]
    # 返回给调用者，不继续保存或执行此配置。
else:
    input_errors = validate_inputs(workflow, actual_inputs)
    if not input_errors:
        # 以下绑定示例只在执行到对应节点时进行。
        try:
            arguments = resolve_value(node["arguments"], inputs=actual_inputs, steps=completed_steps)
        except BindingError as error:
            # error.code、error.config_path；按运行错误处理，不继续工具调用。
            raise
        argument_errors = validate_tool_arguments("query_database", arguments, tool_contracts=catalog)
        if not argument_errors:
            # 主线还必须检查当前账号、资源、字段和数据范围的有效权限。
            pass
```

`validate_workflow`、`validate_inputs`、`validate_tool_arguments` 返回 `ValidationIssue` 列表（空列表表示相应检查通过），`as_dict()` 提供 `code/node_id/config_path/reason/fix_hint`。`resolve_value` 和 `evaluate_condition(test, inputs=..., steps=...)` 返回新值或抛 `BindingError`（`code`、`config_path`）。`get_workflow_schema()` 返回 Schema 的独立副本。流程、输入、步骤值和工具目录不会被修改。默认内置 query_database 版本 `1` 的基础参数和输出 Schema 供离线测试；显式 `tool_contracts` 完全替换默认目录，包括空目录。服务端必须接入真实注册表，不要以默认目录代替正式查询校验。

## 协议和限制

具体字段、路由、JSON Pointer、literal、类型、错误和 Schema 子集见 [workflow 契约](contracts/workflow.md)。静态验证按图的所有路径判定步骤是否已完成，不按数组顺序判断；不能保证查询返回数据的可选字段或数组下标存在。确认拒绝可显式路由，缺少拒绝分支时由执行层取消；执行层负责绑定动作快照、哈希、答案和取消。模块不联网读取 Schema，不执行 action、工具、流程或任意脚本。配置和每份绑定数据有 1 MiB、深度 64 等限制，错误列表最多 100 项。

工具 Schema 使用受限 JSON Schema 子集。对含动态引用的模板进行保守静态分析，部分约束须等实际绑定后才能判断。静态校验通过不代表参数在运行时有效，更不代表获得授权。执行及恢复前必须重新核对当前账号、资源、字段与数据范围；查询服务负责访问策略与自身完整参数约束。

## 依赖和离线测试

模块级运行依赖为 `jsonschema==4.25.1`，其传递依赖由 pip 安装；合入主线时由 zcode 合并到根依赖及锁文件，核对与主线版本兼容。测试环境实际为独立 `backend/.venv`，`jsonschema 4.25.1`、`pytest 8.4.1`；不复制 `.env` 或 Provider 凭据。可在本 worktree 独立环境安装：

```powershell
backend\.venv\Scripts\python.exe -m pip install -r backend/app/modules/runtime/workflow_validation/requirements.txt
backend\.venv\Scripts\python.exe -m pip install pytest==8.4.1
backend\.venv\Scripts\python.exe -m pytest -c backend/tests/workflow_validation/pytest.ini backend/tests/workflow_validation -q
```

2026-11-01 实际执行最后一条命令：**115 passed in 2.14s**，无跳过。测试覆盖架构原样订单示例、结构/图/依赖/路径、分支合流、条件及短路、交互答案与路由、指针和缺失、不可变性、畸形和超限、受限 Schema、工具参数和脱敏错误。该结果是离线模块检查，不是数据库、真实工具、Worker、授权或完整业务验收。

## zcode 接入步骤

1. 检查主线最新工具和运行时契约后合入或 cherry-pick 此分支提交；统一根依赖、锁文件以及正式 `query_database` 输入/输出 Schema、版本。
2. 页面 API、`validate_workflow` 工具、技能保存入口共用同一校验器和结构化错误；不建立第二套 DSL。按上例接入服务端工具目录。
3. 校验真实运行输入；每次执行节点时使用当前路径已完成的结果绑定参数，再使用当前工具契约校验实际值；失败按绑定或工具错误处理，不能当作空结果。
4. 实现 condition 求值及独立 ask_user 问题、持久化、恢复、确认快照/哈希和拒绝取消；执行前及恢复时检查账号、资源、字段和数据权限。禁止从确认元数据自动派发任意 action。
5. 完成技能存储、执行器和父子任务集成，运行受影响的回归及真实链路验收；只有主线集成验收通过后再更新共享阶段状态。
