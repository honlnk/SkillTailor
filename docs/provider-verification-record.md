# P04-08 Provider 管理页面真实验证记录

> 本记录不含任何 API Key 明文/密文。Key 仅在验证运行时从 zcode Provider 配置注入后端，
> 全程不回显、不入库明文、不进截图与本文档；页面与接口只暴露 SHA-256 指纹。

## 验证时间与环境

- 日期：2026-11-02
- 环境：Windows 本机；后端 `uvicorn app.api_entry:app`（127.0.0.1:8000），管理台 admin-web Vite dev（127.0.0.1:5174，/api 代理至 8000）；MySQL `work1` 库（复用既有数据卷，未清库）。
- 测试配置来源：zcode Provider 配置 `new-provider` 规则（DeepSeek 兼容网关 + `deepseek-v4.1-flash`），运行时读取注入，Key 指纹 `1a9b576f…`（页面显示值，非密钥）。
- 测试身份：临时管理员/临时用户（用户名前缀 `t-p048-page`，页面登录真实走 P03 会话链路），验证后全部删除。

## 页面覆盖与操作结果（全部真实操作）

1. 管理员登录 → Provider 管理页加载成功：Provider 列表（模板 Provider + 测试 Provider）、当前生效指针卡片（保存不自动切换：新建/保存修订后指针仍指模板，页面明示）。
2. 新建 Provider → 保存配置修订（base_url/模型/超时/重试 + 真实 Key）→ 保存价格修订（USD，cache_split，每 1,000,000 tokens：命中 0.006 / 未命中 0.3 / 输出 1.2）。Key 行仅显示「已保存（指纹 1a9b576f…）」。
3. 连接测试（真实网络，非 mock）：整体 ok=true，共落 3 条计量（系统归属「系统管理」，user 为空）：
   - basic：成功，延迟 3060 ms，tokens 12/2；
   - tool 阶梯 `required_string`：成功发起结构化工具调用（函数 `get_weather`），tokens 276/38；
   - tool 阶梯 `forced_object`：网关拒绝（http_error）——阶梯回退路径按预期记录为 failed，不影响整体判定。
4. 显式切换：指针切至测试 Provider（同 Provider 同模型校验），当前生效卡片即时更新；切换只影响之后的新任务。
5. 普通用户真实流式调用 1 次（经统一计量入口，归属临时用户）：用量视图出现确定金额行 `0.0000237 USD`（tokens 11/17，usage 完整 + 价格快照齐全）。
6. 用量与费用视图（页面 DOM 文本摘录，验证时点真实状态）：

   ```
   USD：1 次调用，不完整 0，合计 0.0000237
   未知币种：3 次调用，不完整 3，合计 待确定（已知 ≥ 0）
   2026-11-02 15:23:59  chat       t-p048-page-user  … succeeded  11/17  0.0000237 USD
   2026-11-02 15:22:37  connection_test · tool:required_string  系统管理  … succeeded  276/38  待确定
   2026-11-02 15:22:37  connection_test · tool:forced_object   系统管理  … failed(http_error)  不完整(usage_missing,…)  待确定
   2026-11-02 15:22:37  connection_test · basic                系统管理  … succeeded  12/2   待确定
   ```

   三条系统计量无价格快照（连接测试不锚定用户价格修订），final 为空 → 一律显示「待确定」，绝不显示确定的 0；分组汇总按币种分开，无价格币种归入「未知币种」组。

## 显示缺陷修复（验证中发现并当日修复）

- 现象：DECIMAL 序列化带尾随零（如 `0.006000000000`），价格修订卡片与表格显示冗长。
- 修复：admin-web `ProvidersView.vue` 增加 `trimPrice`（仅展示层去尾随零，不改精度语义），应用于当前生效卡片与价格修订表两处。
- 复验：vue-tsc 0 错误；vite build 通过（ProvidersView chunk 19.53 kB）；页面刷新后 DOM 文本显示 `命中 0.006 / 未命中 0.3 / 输出 1.2`。

## 安全检查

- 页面 DOM 全文检索无 `sk-` 形式 Key 串；Key 仅以指纹呈现。
- 页面可用的两张栅格截图均经图像内容核验：仅见指纹与网关地址（配置数据，非密钥），无 Key 明文。
- 后端管理接口响应不含 Key 明文/密文/原始 usage_raw（用量视图字段裁剪）。

## 截图情况说明

验证使用的内置浏览器截图表面存在栅格化故障（画面重影、表面超时，多策略重试无效），
未能产出可入库的干净截图；故以验证时点的页面 DOM 文本（如上摘录）作为页面证据存档于本记录。

## 测试数据清理确认（复用数据卷，未清库）

`clean` 实测输出：`model_calls_left=0 providers_left=1 pointer_provider=00000000-…-ds0000000001`。

- 4 条计量、测试 Provider 及其全部修订、临时用户/会话/授权范围全部删除；
- 页面操作期间保存在模板 Provider 上的测试修订按 created_by 识别删除，模板原始修订（配置 #1 / 价格 #1 USD）原样保留；
- 单行指针恢复指向模板三 ID（provider/config/price），数据库无测试残留。

## 回归基线

- 后端全量：`pytest backend/tests -q` → 260 passed（含 usage_billing 内核 11 项、provider 管理接口 5 项）。
- admin-web：vue-tsc 0 错误，vite build 通过。
