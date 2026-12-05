"""结构化调用测试：schema 校验、解析失败重试一次、降级标记、证据不确认。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from consult_evidence.common import contains_patient_identifier
from consult_evidence.config import Config
from consult_evidence.model_gateway import DEGRADED_MARKER, ModelError, ModelGateway

URL = "https://llm.example.com/v1/chat/completions"

SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "count": {"type": "integer", "minimum": 0},
        "tags": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["summary", "count"],
}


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


def body(content: str) -> dict:
    return {
        "id": "chatcmpl-structured",
        "model": "gateway-test-model",
        "choices": [
            {"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}
        ],
    }


MESSAGES = [
    {"role": "system", "content": "输出 JSON"},
    {"role": "user", "content": "患者李四，身份证 110101199001011234，整理证据"},
]


def test_valid_structured_output_passes_schema(httpx_mock) -> None:
    good = json.dumps({"summary": "三条证据", "count": 3, "tags": ["检验", "影像"]}, ensure_ascii=False)
    httpx_mock.add_response(url=URL, json=body(good))
    parsed, degraded, meta = ModelGateway(make_config()).structured_call(MESSAGES, SCHEMA)
    assert parsed == {"summary": "三条证据", "count": 3, "tags": ["检验", "影像"]}
    assert degraded is False
    assert meta["result_category"] == "ok"
    assert meta["degraded"] is False
    assert meta["warnings"] == []
    assert meta["retry_count"] == 0


def test_request_carries_json_schema_format(httpx_mock) -> None:
    good = json.dumps({"summary": "ok", "count": 1})
    httpx_mock.add_response(url=URL, json=body(good))
    ModelGateway(make_config()).structured_call(MESSAGES, SCHEMA)
    sent = json.loads(httpx_mock.get_requests()[0].content)
    fmt = sent["response_format"]
    assert fmt["type"] == "json_schema"
    assert fmt["json_schema"]["schema"] == SCHEMA
    assert fmt["json_schema"]["strict"] is True


def test_schema_violation_retries_once_then_degrades(httpx_mock) -> None:
    bad = json.dumps({"summary": "ok", "count": "三"}, ensure_ascii=False)
    httpx_mock.add_response(url=URL, json=body(bad))
    httpx_mock.add_response(url=URL, json=body(bad))
    parsed, degraded, meta = ModelGateway(make_config()).structured_call(MESSAGES, SCHEMA)
    assert parsed is None
    assert degraded is True
    assert meta["result_category"] == "degraded"
    assert meta["degraded"] is True
    assert DEGRADED_MARKER in meta["warnings"]
    assert meta["retry_count"] == 1
    assert len(httpx_mock.get_requests()) == 2


def test_bad_json_retries_once_then_degrades(httpx_mock) -> None:
    httpx_mock.add_response(url=URL, json=body("{not json"))
    httpx_mock.add_response(url=URL, json=body("{not json"))
    parsed, degraded, meta = ModelGateway(make_config()).structured_call(MESSAGES, SCHEMA)
    assert parsed is None
    assert degraded is True
    assert DEGRADED_MARKER in meta["warnings"]
    assert len(httpx_mock.get_requests()) == 2


def test_transport_error_propagates_not_degraded(httpx_mock) -> None:
    httpx_mock.add_response(url=URL, status_code=401, json={"error": "denied"})
    with pytest.raises(ModelError) as excinfo:
        ModelGateway(make_config()).structured_call(MESSAGES, SCHEMA)
    assert excinfo.value.kind == "auth"
    assert len(httpx_mock.get_requests()) == 1


def test_retry_count_accumulates_across_call_and_parse(httpx_mock) -> None:
    bad = json.dumps({"summary": "ok", "count": "三"}, ensure_ascii=False)
    good = json.dumps({"summary": "ok", "count": 2})
    # 第 1 轮：429 触发一次网络重试，随后返回 schema 不合规内容
    httpx_mock.add_response(url=URL, status_code=429, json={"error": "slow"})
    httpx_mock.add_response(url=URL, json=body(bad))
    # 第 2 轮：合规内容
    httpx_mock.add_response(url=URL, json=body(good))
    parsed, degraded, meta = ModelGateway(make_config()).structured_call(MESSAGES, SCHEMA)
    assert parsed == {"summary": "ok", "count": 2}
    assert degraded is False
    # 1 次网络重试（429） + 1 次结构化解析重试
    assert meta["retry_count"] == 2
    assert len(httpx_mock.get_requests()) == 3


def test_degraded_never_confirms_evidence_and_leaks_no_text(httpx_mock) -> None:
    httpx_mock.add_response(url=URL, json=body("garbage"))
    httpx_mock.add_response(url=URL, json=body("garbage"))
    parsed, degraded, meta = ModelGateway(make_config()).structured_call(MESSAGES, SCHEMA)
    # 降级时 parsed 恒为 None：上层拿不到任何可供确认的证据对象
    assert parsed is None
    assert degraded is True
    dumped = json.dumps(meta, ensure_ascii=False)
    assert "garbage" not in dumped
    assert "李四" not in dumped
    assert "110101199001011234" not in dumped
    assert not contains_patient_identifier(dumped)
    assert meta["result_category"] != "confirmed"
