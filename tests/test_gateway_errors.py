"""模型网关错误分类测试：六类错误、重试纪律、审计元数据、直连纪律。"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from consult_evidence.common import contains_patient_identifier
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


def body(content="ok", tool_calls=None) -> dict:
    message = {"role": "assistant", "content": content}
    if tool_calls is not None:
        message["tool_calls"] = tool_calls
    return {
        "id": "chatcmpl-1",
        "model": "gateway-test-model",
        "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
    }


MESSAGES = [
    {"role": "system", "content": "你是会诊取证助手"},
    {"role": "user", "content": "患者张三，手机 13800138000，请检索证据"},
]


def test_success_returns_text_and_clean_meta(httpx_mock) -> None:
    httpx_mock.add_response(url=URL, json=body("证据已整理"))
    result = ModelGateway(make_config()).call(MESSAGES)

    assert result.text == "证据已整理"
    assert result.tool_calls == []
    meta = result.meta
    assert meta["model"] == "gateway-test-model"
    assert meta["base_url_host"] == "llm.example.com"
    assert meta["prompt_hash"] and len(meta["prompt_hash"]) == 64
    assert isinstance(meta["elapsed"], float) and meta["elapsed"] >= 0
    assert meta["retry_count"] == 0
    assert meta["result_category"] == "ok"
    assert meta["degraded"] is False
    # 原文与患者明细绝不能出现在审计元数据里
    dumped = json.dumps(meta, ensure_ascii=False)
    assert "证据已整理" not in dumped
    assert "张三" not in dumped
    assert "13800138000" not in dumped
    assert not contains_patient_identifier(dumped)


def test_prompt_hash_is_deterministic(httpx_mock) -> None:
    httpx_mock.add_response(url=URL, json=body("a"), is_reusable=True)
    gw = ModelGateway(make_config())
    h1 = gw.call(MESSAGES).meta["prompt_hash"]
    h2 = gw.call(MESSAGES).meta["prompt_hash"]
    assert h1 == h2
    assert gw.call([{"role": "user", "content": "另一个问题"}]).meta["prompt_hash"] != h1


def test_bearer_header_and_url(httpx_mock) -> None:
    httpx_mock.add_response(url=URL, json=body())
    ModelGateway(make_config()).call(MESSAGES)
    request = httpx_mock.get_requests()[0]
    assert str(request.url) == URL
    assert request.headers["authorization"] == "Bearer test-secret-key"
    assert request.headers["content-type"].startswith("application/json")
    sent = json.loads(request.content)
    assert sent["model"] == "gateway-test-model"
    assert sent["messages"] == MESSAGES


def test_auth_401_no_retry(httpx_mock) -> None:
    httpx_mock.add_response(url=URL, status_code=401, json={"error": "bad key"})
    with pytest.raises(ModelError) as excinfo:
        ModelGateway(make_config()).call(MESSAGES)
    err = excinfo.value
    assert err.kind == "auth"
    assert err.retryable is False
    assert err.action == "no_retry"
    assert len(httpx_mock.get_requests()) == 1


def test_rate_limit_429_retries_once_then_ok(httpx_mock) -> None:
    httpx_mock.add_response(url=URL, status_code=429, json={"error": "slow down"})
    httpx_mock.add_response(url=URL, json=body("恢复"))
    result = ModelGateway(make_config()).call(MESSAGES)
    assert result.text == "恢复"
    assert result.meta["retry_count"] == 1
    assert len(httpx_mock.get_requests()) == 2


def test_server_5xx_retries_then_raises(httpx_mock) -> None:
    httpx_mock.add_response(url=URL, status_code=500, json={"error": "boom"})
    httpx_mock.add_response(url=URL, status_code=503, json={"error": "still down"})
    with pytest.raises(ModelError) as excinfo:
        ModelGateway(make_config()).call(MESSAGES)
    err = excinfo.value
    assert err.kind == "server"
    assert err.retryable is True
    assert err.action == "retry"
    assert err.retry_count == 1
    assert len(httpx_mock.get_requests()) == 2


def test_timeout_is_retryable(httpx_mock) -> None:
    httpx_mock.add_exception(httpx.ReadTimeout("read timed out"), url=URL)
    httpx_mock.add_exception(httpx.ReadTimeout("read timed out"), url=URL)
    with pytest.raises(ModelError) as excinfo:
        ModelGateway(make_config()).call(MESSAGES)
    err = excinfo.value
    assert err.kind == "timeout"
    assert err.retryable is True
    assert err.action == "retry"
    assert len(httpx_mock.get_requests()) == 2


def test_connection_is_retryable(httpx_mock) -> None:
    httpx_mock.add_exception(httpx.ConnectError("no route"), url=URL)
    httpx_mock.add_exception(httpx.ConnectError("no route"), url=URL)
    with pytest.raises(ModelError) as excinfo:
        ModelGateway(make_config()).call(MESSAGES)
    assert excinfo.value.kind == "connection"
    assert excinfo.value.retryable is True
    assert len(httpx_mock.get_requests()) == 2


def test_unparseable_body_degrades_without_retry(httpx_mock) -> None:
    httpx_mock.add_response(url=URL, text="not json at all")
    with pytest.raises(ModelError) as excinfo:
        ModelGateway(make_config()).call(MESSAGES)
    err = excinfo.value
    assert err.kind == "unparseable"
    assert err.retryable is False
    assert err.action == "degrade"
    assert len(httpx_mock.get_requests()) == 1


def test_missing_choices_is_unparseable(httpx_mock) -> None:
    httpx_mock.add_response(url=URL, json={"id": "x"})
    with pytest.raises(ModelError) as excinfo:
        ModelGateway(make_config()).call(MESSAGES)
    assert excinfo.value.kind == "unparseable"
    assert len(httpx_mock.get_requests()) == 1


def test_error_meta_also_has_no_raw_text(httpx_mock) -> None:
    httpx_mock.add_response(url=URL, status_code=401, json={"error": "denied"})
    with pytest.raises(ModelError) as excinfo:
        ModelGateway(make_config()).call(MESSAGES)
    dumped = json.dumps(excinfo.value.meta, ensure_ascii=False)
    assert "张三" not in dumped
    assert "13800138000" not in dumped
    assert excinfo.value.meta["result_category"] == "error"


def test_no_vendor_sdk_imported() -> None:
    """直连纪律：网关源码不得出现任何厂商 SDK import。"""
    src = Path(__file__).resolve().parents[1] / "src" / "consult_evidence" / "model_gateway.py"
    text = src.read_text(encoding="utf-8")
    lowered = text.lower()
    assert "import openai" not in lowered
    assert "from openai" not in lowered
    assert "langchain" not in lowered
    assert "import httpx" in lowered
