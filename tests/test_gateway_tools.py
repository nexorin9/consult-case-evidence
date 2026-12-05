"""工具调用协议测试：tool_calls 解析、非法 arguments 结构化错误、tool_choice。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from consult_evidence.config import Config
from consult_evidence.model_gateway import ModelError, ModelGateway

URL = "https://llm.example.com/v1/chat/completions"


def make_config(**overrides) -> Config:
    values = dict(
        domain_root=None,
        endpoints=(),
        model={},
        operator_id=None,
        operator_role="consult_organizer",
        index_dir=Path("."),
        index_ttl_days=30,
        max_results_per_query=50,
        rrf_penalty=60,
        hybrid_alpha=0.6,
        model_base_url="https://llm.example.com/v1",
        model_api_key_present=True,
        model_name="gateway-test-model",
        model_timeout=5.0,
        embedding_base_url=None,
        embedding_api_key_present=False,
        embedding_model="",
    )
    values.update(overrides)
    return Config(**values)


@pytest.fixture(autouse=True)
def api_key(monkeypatch):
    monkeypatch.setenv("MODEL_API_KEY", "test-secret-key")


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "pull_emr",
            "description": "拉取病历",
            "parameters": {
                "type": "object",
                "properties": {"visit_no": {"type": "string"}},
                "required": ["visit_no"],
            },
        },
    },
    {"type": "function", "function": {"name": "pull_lis", "parameters": {"type": "object"}}},
]

MESSAGES = [{"role": "user", "content": "查一下就诊 V2024 的检验"}]


def body_with(content="", tool_calls=None) -> dict:
    message = {"role": "assistant", "content": content}
    if tool_calls is not None:
        message["tool_calls"] = tool_calls
    return {
        "id": "chatcmpl-tools",
        "model": "gateway-test-model",
        "choices": [{"index": 0, "message": message, "finish_reason": "tool_calls"}],
    }


def tc(call_id, name, arguments):
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": arguments}}


def test_valid_tool_call_parses_arguments(httpx_mock) -> None:
    httpx_mock.add_response(
        url=URL,
        json=body_with(tool_calls=[tc("call_1", "pull_emr", '{"visit_no":"V2024"}')]),
    )
    result = ModelGateway(make_config()).tool_call(MESSAGES, TOOLS, "auto")
    assert result.errors == []
    assert result.calls == [
        {"id": "call_1", "name": "pull_emr", "arguments": {"visit_no": "V2024"}}
    ]
    assert result.text == ""
    assert result.meta["result_category"] == "ok"


def test_invalid_arguments_become_structured_error(httpx_mock) -> None:
    httpx_mock.add_response(
        url=URL,
        json=body_with(tool_calls=[tc("call_bad", "pull_lis", "{not json")]),
    )
    result = ModelGateway(make_config()).tool_call(MESSAGES, TOOLS, "auto")
    assert result.calls == []
    assert len(result.errors) == 1
    assert result.errors[0]["id"] == "call_bad"
    assert result.errors[0]["name"] == "pull_lis"
    assert "JSON" in result.errors[0]["error"]


def test_non_object_arguments_become_structured_error(httpx_mock) -> None:
    httpx_mock.add_response(
        url=URL,
        json=body_with(tool_calls=[tc("call_arr", "pull_lis", "[1,2]")]),
    )
    result = ModelGateway(make_config()).tool_call(MESSAGES, TOOLS, "auto")
    assert result.calls == []
    assert len(result.errors) == 1
    assert "JSON 对象" in result.errors[0]["error"]


def test_mixed_valid_and_invalid_tool_calls(httpx_mock) -> None:
    httpx_mock.add_response(
        url=URL,
        json=body_with(
            tool_calls=[
                tc("call_ok", "pull_emr", '{"visit_no":"V1"}'),
                tc("call_bad", "pull_lis", "oops"),
            ]
        ),
    )
    result = ModelGateway(make_config()).tool_call(MESSAGES, TOOLS, "auto")
    assert len(result.calls) == 1
    assert result.calls[0]["name"] == "pull_emr"
    assert len(result.errors) == 1
    assert result.errors[0]["id"] == "call_bad"


def test_tool_choice_auto_payload(httpx_mock) -> None:
    httpx_mock.add_response(url=URL, json=body_with("无工具"))
    result = ModelGateway(make_config()).tool_call(MESSAGES, TOOLS, "auto")
    assert result.calls == []
    sent = json.loads(httpx_mock.get_requests()[0].content)
    assert sent["tool_choice"] == "auto"
    assert sent["tools"] == TOOLS


def test_tool_choice_none_payload(httpx_mock) -> None:
    httpx_mock.add_response(url=URL, json=body_with("禁用工具"))
    result = ModelGateway(make_config()).tool_call(MESSAGES, TOOLS, "none")
    assert result.calls == []
    assert result.errors == []
    assert result.text == "禁用工具"
    sent = json.loads(httpx_mock.get_requests()[0].content)
    assert sent["tool_choice"] == "none"


def test_tool_choice_specific_function_payload(httpx_mock) -> None:
    httpx_mock.add_response(
        url=URL,
        json=body_with(tool_calls=[tc("call_2", "pull_emr", '{"visit_no":"V9"}')]),
    )
    result = ModelGateway(make_config()).tool_call(MESSAGES, TOOLS, "pull_emr")
    assert result.calls[0]["name"] == "pull_emr"
    sent = json.loads(httpx_mock.get_requests()[0].content)
    assert sent["tool_choice"] == {
        "type": "function",
        "function": {"name": "pull_emr"},
    }


def test_call_exposes_tool_calls_with_error_field(httpx_mock) -> None:
    httpx_mock.add_response(
        url=URL,
        json=body_with(tool_calls=[tc("call_x", "pull_lis", "bad")]),
    )
    result = ModelGateway(make_config()).call(MESSAGES, tools=TOOLS)
    assert len(result.tool_calls) == 1
    entry = result.tool_calls[0]
    assert entry["id"] == "call_x"
    assert entry["name"] == "pull_lis"
    assert entry["arguments"] is None
    assert entry["error"]


def test_tool_call_auth_error_propagates(httpx_mock) -> None:
    httpx_mock.add_response(url=URL, status_code=401, json={"error": "denied"})
    with pytest.raises(ModelError) as excinfo:
        ModelGateway(make_config()).tool_call(MESSAGES, TOOLS, "auto")
    assert excinfo.value.kind == "auth"
    assert len(httpx_mock.get_requests()) == 1
