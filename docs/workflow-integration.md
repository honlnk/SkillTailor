# 流程校验模块集成预检

主线检查基线：`bb0e304`。待集成模块：`codex/workflow-validation` 的 `5854f56`。

最新同步：已通过 `a92cfec` 合入主线 `f79aebd`（P04-07 完成记录），在该合并结果上重跑指定校验目录，115 passed in 2.22s，0 skipped。根依赖衔接提交为 `7dc3d83`，无需重复 cherry-pick 原模块。是否已进入主线仍以以下祖先检查为准。

独立集成分支：`codex/integrate-workflow`，目录 `C:/Users/Administrator/.codex/worktrees/integrate-workflow/Work1`。

模块已在该独立集成分支合并，保留原提交历史，并将 `jsonschema==4.25.1` 纳入 `backend/requirements.txt`，避免按主线依赖安装后缺少校验器运行依赖。没有修改业务执行、数据库模型、迁移或另一开发会话的目录。

本记录创建时尚未推进 `main`：zcode 在 P04-05 完成提交后继续修改连接测试模块，主线并非持续干净的交接窗口。主线是否已合入，应以 `git merge-base --is-ancestor 5854f56 main` 和提交历史为准。

## 已执行检查

2026-11-02，在独立集成目录调用既有校验测试环境：

```powershell
C:/Users/Administrator/.codex/worktrees/workflow-validation/Work1/backend/.venv/Scripts/python.exe -m pytest -c backend/tests/workflow_validation/pytest.ini backend/tests/workflow_validation -q
```

结果：115 passed in 2.04s，0 skipped。架构原样订单查询流程、结构和图、分支引用、条件、交互路由、绑定及异常输入均在该模块测试范围内。另对集成目录 105 个 Python 源文件执行 `ast.parse`，全部通过；没有执行会修改业务库的全套测试。

## 合入主线的条件与后续

1. 再次核对主线 HEAD、工作区和索引，确认阶段提交后干净、无合并或 rebase 操作；不能覆盖 zcode 的在途文件。
2. 若主线已前进，先在此独立集成分支合入最新主线并检查差异与目标测试；确认依赖和契约不冲突，再将集成分支合入主线。
3. 主线环境安装或核对 `jsonschema==4.25.1` 及其依赖，运行明确限定目录的校验测试和受影响检查；凭据不进入安装命令或报告。
4. 模块的正式接口和执行层责任见 [交接说明](codex-handoff.md)。真实工具 Schema、账号与资源权限、技能保存、LangGraph 执行及父子任务仍需主线接入；本次纯模块检查不代表 P06 整体验收。
5. 通过主线提交历史核对是否已合入，避免按旧交接说明重复 cherry-pick。若需要记录最终合入提交，在后续集成记录中补记，不要求当前提交在自身内容中包含自己的哈希。
