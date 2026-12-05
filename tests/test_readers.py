"""ingest/readers.py 的真实行为测试：出站参数、错误分类、输入校验、client 注入。

所有 HTTP 都走 pytest-httpx 本地替身，不触网；每条用例都做真实断言。
"""

from __future__ import annotations

import httpx
import pytest

from consult_evidence.ingest.readers import (
    ReaderError,
    fetch_emr_documents,
    fetch_lis_results,
    fetch_ris_reports,
)

BASE = "https://hospital.example.local"
TOKEN = "emr-secret-token"

EMR_ROW = {
    "doc_id": "EMR-001",
    "source_type": "病程记录",
    "authored_at": "2024-01-05 09:30:00",
    "title": "首次病程记录",
    "body_text": "患者因胸闷就诊。\n予心电监护。",
}
LIS_ROW = {
    "result_id": "LIS-001",
    "item_code": "GLU",
    "value": 5.6,
    "unit": "mmol/L",
    "sampled_at": "2024-01-05 07:10:00",
    "abnormal_flag": "N",
}
RIS_ROW = {
    "report_id": "RIS-001",
    "modality": "CT",
    "exam_no": "EX-2024-001",
    "body_text": "未见明显异常。",
    "reported_at": "2024-01-05 15:00:00",
}


# ---- EMR ----

def test_emr_success_sends_auth_and_query(httpx_mock) -> None:
    httpx_mock.add_response(status_code=200, json=[EMR_ROW])

    result = fetch_emr_documents("V2024001", BASE, TOKEN, from_="2024-01-01", to="2024-01-31")

    assert result.source == "EMR"
    assert result.time_window_specified is True
    assert result.error == ""
    assert result.records == [EMR_ROW]
    request = httpx_mock.get_request()
    assert request.method == "GET"
    assert request.url.path == "/api/v1/encounters/V2024001/documents"
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert request.url.params["from"] == "2024-01-01"
    assert request.url.params["to"] == "2024-01-31"


def test_emr_missing_window_marks_flag_false(httpx_mock) -> None:
    httpx_mock.add_response(status_code=200, json=[EMR_ROW])

    result = fetch_emr_documents("V2024001", BASE, TOKEN)

    assert result.time_window_specified is False
    params = httpx_mock.get_request().url.params
    assert params["from"] and params["to"]  # 落到了院内默认窗，不是空串


def test_emr_invalid_visit_no_never_goes_out(httpx_mock) -> None:
    for bad in ("", "  ", "V/2024?x=1", "V 2024", "../etc/passwd"):
        with pytest.raises(ReaderError) as exc:
            fetch_emr_documents(bad, BASE, TOKEN)
        assert exc.value.kind == "invalid_input"
        assert exc.value.retryable is False
    assert httpx_mock.get_requests() == []


def test_emr_4xx_not_retryable(httpx_mock) -> None:
    httpx_mock.add_response(status_code=403, json={"detail": "forbidden"})

    with pytest.raises(ReaderError) as exc:
        fetch_emr_documents("V2024001", BASE, TOKEN)

    assert exc.value.kind == "4xx"
    assert exc.value.retryable is False
    assert len(httpx_mock.get_requests()) == 1


def test_emr_5xx_retryable(httpx_mock) -> None:
    httpx_mock.add_response(status_code=503, json={"detail": "down"})

    with pytest.raises(ReaderError) as exc:
        fetch_emr_documents("V2024001", BASE, TOKEN)

    assert exc.value.kind == "5xx"
    assert exc.value.retryable is True


def test_emr_timeout_retryable(httpx_mock) -> None:
    httpx_mock.add_exception(httpx.TimeoutException("read timeout"))

    with pytest.raises(ReaderError) as exc:
        fetch_emr_documents("V2024001", BASE, TOKEN)

    assert exc.value.kind == "timeout"
    assert exc.value.retryable is True


def test_emr_missing_field_is_flagged(httpx_mock) -> None:
    broken = {k: v for k, v in EMR_ROW.items() if k != "body_text"}
    httpx_mock.add_response(status_code=200, json=[broken])

    with pytest.raises(ReaderError) as exc:
        fetch_emr_documents("V2024001", BASE, TOKEN)

    assert exc.value.kind == "missing_field"
    assert "body_text" in str(exc.value)


def test_emr_injected_client_is_used_and_not_closed(httpx_mock) -> None:
    """注入的 client 由调用方所有：用自定义桩直接验证它被真正调用且未被关闭。"""

    class StubClient:
        def __init__(self) -> None:
            self.calls: list[tuple[str, dict]] = []
            self.closed = False

        def get(self, url: str, **kwargs: object) -> httpx.Response:
            self.calls.append((url, kwargs))
            return httpx.Response(200, json=[EMR_ROW], request=httpx.Request("GET", url))

        def close(self) -> None:
            self.closed = True

    stub = StubClient()
    result = fetch_emr_documents("V2024001", BASE, TOKEN, client=stub)  # type: ignore[arg-type]

    assert result.records == [EMR_ROW]
    assert len(stub.calls) == 1
    assert stub.calls[0][0].endswith("/api/v1/encounters/V2024001/documents")
    assert stub.calls[0][1]["headers"]["Authorization"] == f"Bearer {TOKEN}"
    assert stub.closed is False


# ---- LIS ----

def test_lis_success_sends_auth_and_query(httpx_mock) -> None:
    httpx_mock.add_response(status_code=200, json=[LIS_ROW])

    result = fetch_lis_results("P10086", BASE, TOKEN, from_="2024-01-01", to="2024-01-31")

    assert result.source == "LIS"
    assert result.records == [LIS_ROW]
    request = httpx_mock.get_request()
    assert request.url.path == "/api/v1/results"
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert request.url.params["patient_ref"] == "P10086"
    assert request.url.params["from"] == "2024-01-01"
    assert request.url.params["to"] == "2024-01-31"


def test_lis_4xx_and_5xx_classification(httpx_mock) -> None:
    httpx_mock.add_response(status_code=401, json={})
    with pytest.raises(ReaderError) as exc:
        fetch_lis_results("P10086", BASE, TOKEN)
    assert (exc.value.kind, exc.value.retryable) == ("4xx", False)

    httpx_mock.add_response(status_code=500, json={})
    with pytest.raises(ReaderError) as exc:
        fetch_lis_results("P10086", BASE, TOKEN)
    assert (exc.value.kind, exc.value.retryable) == ("5xx", True)


def test_lis_timeout_and_missing_field(httpx_mock) -> None:
    httpx_mock.add_exception(httpx.TimeoutException("slow"))
    with pytest.raises(ReaderError) as exc:
        fetch_lis_results("P10086", BASE, TOKEN)
    assert (exc.value.kind, exc.value.retryable) == ("timeout", True)

    broken = {k: v for k, v in LIS_ROW.items() if k != "unit"}
    httpx_mock.add_response(status_code=200, json=[broken])
    with pytest.raises(ReaderError) as exc:
        fetch_lis_results("P10086", BASE, TOKEN)
    assert exc.value.kind == "missing_field"
    assert "unit" in str(exc.value)


def test_lis_empty_patient_ref_rejected(httpx_mock) -> None:
    with pytest.raises(ReaderError) as exc:
        fetch_lis_results("   ", BASE, TOKEN)
    assert exc.value.kind == "invalid_input"
    assert httpx_mock.get_requests() == []


# ---- RIS ----

def test_ris_success_sends_auth_and_query(httpx_mock) -> None:
    httpx_mock.add_response(status_code=200, json=[RIS_ROW])

    result = fetch_ris_reports("P10086", BASE, TOKEN, from_="2024-01-01", to="2024-01-31")

    assert result.source == "RIS"
    assert result.records == [RIS_ROW]
    request = httpx_mock.get_request()
    assert request.url.path == "/api/v1/imaging-reports"
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert request.url.params["patient_ref"] == "P10086"
    assert request.url.params["from"] == "2024-01-01"
    assert request.url.params["to"] == "2024-01-31"


def test_ris_4xx_and_5xx_classification(httpx_mock) -> None:
    httpx_mock.add_response(status_code=404, json={})
    with pytest.raises(ReaderError) as exc:
        fetch_ris_reports("P10086", BASE, TOKEN)
    assert (exc.value.kind, exc.value.retryable) == ("4xx", False)

    httpx_mock.add_response(status_code=502, json={})
    with pytest.raises(ReaderError) as exc:
        fetch_ris_reports("P10086", BASE, TOKEN)
    assert (exc.value.kind, exc.value.retryable) == ("5xx", True)


def test_ris_timeout_and_missing_field(httpx_mock) -> None:
    httpx_mock.add_exception(httpx.TimeoutException("slow"))
    with pytest.raises(ReaderError) as exc:
        fetch_ris_reports("P10086", BASE, TOKEN)
    assert (exc.value.kind, exc.value.retryable) == ("timeout", True)

    broken = {k: v for k, v in RIS_ROW.items() if k != "reported_at"}
    httpx_mock.add_response(status_code=200, json=[broken])
    with pytest.raises(ReaderError) as exc:
        fetch_ris_reports("P10086", BASE, TOKEN)
    assert exc.value.kind == "missing_field"
    assert "reported_at" in str(exc.value)
