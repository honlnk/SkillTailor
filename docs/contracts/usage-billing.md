# 用量和费用纯规则契约

范围：P04-06 与 P04-07 的纯规则部分；版本 1，Python 3.11 标准库，不访问网络、数据库、凭据或全局 Provider/价格。所有数据结构为 frozen dataclass，容器字段为 tuple，不引用调用方输入对象。

## DeepSeek Chat usage

仅支持 `protocol="deepseek_chat"`，对应 [DeepSeek Chat Completions](https://api-docs.deepseek.com/api/create-chat-completion/) 的明确字段及本契约定义的缺失处理（2026-11-01 核对）。不承诺其他供应商相同字段具有相同含义。`normalize_usage(raw, protocol=..., final=...)` 接受 usage 对象或 `None`；调用方负责判断是否收到请求的最终 usage。DeepSeek 流式最后一个数据块承载整次请求的 usage，提前断开、取消或超时并不必然有最终统计；是否成功回答不等于 usage 完整。未得到最终统计传 `final=False`，即使已有数字也不能产生最终费用。

| 字段 | 归一化 | 规则 |
| --- | --- | --- |
| `prompt_tokens` | `input_tokens` | 总输入，包含缓存分类 |
| `completion_tokens` | `output_tokens` | 总输出，包含 reasoning 分类 |
| `total_tokens` | `total_tokens` | 输入加输出；缺失时仅在两者存在时推导并记录来源 |
| `prompt_cache_hit_tokens` / `prompt_tokens_details.cached_tokens` | `cache_hit_tokens` | 同义，值一致去重；冲突记 `cache_alias_conflict` |
| `prompt_cache_miss_tokens` | `cache_miss_tokens` | 与命中之和必须等于总输入；任一分类不得大于输入 |
| `completion_tokens_details.reasoning_tokens` | `reasoning_tokens` | 输出细分，不另计；不得大于输出 |

各数字必须是非负 Python `int`（不接受 bool），null 和缺失均表示未知；非法值或详情对象结构抛 `ValueError`，不修改输入、不估算、不存储未知字段、内容或密钥。缺失、非最终和不一致在不可变 `issues` 中列出；`sources` 是 `(归一化字段, 原始字段或 derived 表达式)` 的元组。完整性要求调用方最终确认、输入输出总量可用且一致、提供的缓存及推理分类不矛盾；缓存分类本身不是统一输入价格所需的完整性条件。可选的无关字段被忽略。缓存细分不会通过减法推测，只有两类都返回且通过校验才可分项计价。

## 价格与计算

`PriceSnapshot(snapshot_id, currency, unit_tokens, input_mode, input_price, output_price, cache_hit_price=None, cache_miss_price=None)` 不可变。`unit_tokens` 是正整数，价格是 `Decimal` 非负有限值或 `None`，拒绝浮点及整数价格，调用方应使用字符串构造 Decimal。币种须属于代码内固定支持集合 `CURRENCIES`（大写代码；产品引入新代码时显式更新集合）；不校验时点历史合法性。`input_mode` 仅为 `uniform` 或 `cache_split`，明确由快照指定：

- `uniform`：输入总量 × 普通输入单价，输出量 × 输出单价；无缓存分类亦可计算。
- `cache_split`：完整命中和未命中各乘对应价格，加输出费用；不再计算总输入，也不回退普通价。缺分类时输入费用未知，输出可以作为已知部分；某一价格缺失时其他已知分类仍可计算。
- 各项相加后除以 `unit_tokens`。价格缺失与零不同；即使 Token 为零，缺所需单价仍为待确定。

`calculate_cost(usage, snapshot)` 返回 `Cost`，内含所传不可变快照、`final_amount`、`known_amount` 与问题码。仅当所有 usage 与必需价格完整且一致时 `final_amount` 非空；`known_amount` 是可计算分项之和，非最终 usage 的数字只是观察到的部分，不保证是最终计费下界。矛盾数据整条不计算已知部分，避免使用不可靠计数。无可计算分项时 `known_amount=None`；真实零可以是非空金额零。缺失字段既有归一化问题也可能有计价问题码。

`Amount` 的 `numerator`、`denominator` 是约分后的整数，精确表示金额；存储或传输需用十进制**整数字符串**分别保存这两个字段（不得将分数转成二进制 float），因为任意单位如 3 会产生无限循环小数。`amount.decimal()` 只用于展示：固定 50 位有效数字、ROUND_HALF_EVEN，独立 Decimal context，最后一次转换舍入，不对各项预舍入；极小的非零值用科学记数法展示，不会按固定小数位舍成零。最终金额采用精确分数，不是展示近似值。数据库若只能存固定小数，应由集成层显式决定舍入政策并保留精确分数，禁止以显示值回写精确统计。

`summarize(iterable_of_costs)` 按币种排序返回 `CurrencySummary` 元组，包含每条 `entries`、`count`、`incomplete_count`、`known_total` 以及仅在该币种所有条目最终确定时存在的 `final_total`。已知部分精确相加，空已知值不会伪装成零；空输入返回空元组。每个传入条目均计一次，不以任务 ID 或对象相等性去重；数据库对同一实际请求唯一约束、重试分别归属属于集成层。
