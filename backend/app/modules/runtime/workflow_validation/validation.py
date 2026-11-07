"""Workflow 1.0: structural, graph and path-sensitive checks and pure binding.

The caller still checks the current identity/resource policy and validates resolved
tool arguments at execution. This module never invokes a tool or retrieves a URL.
"""
from __future__ import annotations

from collections import deque
from copy import deepcopy
from dataclasses import asdict, dataclass
from functools import lru_cache
import json
from pathlib import Path
import re
from typing import Any, Mapping

from jsonschema import Draft202012Validator, SchemaError

MAX_BYTES = 1_048_576
MAX_DEPTH = 64
MAX_ERRORS = 100
_ID = r"[A-Za-z][A-Za-z0-9_-]{0,63}"
_REF = re.compile(rf"^(inputs|steps\.({_ID}))#(.*)$")
_INDEX = re.compile(r"^(0|[1-9][0-9]*)$")
_NUMERIC = {"integer", "number"}
_JSON_TYPES = {"null", "boolean", "integer", "number", "string", "array", "object"}


@dataclass(frozen=True)
class ValidationIssue:
    code: str
    node_id: str | None
    config_path: str
    reason: str
    fix_hint: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class BindingError(ValueError):
    def __init__(self, code: str, path: str, message: str):
        super().__init__(message)
        self.code = code
        self.config_path = path


@dataclass(frozen=True)
class ToolContract:
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    contract_version: str = "1"


@lru_cache(maxsize=1)
def _schema() -> dict[str, Any]:
    schema = json.loads(Path(__file__).with_name("workflow.schema.json").read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return schema


def get_workflow_schema() -> dict[str, Any]:
    """Return an independent copy of the canonical Draft 2020-12 schema."""
    return deepcopy(_schema())


def _default_contracts() -> dict[str, ToolContract]:
    return {
        "query_database": ToolContract(
            input_schema={
                "type": "object", "additionalProperties": False,
                "required": ["datasource", "resource"],
                "properties": {
                    "datasource": {"type": "string", "minLength": 1},
                    "resource": {"type": "string", "minLength": 1},
                    "fields": {"type": "array", "uniqueItems": True, "items": {"type": "string"}},
                    "filters": {
                        "type": "array", "items": {
                            "type": "object", "additionalProperties": False,
                            "required": ["field", "op"],
                            "properties": {
                                "field": {"type": "string"},
                                "op": {"enum": ["eq", "ne", "gt", "gte", "lt", "lte", "in", "like", "is_null", "is_not_null"]},
                                "value": {},
                            },
                            "if": {"properties": {"op": {"enum": ["is_null", "is_not_null"]}}},
                            "else": {"required": ["value"]},
                        },
                    },
                    "order_by": {"type": "string"}, "order_dir": {"enum": ["asc", "desc"]},
                    "limit": {"type": "integer", "minimum": 1},
                    "offset": {"type": "integer", "minimum": 0},
                },
            },
            output_schema={
                "type": "object", "additionalProperties": False,
                "properties": {
                    "status": {"type": "string", "enum": ["ok", "empty"]},
                    "data": {"type": "array", "items": {"type": "object"}},
                    "page": {"type": "object"},
                },
            },
        ),
        "ask_user": ToolContract({}, {}),
    }


def _child(path: str, part: str | int) -> str:
    if isinstance(part, int):
        return f"{path}[{part}]"
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", part):
        return f"{path}.{part}" if path else part
    return f"{path}[{json.dumps(part, ensure_ascii=False)}]"


def _guard_json(value: Any) -> None:
    try:
        encoded = json.dumps(value, ensure_ascii=True, allow_nan=False)
    except (TypeError, ValueError, RecursionError) as exc:
        raise BindingError("invalid_json", "$", "只接受有限、无循环的 JSON 数据") from exc
    if len(encoded.encode("utf-8")) > MAX_BYTES:
        raise BindingError("limit_exceeded", "$", "配置或绑定数据超过大小上限")
    pending = [(value, 0)]
    while pending:
        item, depth = pending.pop()
        if depth > MAX_DEPTH:
            raise BindingError("limit_exceeded", "$", "嵌套层数超过上限")
        if isinstance(item, dict):
            if any(not isinstance(key, str) for key in item):
                raise BindingError("invalid_json", "$", "JSON 对象键必须为字符串")
            pending.extend((child, depth + 1) for child in item.values())
        elif isinstance(item, list):
            pending.extend((child, depth + 1) for child in item)
        elif type(item) not in (str, int, float, bool, type(None)):
            raise BindingError("invalid_json", "$", "只接受 JSON 类型")


def _parse_ref(ref: Any, path: str) -> tuple[str | None, list[str]]:
    if not isinstance(ref, str) or not (match := _REF.fullmatch(ref)):
        raise BindingError("invalid_reference", path, "引用必须为 inputs# 或 steps.<节点ID># 加 JSON Pointer")
    pointer = match[3]
    if pointer and not pointer.startswith("/"):
        raise BindingError("invalid_reference", path, "JSON Pointer 必须为空或以 / 开始")
    tokens = pointer[1:].split("/") if pointer else []
    if any(re.search(r"~(?![01])", token) for token in tokens):
        raise BindingError("invalid_reference", path, "JSON Pointer 仅支持 ~0 与 ~1 转义")
    return match[2], [token.replace("~1", "/").replace("~0", "~") for token in tokens]


def _pointer(value: Any, tokens: list[str], path: str) -> Any:
    for token in tokens:
        if isinstance(value, dict) and token in value:
            value = value[token]
        elif isinstance(value, list) and _INDEX.fullmatch(token) and len(token) <= len(str(len(value))) and int(token) < len(value):
            value = value[int(token)]
        else:
            raise BindingError("reference_missing", path, "引用路径在实际数据中不存在")
    return value


def _resolve(value: Any, inputs: dict[str, Any], steps: dict[str, Any], path: str) -> Any:
    if isinstance(value, dict):
        if "ref" in value:
            if set(value) != {"ref"}:
                raise BindingError("invalid_reference", path, "ref 包装对象不能包含其他字段；原样数据使用 literal")
            step, tokens = _parse_ref(value["ref"], path)
            if step is None:
                source = inputs
            elif step in steps:
                source = steps[step]
            else:
                raise BindingError("reference_missing", path, "被引用步骤尚无结果")
            return deepcopy(_pointer(source, tokens, path))
        if "literal" in value:
            if set(value) != {"literal"}:
                raise BindingError("invalid_literal", path, "literal 包装对象不能包含其他字段")
            return deepcopy(value["literal"])
        return {key: _resolve(child, inputs, steps, _child(path, key)) for key, child in value.items()}
    if isinstance(value, list):
        return [_resolve(child, inputs, steps, _child(path, i)) for i, child in enumerate(value)]
    return value


def resolve_value(value: Any, *, inputs: dict[str, Any], steps: dict[str, Any]) -> Any:
    """Resolve templates into new JSON values; missing paths always raise."""
    for item in (value, inputs, steps):
        _guard_json(item)
    return _resolve(value, inputs, steps, "$")


def _json_equal(left: Any, right: Any) -> bool:
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(_json_equal(left[k], right[k]) for k in left)
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(_json_equal(a, b) for a, b in zip(left, right))
    if type(left) in (int, float) and type(right) in (int, float):
        return left == right
    return type(left) is type(right) and left == right


def _evaluate(test: dict[str, Any], inputs: dict[str, Any], steps: dict[str, Any]) -> bool:
    op = test["op"]
    if op in ("all", "any"):
        values = (_evaluate(child, inputs, steps) for child in test["conditions"])
        return all(values) if op == "all" else any(values)
    if op == "exists":
        try:
            _resolve(test["value"], inputs, steps, "test.value")
            return True  # JSON null is present; only an absent path is missing.
        except BindingError as exc:
            if exc.code == "reference_missing":
                return False
            raise
    left = _resolve(test["left"], inputs, steps, "test.left")
    right = _resolve(test["right"], inputs, steps, "test.right")
    if op in ("eq", "ne"):
        equal = _json_equal(left, right)
        return equal if op == "eq" else not equal
    if op == "in":
        if not isinstance(right, list):
            raise BindingError("condition_type", "test.right", "in 的右侧必须为数组")
        return any(_json_equal(left, item) for item in right)
    if type(left) not in (int, float) or type(right) not in (int, float):
        raise BindingError("condition_type", "test", "大小比较仅接受数值，不隐式转换字符串、布尔值或 null")
    return {"gt": lambda: left > right, "gte": lambda: left >= right,
            "lt": lambda: left < right, "lte": lambda: left <= right}[op]()


def evaluate_condition(test: dict[str, Any], *, inputs: dict[str, Any], steps: dict[str, Any]) -> bool:
    """Evaluate the restricted condition language without executing expressions."""
    for item in (test, inputs, steps):
        _guard_json(item)
    condition_schema = {"$ref": "#/$defs/condition", "$defs": _schema()["$defs"]}
    if not Draft202012Validator(condition_schema).is_valid(test):
        raise BindingError("invalid_condition", "test", "条件运算符、字段或参数数量不符合协议")
    return _evaluate(test, inputs, steps)


def _issue(code: str, path: str, reason: str, node: str | None = None) -> ValidationIssue:
    return ValidationIssue(code, node, path, reason, "按 workflow 1.0 契约修正该位置，重新校验；实际绑定后仍须检查类型与权限")


def _instance_issues(value: Any, schema: dict | bool, path: str, node: str | None = None) -> list[ValidationIssue]:
    issues = []
    for error in Draft202012Validator(schema).iter_errors(value):
        location = path
        for part in error.absolute_path:
            location = _child(location, part)
        # Exclude actual values from diagnostics (they may contain user inputs);
        # field NAMES are schema-level facts and are safe to surface.
        reason = f"不满足 {error.validator} 约束"
        if error.validator == "required":
            missing = sorted(set(error.validator_value) - set(error.instance))
            reason = "缺少必填字段：" + ", ".join(missing)
            if len(missing) == 1:
                location = _child(location, missing[0])
        elif error.validator == "additionalProperties" and isinstance(error.instance, dict):
            # F5/问题 16：禁止附加字段时只列真正未声明的字段（与声明的
            # properties 求差集），不把合法字段也列进诊断；additionalProperties
            # 为子 Schema 时失败归因子 Schema 本身，不产生字段名单。
            if error.validator_value is False:
                allowed = (set(error.schema.get("properties") or ())
                           if isinstance(error.schema, dict) else set())
                unexpected = sorted(set(error.instance) - allowed)
            else:
                unexpected = []
            if unexpected:
                reason = "不允许的字段：" + ", ".join(unexpected)
        issues.append(_issue("schema_invalid", location, reason, node))
        if len(issues) >= MAX_ERRORS:
            break
    return issues


# User-authored input/answer schemas are a documented, reference-free subset.
# No resolver is ever invoked for a user-controlled $ref or dialect URL.
_SCHEMA_KEYS = {
    "$schema", "type", "properties", "required", "additionalProperties", "items", "prefixItems",
    "minItems", "maxItems", "uniqueItems", "const", "enum", "minimum", "maximum",
    "exclusiveMinimum", "exclusiveMaximum", "multipleOf", "minLength", "maxLength",
    "minProperties", "maxProperties", "allOf", "anyOf", "oneOf", "not", "if", "then", "else",
    "title", "description", "default", "examples",
}


def _schema_issues(schema: Any, path: str, node: str | None = None) -> list[ValidationIssue]:
    if not isinstance(schema, (dict, bool)):
        return [_issue("schema_invalid", path, "Schema 必须是对象或布尔值", node)]
    issues = []
    pending = [(schema, path)]
    while pending:
        current, location = pending.pop()
        if isinstance(current, bool):
            continue
        if not isinstance(current, dict):
            issues.append(_issue("schema_invalid", location, "子 Schema 类型错误", node))
            continue
        for key in current:
            if key not in _SCHEMA_KEYS:
                issues.append(_issue("schema_unsupported", _child(location, key), "首版不支持该 Schema 关键字，包括引用和远程资源", node))
        if "$schema" in current and current["$schema"] != "https://json-schema.org/draft/2020-12/schema":
            issues.append(_issue("schema_unsupported", location, "仅支持 JSON Schema Draft 2020-12", node))
        props = current.get("properties", {})
        if isinstance(props, dict):
            pending.extend((child, _child(_child(location, "properties"), key)) for key, child in props.items())
        for key in ("items", "additionalProperties", "not", "if", "then", "else"):
            if key in current:
                pending.append((current[key], _child(location, key)))
        for key in ("prefixItems", "allOf", "anyOf", "oneOf"):
            if isinstance(current.get(key), list):
                pending.extend((child, _child(_child(location, key), i)) for i, child in enumerate(current[key]))
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError:
        issues.append(_issue("schema_invalid", path, "JSON Schema 定义自身不合法", node))
    return issues[:MAX_ERRORS]


def validate_inputs(definition: dict[str, Any], inputs: Any) -> list[ValidationIssue]:
    """Validate actual run inputs; this does not grant resource access."""
    try:
        _guard_json(inputs)
        schema = definition["inputs_schema"]
        _guard_json(schema)
    except BindingError as exc:
        return [_issue(exc.code, "inputs", str(exc))]
    except (KeyError, TypeError):
        return [_issue("schema_invalid", "inputs_schema", "缺少输入 Schema")]
    return _schema_issues(schema, "inputs_schema") or _instance_issues(inputs, schema, "inputs")


def validate_tool_arguments(tool: str, arguments: Any, *, tool_contracts: Mapping[str, ToolContract] | None = None) -> list[ValidationIssue]:
    """Validate a resolved query argument object before the tool's policy check."""
    contracts = _default_contracts() if tool_contracts is None else tool_contracts
    if tool != "query_database" or tool not in contracts:
        return [_issue("tool_forbidden", "arguments", "固定流程业务工具仅允许已注册的 query_database")]
    if not isinstance(contracts[tool], ToolContract):
        return [_issue("schema_invalid", "tool_contracts.query_database", "注册表条目必须为 ToolContract")]
    try:
        _guard_json(arguments)
        _guard_json(contracts[tool].input_schema)
    except BindingError as exc:
        return [_issue(exc.code, "arguments", str(exc))]
    schema = contracts[tool].input_schema
    return _schema_issues(schema, "tool_contract.input_schema") or _instance_issues(arguments, schema, "arguments")


def _value_refs(value: Any, path: str):
    if isinstance(value, dict):
        if "ref" in value or "literal" in value:
            key = "ref" if "ref" in value else "literal"
            if set(value) != {key}:
                raise BindingError("invalid_reference", path, "ref 或 literal 包装对象不能有其他字段")
            if key == "ref":
                step, tokens = _parse_ref(value[key], path)
                yield step, tokens, path
            return
        for key, child in value.items():
            yield from _value_refs(child, _child(path, key))
    elif isinstance(value, list):
        for i, child in enumerate(value):
            yield from _value_refs(child, _child(path, i))


def _schema_pointer(schema: Any, tokens: list[str]) -> Any:
    for token in tokens:
        if not isinstance(schema, dict) or not schema:
            return {}
        kind = schema.get("type")
        if kind == "object":
            props = schema.get("properties", {})
            if token in props:
                schema = props[token]
            else:
                schema = schema.get("additionalProperties", True)
                if schema is True:
                    return {}
        elif kind == "array":
            if not _INDEX.fullmatch(token):
                return False
            # An enormous index cannot match a finite prefix; avoid Python's
            # integer conversion limit and defer open-ended arrays to binding.
            if len(token) > 16:
                return False if schema.get("items") is False else {}
            index = int(token)
            if index < len(schema.get("prefixItems", [])):
                schema = schema["prefixItems"][index]
            else:
                schema = schema.get("items", True)
        elif isinstance(kind, str) and kind in {"string", "integer", "number", "boolean", "null"}:
            return False
        else:
            return {}  # Union/conditional shape must be checked after binding.
        if schema is False:
            return False
    return schema if isinstance(schema, (dict, bool)) else {}


def _types(schema: Any) -> set[str]:
    if not isinstance(schema, dict):
        return _JSON_TYPES.copy()
    kind = schema.get("type")
    result = {kind} if isinstance(kind, str) else set(kind or _JSON_TYPES)
    if result & _NUMERIC:
        result |= _NUMERIC
    return result


def _literal_types(value: Any) -> set[str]:
    if value is None:
        return {"null"}
    if isinstance(value, bool):
        return {"boolean"}
    if type(value) in (int, float):
        return _NUMERIC.copy()
    return {{str: "string", list: "array", dict: "object"}[type(value)]}


def _infer(value: Any, inputs_schema: dict, outputs: dict[str, Any]) -> Any:
    if isinstance(value, dict) and set(value) == {"ref"}:
        try:
            step, tokens = _parse_ref(value["ref"], "$")
            return _schema_pointer(inputs_schema if step is None else outputs.get(step, {}), tokens)
        except BindingError:
            return {}
    if isinstance(value, dict) and set(value) == {"literal"}:
        value = value["literal"]
    return {"type": list(_literal_types(value))}


def _template_issues(value: Any, schema: Any, path: str, node: str, inputs_schema: dict, outputs: dict) -> list[ValidationIssue]:
    if schema is False:
        return [_issue("schema_invalid", path, "工具契约禁止该字段或值", node)]
    if isinstance(value, dict) and set(value) == {"ref"}:
        if not (_types(_infer(value, inputs_schema, outputs)) & _types(schema)):
            return [_issue("argument_type", path, "引用的已知类型与参数类型不兼容", node)]
        return []
    if schema is True:
        schema = {}
    try:
        refs = list(_value_refs(value, path))
    except BindingError:
        return []  # Reported with reference validation.
    if not refs:
        return _instance_issues(_resolve(value, {}, {}, path), schema, path, node)
    issues = []
    if isinstance(value, dict):
        if "object" not in _types(schema):
            return [_issue("argument_type", path, "对象不能用作该参数类型", node)]
        shape = {key: schema[key] for key in ("minProperties", "maxProperties") if key in schema}
        issues.extend(_instance_issues(value, shape, path, node))
        for missing in set(schema.get("required", [])) - value.keys():
            issues.append(_issue("schema_invalid", _child(path, missing), "缺少必填参数", node))
        for key, child in value.items():
            expected = schema.get("properties", {}).get(key, schema.get("additionalProperties", {}))
            issues.extend(_template_issues(child, expected, _child(path, key), node, inputs_schema, outputs))
        # Evaluate simple discriminator conditions only when their inspected
        # fields are static. Never guess a branch from an unresolved value.
        condition = schema.get("if")
        if isinstance(condition, dict) and set(condition) <= {"type", "properties", "required"}:
            inspected = condition.get("properties", {})
            if isinstance(inspected, dict) and all(
                not list(_value_refs(value[key], _child(path, key)))
                for key in inspected if key in value
            ):
                candidate = dict(value)
                for key in inspected.keys() & value.keys():
                    candidate[key] = _resolve(value[key], {}, {}, _child(path, key))
                branch = "then" if Draft202012Validator(condition).is_valid(candidate) else "else"
                if branch in schema:
                    issues.extend(_template_issues(value, schema[branch], path, node, inputs_schema, outputs))
    elif isinstance(value, list):
        if "array" not in _types(schema):
            return [_issue("argument_type", path, "数组不能用作该参数类型", node)]
        # These depend only on the template's fixed length, even when elements
        # contain dynamic references. Other constraints are rechecked at bind.
        shape = {key: schema[key] for key in ("minItems", "maxItems") if key in schema}
        issues.extend(_instance_issues(value, shape, path, node))
        for i, child in enumerate(value):
            prefix = schema.get("prefixItems", [])
            expected = prefix[i] if i < len(prefix) else schema.get("items", {})
            issues.extend(_template_issues(child, expected, _child(path, i), node, inputs_schema, outputs))
    return issues


def _condition_types(test: dict, path: str, node: str, inputs_schema: dict, outputs: dict) -> list[ValidationIssue]:
    op = test["op"]
    if op in ("all", "any"):
        return [issue for i, child in enumerate(test["conditions"])
                for issue in _condition_types(child, f"{path}.conditions[{i}]", node, inputs_schema, outputs)]
    expected = {"right": {"array"}} if op == "in" else {"left": _NUMERIC, "right": _NUMERIC} if op in ("gt", "gte", "lt", "lte") else {}
    return [_issue("condition_type", _child(path, side), "条件操作数的已知类型不匹配", node)
            for side, allowed in expected.items()
            if not (_types(_infer(test[side], inputs_schema, outputs)) & allowed)]


def _targets(node: dict) -> list[str]:
    if node["type"] == "output":
        return []
    if node["type"] == "condition":
        return [node["true"], node["false"]]
    if node["type"] == "ask_user":
        if node["kind"] == "selection":
            return list(node["routes"].values())
        if node["kind"] == "confirmation":
            return [node[key] for key in ("on_accept", "on_reject") if key in node]
    return [node["next"]]


def _payloads(node: dict, path: str):
    if node["type"] == "tool":
        yield node["arguments"], path + ".arguments"
    elif node["type"] == "condition":
        # Only operands are templates; condition objects are protocol structure.
        pending = [(node["test"], path + ".test")]
        while pending:
            test, location = pending.pop()
            if test["op"] in ("all", "any"):
                pending.extend((child, f"{location}.conditions[{i}]") for i, child in enumerate(test["conditions"]))
            else:
                for key in ("left", "right", "value"):
                    if key in test:
                        yield test[key], _child(location, key)
    elif node["type"] == "output":
        yield node["value"], path + ".value"
    elif node["kind"] == "confirmation":
        yield node["action"]["params"], path + ".action.params"


def validate_workflow(definition: Any, *, tool_contracts: Mapping[str, ToolContract] | None = None) -> list[ValidationIssue]:
    """Return actionable errors, without changing the definition or any state.

    A supplied catalog replaces (does not extend) the built-in demo contracts.
    Its keys must be registry names and versions are checked against dependencies.
    """
    try:
        _guard_json(definition)
    except BindingError as exc:
        return [_issue(exc.code, exc.config_path, str(exc))]
    structural = _instance_issues(definition, _schema(), "")
    if structural:
        # Drill into the actual node kind to avoid oneOf errors for unrelated kinds.
        detailed = []
        names = {"tool": "tool", "condition": "condition_node", "ask_user": "ask_user", "output": "output"}
        for error in structural:
            match = re.fullmatch(r"nodes\[(\d+)\]", error.config_path)
            node = definition["nodes"][int(match[1])] if match and isinstance(definition, dict) else None
            if isinstance(node, dict) and isinstance(node.get("type"), str) and node["type"] in names:
                node_schema = {"$ref": "#/$defs/" + names[node["type"]], "$defs": _schema()["$defs"]}
                node_id = node.get("id") if isinstance(node.get("id"), str) else None
                detailed.extend(_instance_issues(node, node_schema, error.config_path, node_id))
            else:
                detailed.append(error)
        return detailed[:MAX_ERRORS]
    contracts = _default_contracts() if tool_contracts is None else dict(tool_contracts)
    issues = _schema_issues(definition["inputs_schema"], "inputs_schema")
    for name, contract in contracts.items():
        if not isinstance(contract, ToolContract):
            issues.append(_issue("schema_invalid", f"tool_contracts.{name}", "注册表条目必须为 ToolContract"))
            continue
        for key in ("input_schema", "output_schema"):
            schema = getattr(contract, key)
            try:
                _guard_json(schema)
            except BindingError as exc:
                issues.append(_issue(exc.code, f"tool_contracts.{name}.{key}", str(exc)))
                continue
            issues.extend(_schema_issues(schema, f"tool_contracts.{name}.{key}"))
    nodes = {}
    positions = {}
    for i, node in enumerate(definition["nodes"]):
        path = f"nodes[{i}]"
        if node["id"] in nodes:
            issues.append(_issue("duplicate_node", path + ".id", "节点 ID 重复", node["id"]))
        nodes[node["id"]] = node
        positions[node["id"]] = path
        if node["type"] == "ask_user":
            schema_errors = _schema_issues(node["response_schema"], path + ".response_schema", node["id"])
            issues.extend(schema_errors)
            if schema_errors:
                continue
            response = Draft202012Validator(node["response_schema"])
            if node["kind"] == "selection":
                options = [option["value"] for option in node["options"]]
                if len(options) != len(set(options)) or set(options) != set(node["routes"]):
                    issues.append(_issue("invalid_routes", path + ".routes", "选项必须唯一且与路由键一一对应", node["id"]))
                enum = node["response_schema"].get("enum", [])
                if node["response_schema"].get("type") != "string" or not all(isinstance(v, str) for v in enum) or set(enum) != set(options) or any(not response.is_valid(v) for v in options):
                    issues.append(_issue("invalid_response_schema", path + ".response_schema", "选择答案须为与选项一致的字符串 enum", node["id"]))
            if node["kind"] == "confirmation":
                if node["response_schema"].get("type") != "boolean" or not all(response.is_valid(v) for v in (True, False)):
                    issues.append(_issue("invalid_response_schema", path + ".response_schema", "确认必须同时接受布尔同意与拒绝", node["id"]))
    dependencies = {}
    for i, dependency in enumerate(definition["dependencies"]):
        name = dependency["tool"]
        if name in dependencies:
            issues.append(_issue("duplicate_dependency", f"dependencies[{i}]", "工具依赖重复"))
        dependencies[name] = dependency["contract_version"]
        if name not in contracts or not isinstance(contracts[name], ToolContract) or dependencies[name] != contracts[name].contract_version:
            issues.append(_issue("dependency_unavailable", f"dependencies[{i}]", "工具不存在或契约版本不兼容"))
    for node in nodes.values():
        if node["type"] == "tool" and node["tool"] not in dependencies:
            issues.append(_issue("dependency_missing", positions[node["id"]] + ".tool", "调用的工具必须声明依赖", node["id"]))
    if issues:
        return issues[:MAX_ERRORS]
    entry = definition["entry"]
    if entry not in nodes:
        return [_issue("entry_missing", "entry", "入口节点不存在")]
    edges = {key: set(_targets(node)) for key, node in nodes.items()}
    predecessors: dict[str, set[str]] = {key: set() for key in nodes}
    for key, targets in edges.items():
        for target in targets:
            if target not in nodes:
                issues.append(_issue("target_missing", positions[key], "边的目标节点不存在", key))
            else:
                predecessors[target].add(key)
    if issues:
        return issues[:MAX_ERRORS]
    reachable = set()
    pending = [entry]
    while pending:
        key = pending.pop()
        if key not in reachable:
            reachable.add(key)
            pending.extend(edges[key])
    for key in nodes.keys() - reachable:
        issues.append(_issue("unreachable_node", positions[key], "节点不能从入口到达", key))
    incoming = {key: len(preds) for key, preds in predecessors.items()}
    ready = deque(key for key in nodes if incoming[key] == 0)
    order = []
    while ready:
        key = ready.popleft()
        order.append(key)
        for target in sorted(edges[key]):
            incoming[target] -= 1
            if incoming[target] == 0:
                ready.append(target)
    if len(order) != len(nodes):
        issues.append(_issue("cycle", "nodes", "固定流程不允许循环"))
    if issues:
        return issues[:MAX_ERRORS]
    before: dict[str, set[str]] = {}
    for key in order:
        paths = [before[pred] | {pred} for pred in predecessors[key]]
        before[key] = set.intersection(*paths) if paths else set()
        if not edges[key] and nodes[key]["type"] != "output":
            issues.append(_issue("unterminated_path", positions[key], "执行路径必须以 output 或明确取消结束", key))
    outputs = {
        key: contracts[node["tool"]].output_schema if node["type"] == "tool"
        else node["response_schema"] if node["type"] == "ask_user"
        else {"type": "boolean"} if node["type"] == "condition" else {}
        for key, node in nodes.items()
    }
    for key, node in nodes.items():
        path = positions[key]
        for payload, location in _payloads(node, path):
            try:
                refs = list(_value_refs(payload, location))
                for step, tokens, ref_path in refs:
                    if step is not None and step not in before[key]:
                        issues.append(_issue("reference_not_available", ref_path, "被引用步骤未在到达此节点的每条路径上先完成", key))
                    else:
                        source_schema = definition["inputs_schema"] if step is None else outputs[step]
                        if _schema_pointer(source_schema, tokens) is False:
                            issues.append(_issue("reference_path_invalid", ref_path, "引用路径与已知数据 Schema 不符", key))
            except BindingError as exc:
                issues.append(_issue(exc.code, exc.config_path, str(exc), key))
        if node["type"] == "tool":
            issues.extend(_template_issues(node["arguments"], contracts[node["tool"]].input_schema, path + ".arguments", key, definition["inputs_schema"], outputs))
        elif node["type"] == "condition":
            issues.extend(_condition_types(node["test"], path + ".test", key, definition["inputs_schema"], outputs))
    return issues[:MAX_ERRORS]
