# Codex 用量归一化与费用计算任务

日期：2026-11-01

工作目录：`C:/Users/Administrator/.codex/worktrees/usage-billing/Work1`

分支：`codex/usage-billing`

这是独立于流程校验器的第二项并行开发任务。工程基础已提交，可立即开始；不需要等待 DB2Rest、认证、模型连接或流程校验分支合入。任务分工已写入主线开发计划第 1.6 节。

## 可直接复制到新会话的指令

```text
/goal 完成 Agent 平台 P04-06 及 P04-07 纯规则部分的用量归一化与费用计算内核，测试后提交至 codex/usage-billing，供 zcode 主线集成。

一、工作目录与状态

所有命令和修改明确在以下目录执行：
C:\Users\Administrator\.codex\worktrees\usage-billing\Work1

分支：codex/usage-billing。先检查 git status、分支和提交历史，不重建已有 worktree，不丢弃任何现有改动。

先读取：
- docs/development-plan.md 第 1.4、1.5、1.6 节和 P04
- docs/PRD.md 的 Token 用量与费用要求
- docs/architecture.md 的模型调用与费用、数据模型与版本
- docs/tasks/usage-billing-goal.md

zcode 正在 C:\Users\Administrator\Desktop\Work1 的 main 开发主线。不要修改、提交或运行其工作目录，不读取 .env、Provider 或其他凭据。另一个 codex/workflow-validation 分支负责流程校验，不改它的模块或交接文档。本任务不调用真实模型，也不需要 API Key。

二、范围与文件

只实现纯用量和计价内核：
- backend/app/modules/models/usage_billing/
- backend/tests/usage_billing/
- docs/contracts/usage-billing.md
- docs/usage-billing-handoff.md

尽量使用标准库 Decimal、dataclasses 等。若确需依赖，先说明必要性并在模块内列出，不擅自修改根依赖、锁文件或其他模块。

不实现数据库模型/迁移、认证、Provider 保存/切换、模型网络请求、流式传输、后台页面、真实调用落库、重试调度、数据库去重或 Token 硬配额。

三、明确输入输出契约

先定义并记录不可变或防止外部修改的数据结构和接口：
1. 归一化供应商 usage：输入原始 usage、明确协议类型和调用方提供的最终 usage 完整性信息；输出普通输入、输出、总量、可用缓存分类、完整性、问题码及来源。
2. 价格快照：包含快照 ID、币种、计价单位、普通输入/输出单价、可选缓存命中/未命中价格，保留精确十进制数。
3. 费用结果：明确区分最终可确定金额、已知部分金额与待确定状态，说明缺失信息，关联所使用的价格快照。
4. 汇总：按币种分别汇总，保留不完整条目和已知部分，不能把不同币种相加，也不能把未知项隐藏在确定总额中。

接口命名自行选择，保持简单、可测试、可被统一模型入口调用。不得读取“当前 Provider/当前价格”等全局可变状态。

四、usage 规则

优先支持 DeepSeek 返回的 usage 结构，并明确支持的兼容字段范围；不得泛称所有 Provider 均兼容。核对官方文档和本地约定，把字段映射写入契约：
https://api-docs.deepseek.com/api/create-chat-completion/

已核对的主要字段包括 prompt_tokens、completion_tokens、total_tokens、prompt_cache_hit_tokens、prompt_cache_miss_tokens、prompt_tokens_details.cached_tokens，以及可选 completion_tokens_details.reasoning_tokens。执行时仍需核对具体含义；不得把缓存别名或已包含在总量中的细分项重复相加。

必须处理：
- 普通输入、输出和总量的关系；只有在协议明确且相关字段可靠时才推导缺失总量，并记录来源。
- 缓存命中与未命中分类及其与总输入的关系。两个缓存别名同时出现时一致去重、冲突报错或标为不完整，不能任意取一个。
- 缺字段、null、缺失 usage、流式提前断开、取消、超时，以及 usage 虽有部分数字但未获最终统计的情况。
- Token 必须为非负整数；拒绝负数、布尔值、字符串、小数、NaN、无穷及其他非法结构，不静默转换为零。
- 不从空回答或请求失败推断零 Token；不按消息长度估算并冒充实际 usage。
- 不解析文本/推理内容计费，不存储聊天内容和密钥。

五、计价规则

- 使用 Decimal 或精确整数单位，不用二进制浮点金额。对外金额以十进制字符串等无损方式序列化。
- 标准计价为输入量乘输入价、输出量乘输出价，再按明确计价单位换算。
- 分项计价时缓存命中/未命中共同覆盖总输入，不能再把总输入算一次。无完整分类时不能虚构分类或全部按便宜价格计算。
- 缺少缓存分类时，只有价格快照明确声明采用普通输入统一价，才可按该规则计价；分类计价所需信息不足时返回待确定或已知部分，不静默选择回退价格。
- 缺 usage、缺所需价格、非最终统计、字段不一致时，不形成确定零或伪造最终费用；明确已知部分与最终金额的区别。
- 合法的零价格或完整的零 Token 可以得到确定零，必须与缺失数据区分。
- 校验非法价格、负数、NaN、无穷、无效计价单位和币种；单价和单位采用明确、可复现的规则。
- 固定 Decimal 精度和舍入策略，验证不受调用方全局 decimal context 改动影响；避免按分项提前舍入造成累计误差，不能把很小的非零金额舍成业务上的确定零。
- 函数使用传入的调用时价格快照；后续价格变化不修改旧结果或旧快照。
- 汇总不混合币种。不得把不同实际请求只因任务 ID 相同而合并计一次；唯一请求、去重和重试归属是主线持久化职责，不要用内存集合假装数据库幂等。

测试价格全部是明确标注的合成值，不查询或硬编码供应商实时价格。

六、验收与测试

编写有意义的正反例：普通与缓存计价、缓存字段别名冲突、分类与总量不一致、缺失和非最终 usage、部分已知费用、真实零、零价格、缺价格、负数/布尔/字符串/非有限值、任意计价单位、微小金额、Decimal 上下文隔离、历史快照不可变、多币种及不完整汇总。

用少量可以手算的固定案例证明公式；另覆盖关键性质，例如相同输入确定性、输入不被修改、缓存分项不重复累计。不要只照着实现复制计算公式作为测试断言，不为凑测试数量写重复用例。

在当前 worktree 创建或使用独立虚拟环境，测试明确限定 backend/tests/usage_billing；不得混跑主线数据库测试。记录实际命令、通过数、失败和跳过项。没有真实模型或数据库验收时如实说明，不能把纯模块完成写成 P04 整体完成。

七、提交与交接

作者统一 honlnk <codex@localhost>，通过 git config --worktree 配置并核对 git var GIT_AUTHOR_IDENT，不改 zcode 的邮箱或全局配置。

只暂存本任务文件，运行相关检查后提交到 codex/usage-billing，建议：
feat(P04): 实现用量归一化与费用计算内核

docs/usage-billing-handoff.md 写明接口示例、字段与计价规则、文件/依赖、测试命令与实测结果、限制、基线和相关提交，以及主线如何调用并持久化最终/不完整结果。

不自动合并 main，不改共享阶段清单。此协调聊天负责选择安全窗口统一审查合并。不要把文件已经存在或测试输出绿色当作完成；核对完整范围后再报告提交哈希、验证结果和集成方式。

持续完成实现、审查、测试、修复、文档和提交，不只停在计划。有真实阻塞时给出明确证据并完成不依赖它的部分。
```

## 范围依据

计价与完整性规则来自项目 [PRD](../PRD.md) 和 [架构设计](../architecture.md)。供应商字段参考 [DeepSeek Chat Completions API](https://api-docs.deepseek.com/api/create-chat-completion/)，查阅于 2026-11-01。所有价格与金额案例由实现者使用合成数据构造。
