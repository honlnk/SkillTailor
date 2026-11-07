# P04 用量计费内核交接

分支 `codex/usage-billing`；基线 `61c7ffe`（P00 基础 `a06d900`）；本交接与实现同提交，提交本身的哈希由 `git log -1` 查询。只完成 P04-06 和 P04-07 的纯规则部分，P04 整体、真实模型及数据库链路尚未验收。

## 调用示例

以下数字均为**合成测试数据**，不代表供应商价格：

```python
from decimal import Decimal
from app.modules.models.usage_billing import normalize_usage, PriceSnapshot, calculate_cost, summarize

snapshot = PriceSnapshot(
    snapshot_id="synthetic-v1", currency="USD", unit_tokens=1000,
    input_mode="cache_split", input_price=Decimal("2"), output_price=Decimal("4"),
    cache_hit_price=Decimal("1"), cache_miss_price=Decimal("3"),
)
usage = normalize_usage({
    "prompt_tokens": 1000, "completion_tokens": 500, "total_tokens": 1500,
    "prompt_cache_hit_tokens": 600, "prompt_cache_miss_tokens": 400,
    "prompt_tokens_details": {"cached_tokens": 600},
}, protocol="deepseek_chat", final=True)
cost = calculate_cost(usage, snapshot)
assert cost.final_amount.decimal() == "3.8"
assert (cost.final_amount.numerator, cost.final_amount.denominator) == (19, 5)
summary = summarize([cost])
```

详细字段、问题码含义、精确金额表示和计价边界见 [契约](contracts/usage-billing.md)。文件：`backend/app/modules/models/usage_billing/__init__.py`、`backend/tests/usage_billing/test_usage_billing.py`、本交接和契约；仅 Python 3.11 标准库，无新增依赖。

## 主线集成

统一模型入口在**每次实际请求**选定不可变价格修订，采集协议明确的 usage；分别记录调用 ID、任务与尝试序号、状态、Provider 修订、实际模型、币种和快照。只有得到该请求最终 usage 时传 `final=True`；断流、取消、超时或未收到最终统计时传 `False`，同时保存原因和部分数字。对非最终数据，不把 `known_amount` 作为最终账单。落库时完整保存归一化字段、sources、issues、快照、final/known 精确分数（分子分母用整数字符串）、完整性和请求归属，读取时不得重新选择当前价格或重新按现在的价格改写历史。模型返回非法结构时捕获 `ValueError`，记录采集异常及待确定状态，不能替换成零。确保序列化/数据库字段可容纳整数长度并明确展示舍入。

每个实际请求独立建唯一调用 ID，同一请求重复写入靠数据库唯一约束幂等；重试发出的新请求是不同记录。系统连接测试与普通用户分别归属。按币种汇总，界面明确区分最终总额、观察到的已知部分和待确定数；重算或去重应由持久化层管理。模型请求、价格修订与数据库迁移、流式采集、取消和重试、认证、管理界面均未实现；无真实模型、数据库及集成验收。

## 检查

在本 worktree 创建独立 `.venv`，Python 3.11.9；PowerShell 实测：

```powershell
$env:PYTHONPATH = 'backend'
.\.venv\Scripts\python.exe -m unittest discover -s backend/tests/usage_billing -v
```

实测 11 项通过、0 失败、0 跳过；测试全部使用合成价格和 usage，覆盖手算、缓存别名与冲突、缺失、非最终、精确分数、上下文隔离、历史快照和多币种。没有运行主线数据库测试或真实 Provider 测试。
