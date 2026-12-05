"""院内三源出站读适配层（EMR / LIS / RIS）。

只负责「读」：把院内 HTTP 接口的响应读成原始记录列表 ``ReadResult``，
字段映射与时间归一看 ``normalize.py``。本模块不调用模型、不做临床推断。

设计要点：

- 凭据只从入参 ``token`` 传入（调用方读环境变量），代码里绝不硬编码；
- 输入校验在**出站前**完成，非法就诊号 / 患者引用直接抛 ``ReaderError``；
- 错误分类统一到 ``ReaderError.kind``：``4xx`` 不可重试，``5xx`` / ``timeout`` 可重试；
- ``client`` 可注入 ``httpx.Client``（pytest-httpx 本地替身），不传则内部临时创建并关闭；
- 缺 ``from`` / ``to`` 时用院内默认窗（近 30 天），并显式标记 ``time_window_specified=False``，
  让下游知道这不是调用方点名的窗口，不能当成「全覆盖」。
"""

from __future__ import annotations

import re
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterator, List, Optional

import httpx

from ..types import SOURCE_EMR, SOURCE_LIS, SOURCE_RIS

# ---- 院内默认时间窗 ----
DEFAULT_WINDOW_DAYS = 30

# 就诊号出现在 URL path 段：只放行字母 / 数字 / 连字符 / 下划线，杜绝路径穿越与参数注入。
_VISIT_NO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
# 患者引用作为 query 值由 httpx 编码，但仍拒绝空串、控制字符与超长串。
_PATIENT_REF_MAX_LEN = 256


class ReaderError(Exception):
    """出站读失败。``kind`` 为分类，``retryable`` 为是否建议重试。"""

    def __init__(self, kind: str, message: str = "", *, retryable: Optional[bool] = None) -> None:
        self.kind = kind
        if retryable is None:
            retryable = kind in ("5xx", "timeout")
        self.retryable = retryable
        super().__init__(message or kind)

    def __str__(self) -> str:  # pragma: no cover - 调试可读性
        return f"[{self.kind}{'/retryable' if self.retryable else ''}] {super().__str__()}"


@dataclass
class ReadResult:
    """一次读的结果。``records`` 为原始字典列表，不做字段映射。"""

    records: List[Dict[str, Any]] = field(default_factory=list)
    source: str = ""
    time_window_specified: bool = True
    error: str = ""

    @property
    def ok(self) -> bool:
        return not self.error


@contextmanager
def _session(client: Optional[httpx.Client], timeout: float) -> Iterator[httpx.Client]:
    """注入的 client 由调用方所有（不关闭）；内部创建的用上下文管理器关闭。"""
    if client is not None:
        yield client
        return
    with httpx.Client(timeout=timeout) as owned:
        yield owned


def _validate_visit_no(visit_no: str) -> None:
    if not isinstance(visit_no, str) or not _VISIT_NO_RE.fullmatch(visit_no):
        raise ReaderError(
            "invalid_input",
            f"就诊号为空或含非法字符（只允许字母/数字/-/_）：{visit_no!r}",
            retryable=False,
        )


def _validate_patient_ref(patient_ref: str) -> None:
    if not isinstance(patient_ref, str) or not patient_ref.strip():
        raise ReaderError("invalid_input", "患者引用不能为空", retryable=False)
    if len(patient_ref) > _PATIENT_REF_MAX_LEN:
        raise ReaderError("invalid_input", "患者引用过长", retryable=False)
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in patient_ref):
        raise ReaderError("invalid_input", "患者引用含控制字符", retryable=False)


def _resolve_window(from_: str, to: str) -> tuple[str, str, bool]:
    """返回 ``(from, to, specified)``；缺任一端则整体落到院内默认窗。"""
    if from_ and to:
        return from_, to, True
    now = datetime.now(timezone.utc).replace(microsecond=0)
    start = now - timedelta(days=DEFAULT_WINDOW_DAYS)
    return start.isoformat(), now.isoformat(), False


def _raise_for_status(response: httpx.Response) -> None:
    """把 HTTP 状态分类为 ``ReaderError``。2xx 直接返回。"""
    status = response.status_code
    if 200 <= status < 300:
        return
    if 400 <= status < 500:
        raise ReaderError("4xx", f"院内接口拒绝请求：HTTP {status}", retryable=False)
    if status >= 500:
        raise ReaderError("5xx", f"院内接口服务端错误：HTTP {status}", retryable=True)
    # 1xx / 3xx 属于异常响应，按不可重试处理（重试无意义）。
    raise ReaderError("4xx", f"院内接口返回非预期状态：HTTP {status}", retryable=False)


def _json_records(response: httpx.Response) -> List[Dict[str, Any]]:
    try:
        payload = response.json()
    except ValueError as exc:
        raise ReaderError("missing_field", f"响应不是合法 JSON：{exc}", retryable=False) from exc
    if not isinstance(payload, list):
        raise ReaderError("missing_field", "响应体应为记录数组", retryable=False)
    return payload


def _require_fields(
    records: List[Dict[str, Any]], required: tuple[str, ...], source: str
) -> List[Dict[str, Any]]:
    """逐条核对必填字段；缺字段即抛 ``missing_field``，不填充默认值。"""
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            raise ReaderError(
                "missing_field", f"{source} 第 {index} 条记录不是对象", retryable=False
            )
        missing = [name for name in required if name not in record or record[name] is None]
        if missing:
            raise ReaderError(
                "missing_field",
                f"{source} 第 {index} 条记录缺字段：{', '.join(missing)}",
                retryable=False,
            )
    return records


_EMR_FIELDS = ("doc_id", "source_type", "authored_at", "title", "body_text")
_LIS_FIELDS = ("result_id", "item_code", "value", "unit", "sampled_at", "abnormal_flag")
_RIS_FIELDS = ("report_id", "modality", "exam_no", "body_text", "reported_at")


def _fetch(
    *,
    url: str,
    params: Dict[str, str],
    token: str,
    timeout: float,
    client: Optional[httpx.Client],
    required: tuple[str, ...],
    source: str,
    time_window_specified: bool,
) -> ReadResult:
    """共用出站骨架：发 GET、分类错误、校验 JSON 与必填字段。"""
    headers = {"Authorization": f"Bearer {token}"}
    try:
        with _session(client, timeout) as session:
            response = session.get(url, params=params, headers=headers)
    except httpx.TimeoutException as exc:
        raise ReaderError("timeout", f"{source} 出站读超时：{exc}", retryable=True) from exc

    _raise_for_status(response)
    records = _require_fields(_json_records(response), required, source)
    return ReadResult(
        records=records,
        source=source,
        time_window_specified=time_window_specified,
        error="",
    )


def fetch_emr_documents(
    visit_no: str,
    base_url: str,
    token: str,
    from_: str = "",
    to: str = "",
    timeout: float = 10.0,
    *,
    client: Optional[httpx.Client] = None,
) -> ReadResult:
    """拉取某次就诊的 EMR 文档列表。"""
    _validate_visit_no(visit_no)
    start, end, specified = _resolve_window(from_, to)
    url = f"{base_url.rstrip('/')}/api/v1/encounters/{visit_no}/documents"
    return _fetch(
        url=url,
        params={"from": start, "to": end},
        token=token,
        timeout=timeout,
        client=client,
        required=_EMR_FIELDS,
        source=SOURCE_EMR,
        time_window_specified=specified,
    )


def fetch_lis_results(
    patient_ref: str,
    base_url: str,
    token: str,
    from_: str = "",
    to: str = "",
    timeout: float = 10.0,
    *,
    client: Optional[httpx.Client] = None,
) -> ReadResult:
    """拉取某患者的 LIS 检验结果列表。"""
    _validate_patient_ref(patient_ref)
    start, end, specified = _resolve_window(from_, to)
    url = f"{base_url.rstrip('/')}/api/v1/results"
    return _fetch(
        url=url,
        params={"patient_ref": patient_ref, "from": start, "to": end},
        token=token,
        timeout=timeout,
        client=client,
        required=_LIS_FIELDS,
        source=SOURCE_LIS,
        time_window_specified=specified,
    )


def fetch_ris_reports(
    patient_ref: str,
    base_url: str,
    token: str,
    from_: str = "",
    to: str = "",
    timeout: float = 10.0,
    *,
    client: Optional[httpx.Client] = None,
) -> ReadResult:
    """拉取某患者的 RIS 影像报告列表。"""
    _validate_patient_ref(patient_ref)
    start, end, specified = _resolve_window(from_, to)
    url = f"{base_url.rstrip('/')}/api/v1/imaging-reports"
    return _fetch(
        url=url,
        params={"patient_ref": patient_ref, "from": start, "to": end},
        token=token,
        timeout=timeout,
        client=client,
        required=_RIS_FIELDS,
        source=SOURCE_RIS,
        time_window_specified=specified,
    )
