from copy import deepcopy
import json
from pathlib import Path
import re

import pytest
from jsonschema import Draft202012Validator

from app.modules.runtime.workflow_validation import (
    BindingError, ToolContract, evaluate_condition, get_workflow_schema,
    resolve_value, validate_inputs, validate_tool_arguments, validate_workflow,
)


@pytest.fixture
def workflow():
    return json.loads(Path(__file__).with_name("order-detail-query.json").read_text(encoding="utf-8"))


def codes(definition, **kwargs):
    return {issue.code for issue in validate_workflow(definition, **kwargs)}


def minimal(value=None):
    return {"schema_version": "1.0", "id": "simple", "inputs_schema": {"type": "object"},
            "dependencies": [], "entry": "finish", "nodes": [{"id": "finish", "type": "output", "value": value}]}


def test_exact_architecture_example_passes(workflow):
    architecture = Path(__file__).resolve().parents[4] / "docs" / "architecture.md"
    examples = [json.loads(block) for block in re.findall(r"```json\s*\n(.*?)\n```", architecture.read_text(encoding="utf-8"), re.S)]
    assert workflow in examples
    before = deepcopy(workflow)
    assert validate_workflow(workflow) == []
    assert workflow == before
    assert Draft202012Validator(get_workflow_schema()).is_valid(workflow)


def test_schema_copies_do_not_mutate_canonical_schema():
    schema = get_workflow_schema()
    schema["properties"]["schema_version"] = {}
    assert get_workflow_schema()["properties"]["schema_version"] == {"const": "1.0"}


@pytest.mark.parametrize("field,value", [("schema_version", "2.0"), ("inputs_schema", {"type": "array"}), ("entry", ""), ("nodes", [])])
def test_invalid_top_level_shape(workflow, field, value):
    workflow[field] = value
    assert "schema_invalid" in codes(workflow)


@pytest.mark.parametrize("old_field", ["inputs_spec", "edges", "outputs"])
def test_old_draft_protocol_fields_rejected(workflow, old_field):
    workflow[old_field] = {}
    assert "schema_invalid" in codes(workflow)


@pytest.mark.parametrize("tool", ["run_workflow", "manage_workflows", "validate_workflow",
                                 "browse_skill_repository", "install_skill", "upload_skill",
                                 "ask_user", "execute_sql"])
def test_forbidden_tools_cannot_be_workflow_business_nodes(workflow, tool):
    workflow["nodes"][0]["tool"] = tool
    assert validate_workflow(workflow)


def test_duplicate_nodes(workflow):
    workflow["nodes"].append(deepcopy(workflow["nodes"][0]))
    assert "duplicate_node" in codes(workflow)


def test_missing_entry(workflow):
    workflow["entry"] = "unknown"
    assert "entry_missing" in codes(workflow)


def test_missing_target(workflow):
    workflow["nodes"][0]["next"] = "unknown"
    assert "target_missing" in codes(workflow)


def test_cycle(workflow):
    workflow["nodes"][0]["next"] = "lookup"
    assert "cycle" in codes(workflow)


def test_unreachable_node(workflow):
    workflow["nodes"].append({"id": "orphan", "type": "output", "value": None})
    assert "unreachable_node" in codes(workflow)


def test_missing_next_cannot_leave_unterminated_query(workflow):
    del workflow["nodes"][0]["next"]
    issues = validate_workflow(workflow)
    assert any(issue.config_path == "nodes[0].next" and issue.node_id == "lookup" for issue in issues)


@pytest.mark.parametrize("dependencies,code", [([], "dependency_missing"), ([{"tool": "query_database", "contract_version": "99"}], "dependency_unavailable")])
def test_missing_or_incompatible_dependency(workflow, dependencies, code):
    workflow["dependencies"] = dependencies
    assert code in codes(workflow)


def test_duplicate_dependencies(workflow):
    workflow["dependencies"] *= 2
    assert "duplicate_dependency" in codes(workflow)


def test_explicit_empty_catalog_does_not_fall_back_to_defaults(workflow):
    assert "dependency_unavailable" in codes(workflow, tool_contracts={})


def test_server_supplied_tool_contracts_validate_templates(workflow):
    contract = ToolContract(
        input_schema={"type": "object", "additionalProperties": False, "required": ["limit"], "properties": {"limit": {"type": "integer"}}},
        output_schema={"type": "object"},
    )
    assert "schema_invalid" in codes(workflow, tool_contracts={"query_database": contract})


@pytest.mark.parametrize("ref", ["inputs#/undeclared", "steps.lookup#/unknown"])
def test_known_invalid_reference_path(workflow, ref):
    workflow["nodes"][5]["value"] = {"ref": ref}
    assert "reference_path_invalid" in codes(workflow)


@pytest.mark.parametrize("ref", ["nodes#/lookup/result", "inputs/order_id", "inputs#bad", "inputs#/bad~2", "steps.bad.name#"])
def test_malformed_reference(workflow, ref):
    workflow["nodes"][5]["value"] = {"ref": ref}
    assert "invalid_reference" in codes(workflow)


@pytest.mark.parametrize("ref", ["steps.lookup#", "steps.details#", "steps.unknown#"])
def test_self_forward_or_unknown_references_rejected(workflow, ref):
    workflow["nodes"][0]["arguments"]["limit"] = {"ref": ref}
    assert "reference_not_available" in codes(workflow)


def test_array_order_does_not_determine_reference_availability(workflow):
    workflow["nodes"].reverse()
    assert validate_workflow(workflow) == []


def test_branch_join_requires_reference_to_dominate_every_incoming_path(workflow):
    for node in workflow["nodes"]:
        if node["id"] == "choose":
            node["routes"]["summary"] = "complete"
    workflow["nodes"] = [node for node in workflow["nodes"] if node["id"] != "summary"]
    assert "reference_not_available" in codes(workflow)


def test_closed_source_schema_forbids_pointer_into_scalar(workflow):
    workflow["nodes"][5]["value"] = {"ref": "inputs#/order_id/id"}
    assert "reference_path_invalid" in codes(workflow)


def test_nullable_or_union_schema_does_not_crash_static_analysis():
    flow = minimal({"ref": "inputs#/record/id"})
    flow["inputs_schema"]["properties"] = {"record": {"type": ["object", "null"]}}
    assert validate_workflow(flow) == []  # Actual shape checked at binding time.


@pytest.mark.parametrize("value", [{"ref": "inputs#", "other": 1}, {"literal": {}, "other": 1}])
def test_reserved_wrapper_with_siblings_rejected(value):
    assert "invalid_reference" in codes(minimal(value))


def test_literal_content_is_not_parsed_as_a_reference():
    flow = minimal({"literal": {"ref": "../../system-secret", "literal": True}})
    assert validate_workflow(flow) == []
    assert resolve_value(flow["nodes"][0]["value"], inputs={}, steps={}) == {"ref": "../../system-secret", "literal": True}


@pytest.mark.parametrize("arguments", [{"datasource": "demo-business", "resource": "orders", "limit": "10"}, {"datasource": "demo-business", "resource": "orders", "user_id": "someone"}, {"datasource": "demo-business", "resource": "orders", "sql": "SELECT 1"}, {"datasource": "demo-business"}])
def test_invalid_query_arguments(workflow, arguments):
    workflow["nodes"][0]["arguments"] = arguments
    assert validate_workflow(workflow)


def test_dynamic_reference_does_not_hide_forbidden_query_argument(workflow):
    workflow["nodes"][0]["arguments"]["user_id"] = {"ref": "inputs#/order_id"}
    assert "schema_invalid" in codes(workflow)


def test_known_reference_type_checked(workflow):
    workflow["nodes"][0]["arguments"]["datasource"] = {"ref": "inputs#/order_id"}
    assert "argument_type" in codes(workflow)


def test_bound_query_arguments_checked_after_binding():
    assert validate_tool_arguments("query_database", {"datasource": "demo-business", "resource": "orders", "limit": True})
    assert not validate_tool_arguments("query_database", {"datasource": "demo-business", "resource": "orders", "limit": 10})
    assert validate_tool_arguments("query_database", {"datasource": "demo-business", "resource": "orders", "filters": [{"field": "id", "op": "eq"}]})
    assert validate_tool_arguments("run_workflow", {})[0].code == "tool_forbidden"


def test_validate_actual_inputs(workflow):
    assert validate_inputs(workflow, {"order_id": 30}) == []
    assert validate_inputs(workflow, {})
    assert validate_inputs(workflow, {"order_id": True})
    assert validate_inputs(workflow, {"order_id": 30, "user_id": "other"})


@pytest.mark.parametrize("schema", [{"type": "bogus"}, {"type": "object", "properties": {"x": {"$ref": "https://never-fetch.example/schema"}}}, {"type": "object", "$dynamicRef": "https://never-fetch.example/schema"}, {"type": "object", "$schema": "https://never-fetch.example/dialect"}, {"type": "object", "properties": {"x": {"format": "email"}}}])
def test_invalid_or_unsupported_schemas_fail_without_network(schema, monkeypatch):
    import socket
    def no_network(*args, **kwargs):
        raise AssertionError("Validator attempted network access")
    monkeypatch.setattr(socket, "create_connection", no_network)
    flow = minimal()
    flow["inputs_schema"] = schema
    assert validate_workflow(flow)


def test_property_called_ref_does_not_mean_remote_schema_reference():
    flow = minimal({"ref": "inputs#/$ref"})
    flow["inputs_schema"]["properties"] = {"$ref": {"type": "string"}}
    assert not validate_workflow(flow)


def test_selection_routes_match_answer_options(workflow):
    workflow["nodes"][2]["routes"]["other"] = "summary"
    assert "invalid_routes" in codes(workflow)


def test_selection_duplicate_options_rejected(workflow):
    workflow["nodes"][2]["options"].append(workflow["nodes"][2]["options"][0])
    assert "invalid_routes" in codes(workflow)


def test_selection_schema_with_non_string_enum_is_rejected_not_crashed(workflow):
    workflow["nodes"][2]["response_schema"]["enum"] = [{"x": 1}]
    assert "invalid_response_schema" in codes(workflow)


def confirmation(with_reject=True):
    flow = minimal()
    flow["entry"] = "confirm"
    ask = {"id": "confirm", "type": "ask_user", "kind": "confirmation", "question": "继续查询？", "action": {"name": "query_database", "params": {}}, "response_schema": {"type": "boolean"}, "on_accept": "finish"}
    if with_reject:
        ask["on_reject"] = "refused"
        flow["nodes"].append({"id": "refused", "type": "output", "value": {"outcome": "refused"}})
    flow["nodes"].insert(0, ask)
    return flow


@pytest.mark.parametrize("with_reject", [True, False])
def test_confirmation_has_accept_and_optional_reject_path(with_reject):
    assert validate_workflow(confirmation(with_reject)) == []


def test_confirmation_cannot_force_agreement():
    flow = confirmation()
    flow["nodes"][0]["response_schema"]["const"] = True
    assert "invalid_response_schema" in codes(flow)


def test_information_question_response_can_be_used_by_later_node():
    flow = minimal({"ref": "steps.ask#"})
    flow["entry"] = "ask"
    flow["nodes"].insert(0, {"id": "ask", "type": "ask_user", "kind": "information", "question": "订单号？", "response_schema": {"type": "integer", "minimum": 1}, "next": "finish"})
    assert validate_workflow(flow) == []


def test_conditions_reject_known_wrong_types(workflow):
    workflow["nodes"][1]["test"] = {"op": "gt", "left": "30", "right": 20}
    assert "condition_type" in codes(workflow)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), {1: "key"}, {"not-json"}, b"bytes"])
def test_non_json_values_fail_cleanly(value):
    assert validate_workflow(minimal(value))[0].code == "invalid_json"


def test_size_and_depth_limits():
    assert validate_workflow(minimal("x" * 1_048_576))[0].code == "limit_exceeded"
    value = None
    for _ in range(70):
        value = [value]
    assert validate_workflow(minimal(value))[0].code == "limit_exceeded"


def test_error_contract_and_no_value_echo():
    issues = validate_workflow(minimal() | {"schema_version": "private-secret-value"})
    data = issues[0].as_dict()
    assert set(data) == {"code", "node_id", "config_path", "reason", "fix_hint"}
    assert "private-secret-value" not in json.dumps(data)


@pytest.mark.parametrize("ref,inputs,steps,expected", [
    ("inputs#/a~1b/~0key", {"a/b": {"~key": None}}, {}, None),
    ("inputs#/", {"": 1}, {}, 1),
    ("inputs#", {"x": 1}, {}, {"x": 1}),
    ("steps.lookup#/data/0/id", {}, {"lookup": {"data": [{"id": 30}]}}, 30),
    ("inputs#/a/0", {"a": [True]}, {}, True),
])
def test_pointer_binding(ref, inputs, steps, expected):
    assert resolve_value({"ref": ref}, inputs=inputs, steps=steps) == expected


@pytest.mark.parametrize("ref", ["inputs#/missing", "inputs#/a/00", "inputs#/a/-1", "inputs#/a/-", "inputs#/a/2", "steps.later#"])
def test_missing_pointer_does_not_become_empty_string(ref):
    with pytest.raises(BindingError) as exc:
        resolve_value({"ref": ref}, inputs={"a": [0]}, steps={})
    assert exc.value.code == "reference_missing"


def test_binding_returns_independent_values():
    inputs = {"x": [{"a": 1}]}
    result = resolve_value({"result": {"ref": "inputs#/x"}}, inputs=inputs, steps={})
    result["result"][0]["a"] = 2
    assert inputs["x"][0]["a"] == 1


@pytest.mark.parametrize("op,left,right,expected", [
    ("eq", True, 1, False), ("ne", False, 0, True), ("eq", 1, 1.0, True),
    ("eq", [True], [1], False), ("eq", {"a": True}, {"a": 1}, False),
    ("gt", 2, 1, True), ("gte", 1, 1, True), ("lt", 1, 2, True), ("lte", 1, 1, True),
    ("in", True, [1], False), ("in", "x", ["x", "y"], True), ("eq", None, None, True),
])
def test_condition_operator_semantics(op, left, right, expected):
    assert evaluate_condition({"op": op, "left": left, "right": right}, inputs={}, steps={}) is expected


@pytest.mark.parametrize("test", [{"op": "gt", "left": "2", "right": 1}, {"op": "gt", "left": True, "right": 1}, {"op": "lt", "left": None, "right": 1}, {"op": "in", "left": "a", "right": "abc"}])
def test_no_implicit_conversion_in_conditions(test):
    with pytest.raises(BindingError) as exc:
        evaluate_condition(test, inputs={}, steps={})
    assert exc.value.code == "condition_type"


def test_exists_distinguishes_missing_and_json_null():
    test = {"op": "exists", "value": {"ref": "inputs#/x"}}
    assert evaluate_condition(test, inputs={}, steps={}) is False
    assert evaluate_condition(test, inputs={"x": None}, steps={}) is True


def test_all_any_short_circuit_can_guard_optional_reference():
    present = {"op": "exists", "value": {"ref": "inputs#/x"}}
    positive = {"op": "gt", "left": {"ref": "inputs#/x"}, "right": 0}
    assert evaluate_condition({"op": "all", "conditions": [present, positive]}, inputs={}, steps={}) is False
    assert evaluate_condition({"op": "any", "conditions": [present, positive]}, inputs={"x": 1}, steps={}) is True


@pytest.mark.parametrize("test", [{"op": "eval", "code": "1+1"}, {"op": "eq", "left": 1}, {"op": "all", "conditions": []}])
def test_invalid_condition_structure(test):
    with pytest.raises(BindingError) as exc:
        evaluate_condition(test, inputs={}, steps={})
    assert exc.value.code == "invalid_condition"


def test_missing_path_in_normal_comparison_fails():
    with pytest.raises(BindingError) as exc:
        evaluate_condition({"op": "eq", "left": {"ref": "inputs#/x"}, "right": None}, inputs={}, steps={})
    assert exc.value.code == "reference_missing"


@pytest.mark.parametrize("node_type", [[], {}, None, 1])
def test_malformed_node_type_returns_issue(node_type):
    flow = minimal()
    flow["nodes"][0]["type"] = node_type
    assert validate_workflow(flow)[0].code == "schema_invalid"


def test_trailing_newline_in_node_id_is_rejected():
    flow = minimal()
    flow["entry"] = flow["nodes"][0]["id"] = "finish\n"
    assert validate_workflow(flow)


def test_oversized_array_index_returns_missing_without_crash():
    ref = "inputs#/items/" + "9" * 5000
    flow = minimal({"ref": ref})
    flow["inputs_schema"]["properties"] = {"items": {"type": "array", "items": {"type": "string"}}}
    assert validate_workflow(flow) == []
    with pytest.raises(BindingError) as exc:
        resolve_value({"ref": ref}, inputs={"items": ["x"]}, steps={})
    assert exc.value.code == "reference_missing"


def test_dynamic_array_cannot_hide_known_length_error(workflow):
    contract = ToolContract(
        input_schema={"type": "object", "properties": {
            "fields": {"type": "array", "maxItems": 1, "items": {"type": "string"}}}},
        output_schema={"type": "object"},
    )
    workflow["nodes"][0]["arguments"] = {"fields": ["id", {"ref": "inputs#/order_id"}]}
    issues = validate_workflow(workflow, tool_contracts={"query_database": contract})
    assert any(issue.config_path == "nodes[0].arguments.fields" and issue.code == "schema_invalid" for issue in issues)


def test_invalid_tool_contract_entry_returns_issue():
    issues = validate_tool_arguments("query_database", {}, tool_contracts={"query_database": {}})
    assert issues[0].code == "schema_invalid"


def test_dynamic_filter_does_not_hide_known_required_value(workflow):
    workflow["nodes"][0]["arguments"]["filters"] = [
        {"field": {"ref": "inputs#/order_id"}, "op": "eq"}
    ]
    issues = validate_workflow(workflow)
    assert any(issue.config_path.endswith("filters[0].value") for issue in issues)


def test_dynamic_discriminator_does_not_guess_conditional_branch(workflow):
    workflow["inputs_schema"]["properties"]["operator"] = {"type": "string"}
    workflow["nodes"][0]["arguments"]["filters"] = [
        {"field": "id", "op": {"ref": "inputs#/operator"}}
    ]
    assert validate_workflow(workflow) == []
    args = resolve_value(workflow["nodes"][0]["arguments"], inputs={"order_id": 30, "operator": "eq"}, steps={})
    assert validate_tool_arguments("query_database", args)


# ---------- F5/问题 16：多余字段诊断只列真正未声明的字段 ----------


def _reason_for(definition, needle):
    for issue in validate_workflow(definition):
        if needle in issue.config_path or issue.node_id and needle == issue.node_id:
            if "不允许的字段" in issue.reason:
                return issue.reason
    return None


def test_additional_properties_mixed_fields_name_only_illegal(workflow):
    """节点层：合法与多余字段混合时，原因只列真正未声明的字段，
    不把合法字段（id/type/tool/arguments/next）也列为不允许。"""
    node = workflow["nodes"][0]
    node["extra_field"] = 1
    node["another_extra"] = 2
    reason = _reason_for(workflow, "nodes[0]")
    assert reason is not None
    assert "extra_field" in reason and "another_extra" in reason
    for legal in ("id", "type", "tool", "arguments", "next"):
        assert legal not in reason, f"合法字段 {legal} 被误报：{reason}"


def test_additional_properties_arguments_mixed_fields_name_only_illegal(workflow):
    """工具参数层（契约 input_schema 的 additionalProperties）：混合字段只点名多余项。"""
    workflow["nodes"][0]["arguments"] = {
        "datasource": "demo-business", "resource": "orders",
        "bogus": 1, "typo_arg": 2,
    }
    reason = _reason_for(workflow, "arguments")
    assert reason is not None
    assert "bogus" in reason and "typo_arg" in reason
    for legal in ("datasource", "resource"):
        assert legal not in reason, f"合法字段 {legal} 被误报：{reason}"


def test_additional_properties_all_fields_legal_no_issue(workflow):
    workflow["nodes"][0]["arguments"] = {
        "datasource": "demo-business", "resource": "orders",
        "fields": ["id"], "limit": 1,
    }
    assert validate_workflow(workflow) == []


def test_additional_properties_empty_properties_reports_any_field():
    """空 properties + 禁止附加：任何字段都是未声明的（诊断仍成立）。"""
    issues = validate_inputs(
        {"inputs_schema": {"type": "object", "properties": {},
                           "additionalProperties": False}},
        {"anything": 1})
    assert any("anything" in i.reason and "不允许的字段" in i.reason for i in issues)


def test_open_schema_additional_properties_accepts_extra_fields(workflow):
    """additionalProperties 缺省（开放对象）不产生不允许字段诊断。"""
    contract = ToolContract(
        input_schema={"type": "object",
                      "properties": {"datasource": {"type": "string"}}},
        output_schema={})
    workflow["nodes"][0]["arguments"] = {
        "datasource": "demo-business", "extra_open": 1}
    assert validate_workflow(workflow, tool_contracts={"query_database": contract}) == []


def test_schema_valued_additional_properties_keeps_generic_reason():
    """additionalProperties 为子 Schema 时失败归因子 Schema 约束，
    不产生字段名单形式的误诊。"""
    issues = validate_inputs(
        {"inputs_schema": {"type": "object",
                           "additionalProperties": {"type": "string"}}},
        {"known": "ok", "extra": 123})
    assert issues
    assert all("不允许的字段" not in i.reason for i in issues)
