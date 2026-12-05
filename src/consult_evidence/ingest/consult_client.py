"""会诊申请出站提交客户端。

只负责「写」这一件事：把已组装好的申请载荷 POST 到院内会诊系统，并把回执读成
``Receipt``。提交动作在 UI / agent 层必须由人工确认后才会走到这里（反向改写见 agent 组），
本模块不判断该不该提交。

要点：

- Bearer token 与幂等键只从入参传入，代码里不硬编码任何凭据；
- 幂等键整段重试全程复用同一个值，交由服务端去重；
- 仅 ``429`` / ``5xx`` / ``timeout`` 参与退避重试，上限 ``max_retries`` 次；
  ``4xx`` 立即以不可重试错误失败；
- ``sleep`` 可注入（测试记录退避序列），默认 ``time.sleep``；
- ``client`` 可注入 ``httpx.Client``（pytest-httpx 替身），不传则内部临时创建并关闭。
"""

from __future__ import annotations

import time
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterator, Optional

import httpx

#: 退避基数：第 n 次重试等待 ``BACKOFF_BASE * 2**n`` 秒。
BACKOFF_BASE = 0.5


@dataclass
class Receipt:
    """提交回执：院内受理编号 + 受理时间 + 状态。"""

    request_no: str
    accepted_at: str
    status: str


class ConsultSubmitError(Exception):
    """提交失败。``kind`` 为分类，``retryable`` 为是否建议重试。"""

    def __init__(self, kind: str, message: str = "", *, retryable: Optional[bool] = None) -> None:
        self.kind = kind
        if retryable is None:
            retryable = kind in ("5xx", "429", "timeout")
        self.retryable = retryable
        super().__init__(message or kind)

    def __str__(self) -> str:  # pragma: no cover - 调试可读性
        return f"[{self.kind}{'/retryable' if self.retryable else ''}] {super().__str__()}"


@contextmanager
def _session(client: Optional[httpx.Client], timeout: float) -> Iterator[httpx.Client]:
    if client is not None:
        yield client
        return
    with httpx.Client(timeout=timeout) as owned:
        yield owned


def _backoff(attempt: int) -> float:
    return BACKOFF_BASE * (2 ** attempt)


def _retryable_status(status: int) -> bool:
    return status == 429 or status >= 500


def _parse_receipt(response: httpx.Response) -> Receipt:
    try:
        payload: Dict[str, Any] = response.json()
    except ValueError as exc:
        raise ConsultSubmitError(
            "unparseable", f"回执不是合法 JSON：{exc}", retryable=False
        ) from exc
    if not isinstance(payload, dict):
        raise ConsultSubmitError("unparseable", "回执应为对象", retryable=False)

    request_no = payload.get("request_no")
    accepted_at = payload.get("accepted_at")
    missing = [name for name, value in (("request_no", request_no), ("accepted_at", accepted_at)) if not value]
    if missing:
        raise ConsultSubmitError(
            "missing_field", f"回执缺字段：{', '.join(missing)}", retryable=False
        )

    status = payload.get("status") or "accepted"
    return Receipt(
        request_no=str(request_no),
        accepted_at=str(accepted_at),
        status=str(status),
    )


def submit_consult_request(
    payload: Dict[str, Any],
    base_url: str,
    token: str,
    idempotency_key: str,
    timeout: float = 10.0,
    max_retries: int = 2,
    sleep: Callable[[float], None] = time.sleep,
    *,
    client: Optional[httpx.Client] = None,
) -> Receipt:
    """提交会诊申请并返回回执。

    ``max_retries`` 表示**首次之外的重试次数**，因此最多发 ``max_retries + 1`` 次请求。
    退避在每次可重试失败之后、下一次请求之前调用 ``sleep``。
    """
    url = f"{base_url.rstrip('/')}/api/v1/consult-requests"
    headers = {
        "Authorization": f"Bearer {token}",
        "Idempotency-Key": idempotency_key,
    }

    with _session(client, timeout) as session:
        for attempt in range(max_retries + 1):
            try:
                response = session.post(url, json=payload, headers=headers)
            except httpx.TimeoutException as exc:
                error = ConsultSubmitError("timeout", f"提交超时：{exc}", retryable=True)
                if attempt >= max_retries:
                    raise error from exc
                sleep(_backoff(attempt))
                continue

            status = response.status_code
            if 200 <= status < 300:
                return _parse_receipt(response)

            if _retryable_status(status):
                kind = "429" if status == 429 else "5xx"
                error = ConsultSubmitError(kind, f"会诊系统暂时不可用：HTTP {status}", retryable=True)
                if attempt >= max_retries:
                    raise error
                sleep(_backoff(attempt))
                continue

            # 其余 4xx（以及异常 1xx/3xx）不做重试。
            raise ConsultSubmitError(
                "4xx", f"会诊系统拒绝提交：HTTP {status}", retryable=False
            )

    raise AssertionError("unreachable")  # pragma: no cover
