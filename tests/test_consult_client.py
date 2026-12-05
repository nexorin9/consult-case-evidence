"""ingest/consult_client.py 的真实行为测试：幂等、退避、4xx 不重试、回执字段。

全部走 pytest-httpx 本地替身；退避用注入的 sleep 记录序列，不真的等待。
"""

from __future__ import annotations

import httpx
import pytest

from consult_evidence.ingest.consult_client import (
    ConsultSubmitError,
    submit_consult_request,
)

BASE = "https://consult.example.local"
TOKEN = "consult-secret-token"
KEY = "idem-20240105-V2024001"
PAYLOAD = {"visit_no": "V2024001", "mdt_slot": "2024-01-05-am"}
RECEIPT = {"request_no": "CR-20240001", "accepted_at": "2024-01-05T10:00:00", "status": "accepted"}


def _recorder() -> tuple[list[float], "object"]:
    """返回一个记录退避序列的 sleep 替身。"""
    calls: list[float] = []

    def record(seconds: float) -> None:
        calls.append(seconds)

    return calls, record


def test_submit_success_parses_receipt_and_headers(httpx_mock) -> None:
    httpx_mock.add_response(status_code=200, json=RECEIPT)
    sleeps, sleep = _recorder()

    receipt = submit_consult_request(
        PAYLOAD, BASE, TOKEN, KEY, sleep=sleep  # type: ignore[arg-type]
    )

    assert (receipt.request_no, receipt.accepted_at, receipt.status) == (
        "CR-20240001",
        "2024-01-05T10:00:00",
        "accepted",
    )
    assert sleeps == []
    request = httpx_mock.get_request()
    assert request.method == "POST"
    assert request.url.path == "/api/v1/consult-requests"
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert request.headers["Idempotency-Key"] == KEY
    assert request.read() == httpx.Request("POST", request.url, json=PAYLOAD).read()


def test_same_key_two_submissions_share_idempotency_header(httpx_mock) -> None:
    httpx_mock.add_response(status_code=200, json=RECEIPT)
    httpx_mock.add_response(status_code=200, json=RECEIPT)
    sleeps: list[float] = []

    first = submit_consult_request(PAYLOAD, BASE, TOKEN, KEY, sleep=sleeps.append)  # type: ignore[arg-type]
    second = submit_consult_request(PAYLOAD, BASE, TOKEN, KEY, sleep=sleeps.append)  # type: ignore[arg-type]

    assert first.request_no == second.request_no
    requests = httpx_mock.get_requests()
    assert len(requests) == 2
    assert [r.headers["Idempotency-Key"] for r in requests] == [KEY, KEY]
    assert sleeps == []


def test_4xx_no_retry(httpx_mock) -> None:
    httpx_mock.add_response(status_code=400, json={"detail": "bad payload"})
    sleeps, sleep = _recorder()

    with pytest.raises(ConsultSubmitError) as exc:
        submit_consult_request(PAYLOAD, BASE, TOKEN, KEY, sleep=sleep)  # type: ignore[arg-type]

    assert exc.value.kind == "4xx"
    assert exc.value.retryable is False
    assert len(httpx_mock.get_requests()) == 1
    assert sleeps == []


def test_5xx_backoff_then_success(httpx_mock) -> None:
    httpx_mock.add_response(status_code=503, json={"detail": "busy"})
    httpx_mock.add_response(status_code=200, json=RECEIPT)
    sleeps, sleep = _recorder()

    receipt = submit_consult_request(
        PAYLOAD, BASE, TOKEN, KEY, max_retries=2, sleep=sleep  # type: ignore[arg-type]
    )

    assert receipt.request_no == "CR-20240001"
    assert len(httpx_mock.get_requests()) == 2
    assert sleeps == [0.5]  # 第 0 次失败后退避 base * 2**0


def test_429_is_retryable(httpx_mock) -> None:
    httpx_mock.add_response(status_code=429, json={"detail": "slow down"})
    httpx_mock.add_response(status_code=200, json=RECEIPT)
    sleeps, sleep = _recorder()

    receipt = submit_consult_request(PAYLOAD, BASE, TOKEN, KEY, sleep=sleep)  # type: ignore[arg-type]

    assert receipt.accepted_at == RECEIPT["accepted_at"]
    assert sleeps == [0.5]
    assert len(httpx_mock.get_requests()) == 2


def test_timeout_backoff_then_success(httpx_mock) -> None:
    httpx_mock.add_exception(httpx.TimeoutException("slow"))
    httpx_mock.add_response(status_code=200, json=RECEIPT)
    sleeps, sleep = _recorder()

    receipt = submit_consult_request(PAYLOAD, BASE, TOKEN, KEY, sleep=sleep)  # type: ignore[arg-type]

    assert receipt.request_no == RECEIPT["request_no"]
    assert sleeps == [0.5]


def test_retries_exhausted_after_max_retries(httpx_mock) -> None:
    for _ in range(3):
        httpx_mock.add_response(status_code=500, json={"detail": "down"})
    sleeps, sleep = _recorder()

    with pytest.raises(ConsultSubmitError) as exc:
        submit_consult_request(
            PAYLOAD, BASE, TOKEN, KEY, max_retries=2, sleep=sleep  # type: ignore[arg-type]
        )

    assert exc.value.kind == "5xx"
    assert exc.value.retryable is True
    assert len(httpx_mock.get_requests()) == 3  # 首次 + 2 次重试
    assert sleeps == [0.5, 1.0]  # 指数退避


def test_missing_receipt_field_is_not_retried(httpx_mock) -> None:
    httpx_mock.add_response(status_code=200, json={"request_no": "CR-1"})
    sleeps, sleep = _recorder()

    with pytest.raises(ConsultSubmitError) as exc:
        submit_consult_request(PAYLOAD, BASE, TOKEN, KEY, sleep=sleep)  # type: ignore[arg-type]

    assert exc.value.kind == "missing_field"
    assert exc.value.retryable is False
    assert "accepted_at" in str(exc.value)
    assert sleeps == []
    assert len(httpx_mock.get_requests()) == 1
