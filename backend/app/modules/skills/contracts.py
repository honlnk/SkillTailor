"""固定流程的真实工具契约注册表（P06-05 接入，见 codex-handoff 接入步骤 1/2）。

校验器（workflow_validation）自带默认契约仅供离线测试；服务端必须以本注册表
替换：query_database 的输入/输出 Schema 与真实执行器（P01-04/P05-02）一致——
datasource 服务端固定 demo-business、资源名限目录可用项、limit/offset 上限与
适配层一致；输出信封 status/data/page。contract_version "1" 与目录/适配层
当前形态对应（目录或适配层语义变化时递增）。

资源级字段校验与授权在执行时进行（绑定后二次校验），静态校验不预支授权。
"""

from __future__ import annotations

from app.modules.agent.tools import ASK_TOOL, DEFAULT_DATASOURCE, QUERY_TOOL
from app.modules.tools.data_catalog import FilterOp, get_datasource
from app.modules.runtime.workflow_validation import ToolContract

CONTRACT_VERSION = "1"


def _filter_schema() -> dict:
    return {
        "type": "array",
        "items": {
            "type": "object", "additionalProperties": False,
            "required": ["field", "op"],
            "properties": {
                "field": {"type": "string", "minLength": 1},
                "op": {"enum": [op.value for op in FilterOp]},
                "value": {},
            },
            "if": {"properties": {"op": {"enum": ["is_null", "is_not_null"]}}},
            "else": {"required": ["value"]},
        },
    }


def query_database_contract() -> ToolContract:
    """与 P01-04 适配层入参/出参一致的受限契约。"""
    datasource = get_datasource(DEFAULT_DATASOURCE)
    resources = [r.name for r in datasource.resources if r.available]
    return ToolContract(
        input_schema={
            "type": "object", "additionalProperties": False,
            "required": ["datasource", "resource"],
            "properties": {
                "datasource": {"const": DEFAULT_DATASOURCE},
                "resource": {"enum": resources},
                "fields": {"type": "array", "uniqueItems": True,
                           "items": {"type": "string", "minLength": 1}},
                "filters": _filter_schema(),
                "order_by": {"type": "string", "minLength": 1},
                "order_dir": {"enum": ["asc", "desc"]},
                "limit": {"type": "integer", "minimum": 1, "maximum": 10_000},
                "offset": {"type": "integer", "minimum": 0, "maximum": 1_000_000},
            },
        },
        output_schema={
            "type": "object", "additionalProperties": False,
            "required": ["status", "data", "page"],
            "properties": {
                "status": {"enum": ["ok", "empty"]},
                "data": {"type": "array", "items": {"type": "object"}},
                "page": {
                    "type": "object", "additionalProperties": False,
                    "required": ["limit", "offset", "truncated", "total_available"],
                    "properties": {
                        "limit": {"type": "integer", "minimum": 0},
                        "offset": {"type": "integer", "minimum": 0},
                        "truncated": {"type": "boolean"},
                        # F5/问题 7 + R3.3：未知总数恒为键、值是数字或 null
                        # （布尔/负数/异常计数在适配层即保持未知），
                        # 契约与适配层 _build_result 的真实输出一致。
                        "total_available": {"type": ["integer", "null"], "minimum": 0},
                    },
                },
            },
        },
        contract_version=CONTRACT_VERSION,
    )


def tool_contracts() -> dict[str, ToolContract]:
    """固定流程可声明的全部工具契约（完全替换校验器默认目录）。"""
    return {
        QUERY_TOOL: query_database_contract(),
        # ask_user 的答案规范在每个 ask_user 节点的 response_schema 定义，
        # 工具本身无统一参数/输出 Schema（空 Schema 不施加约束）。
        ASK_TOOL: ToolContract({}, {}, contract_version=CONTRACT_VERSION),
    }
