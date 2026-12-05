"""提交闸门与提交流程：三道闸门 + 状态机 + 幂等修订。

与 spec.md「确认回写」「幂等与并发重试」「业务状态生命周期」对齐：

- 闸门三条：至少勾一条 / 勾中的全部回查定位成功 / 幂等键可算；
  未满足时 ``GateError.reasons`` 用口语点名**哪一条**没定位到；
- 状态迁移严格走 ``types.VALID_TRANSITIONS``，非法组合直接拒绝；
- 同 key 幂等返回同一 request_no；内容变更（新 key）产生修订版，
  内部 ``revisions`` 保留**前版 payload + receipt**；
- 出站 4xx（``submit_fn`` 抛错）不推进到 accepted，回执也不会被记录。
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Union

from ..events import StateTransition, SubmitReceipt
from ..ingest.consult_client import Receipt
from ..types import (
    APP_ACCEPTED,
    APP_DRAFT,
    APP_REJECTED,
    APP_SUBMITTED,
    VALID_TRANSITIONS,
    EvidenceItem,
)

__all__ = [
    "Receipt",
    "GateError",
    "InvalidTransition",
    "check_gate",
    "SubmissionFlow",
]


class GateError(Exception):
    """提交闸门未通过。``reasons`` 为口语化的逐条原因。"""

    def __init__(self, reasons: Union[str, Sequence[str]]) -> None:
        self.reasons = [reasons] if isinstance(reasons, str) else list(reasons)
        super().__init__("；".join(self.reasons))


class InvalidTransition(ValueError):
    """非法业务状态迁移。"""


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _label(item: EvidenceItem) -> str:
    """在口语原因中点名一条证据：doc_id + 短结论，避免贴大段原文。"""
    claim = str(item.claim or "").strip()[:16]
    return f"{item.doc_id}：{claim}" if claim else item.doc_id


def _verified(item: EvidenceItem, verify_results: Mapping[str, bool]) -> bool:
    """按 quote_hash / doc_id / 复合定位串任一命中 True 即视为回查通过。"""
    candidates = [item.quote_hash, item.doc_id]
    offset = item.offset or {}
    if item.doc_id and offset.get("start") is not None and offset.get("end") is not None:
        candidates.append(
            f"{item.source}|{item.doc_id}|{offset['start']}|{offset['end']}"
        )
    for key in candidates:
        if key and bool(verify_results.get(key)):
            return True
    return False


def check_gate(
    selected: Sequence[EvidenceItem],
    verify_results: Mapping[str, bool],
    idempotency: str,
) -> Dict[str, Any]:
    """三道提交闸门。任一未过，抛 ``GateError(reasons)``；全过返回判定字典。"""
    reasons: List[str] = []

    # 闸门一：至少勾选一条
    if not selected:
        reasons.append("一项证据都还没勾选，先勾几条再提交吧。")

    # 闸门二：勾中的全部回查定位成功，逐条点名未定位的那条
    for item in selected or []:
        if not _verified(item, verify_results):
            reasons.append(f"「{_label(item)}」这条还没定位到原文，先修好引用再来。")

    # 闸门三：幂等键可算（由 visit_no / mdt_slot / chief_complaint 算出）
    if not isinstance(idempotency, str) or not idempotency.strip():
        reasons.append("幂等键算不出来，提交先缓一缓。")

    if reasons:
        raise GateError(reasons)

    return {
        "ok": True,
        "reasons": [],
        "idempotency": idempotency,
        "verified": len(selected),
    }


class SubmissionFlow:
    """人工确认后的提交流程。持有状态机、幂等表与修订存档。"""

    def __init__(
        self,
        assemble_fn: Callable[..., Dict[str, Any]],
        submit_fn: Callable[[Dict[str, Any], str], Receipt],
        audit_sink: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        self.assemble_fn = assemble_fn
        self.submit_fn = submit_fn
        self.audit_sink = audit_sink

        self.state: str = APP_DRAFT
        #: 修订存档：每项为 {"payload": 前版载荷, "receipt": 前版回执, ...}
        self.revisions: List[Dict[str, Any]] = []
        self._receipts: Dict[str, Receipt] = {}
        self._latest_key: Optional[str] = None
        self._latest_payload: Optional[Dict[str, Any]] = None
        self._latest_receipt: Optional[Receipt] = None

    # ---- 状态机 ----
    def transition(self, current: str, target: str) -> str:
        """按 ``VALID_TRANSITIONS`` 迁移；非法组合抛 ``InvalidTransition``。"""
        allowed = VALID_TRANSITIONS.get(current, ())
        if target not in allowed:
            shown = "、".join(allowed) if allowed else "无后续状态"
            raise InvalidTransition(
                f"非法状态迁移：{current} → {target}（{current} 只能迁往：{shown}）"
            )
        self.state = target
        if self.audit_sink is not None:
            self.audit_sink.append(
                StateTransition(
                    entity="consult_request", from_state=current, to_state=target
                ).to_dict()
            )
        return target

    # ---- 提交 ----
    def submit(self, payload: Dict[str, Any], idempotency_key: str) -> Receipt:
        """提交载荷并返回回执。

        出站 ``submit_fn`` 抛错（如 4xx）原样上抛，且不记回执、不推进状态。
        同 key 重提仍会调用一次 ``submit_fn``（交由幂等键去重），
        但返回首次回执，保证 request_no 稳定；新 key 则把前版存档为修订。
        """
        if not isinstance(idempotency_key, str) or not idempotency_key.strip():
            raise GateError(["幂等键算不出来，提交先缓一缓。"])

        try:
            fresh = self.submit_fn(payload, idempotency_key)
        except Exception as exc:
            if self.audit_sink is not None:
                self.audit_sink.append(
                    {
                        "who": "submit",
                        "when": _now(),
                        "action": "submit_failed",
                        "kind": str(getattr(exc, "kind", "error")),
                        "detail": "提交失败，状态未推进",
                    }
                )
            raise

        # 同 key 幂等：不算修订、不重复推进，request_no 取首次回执。
        if idempotency_key in self._receipts:
            return self._receipts[idempotency_key]

        # 新 key = 内容变更：前版进修订存档。
        if self._latest_receipt is not None:
            self.revisions.append(
                {
                    "payload": self._latest_payload,
                    "receipt": self._latest_receipt,
                    "idempotency_key": self._latest_key,
                }
            )

        self._receipts[idempotency_key] = fresh
        self._latest_key = idempotency_key
        self._latest_payload = payload
        self._latest_receipt = fresh

        # 仅草稿态发起提交；回执状态决定 accepted / rejected。
        if self.state == APP_DRAFT:
            self.transition(APP_DRAFT, APP_SUBMITTED)
        status = str(getattr(fresh, "status", "") or "")
        if self.state == APP_SUBMITTED:
            if status == APP_ACCEPTED:
                self.transition(APP_SUBMITTED, APP_ACCEPTED)
            elif status == APP_REJECTED:
                self.transition(APP_SUBMITTED, APP_REJECTED)

        if self.audit_sink is not None:
            self.audit_sink.append(
                SubmitReceipt(
                    request_no=str(getattr(fresh, "request_no", "")),
                    accepted_at=str(getattr(fresh, "accepted_at", "")),
                    status=status,
                ).to_dict()
            )
        return fresh
