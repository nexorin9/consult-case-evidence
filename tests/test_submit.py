"""提交闸门与流程：三闸门、非法转换、同 key 幂等、修订保留、4xx 不推进。"""

from __future__ import annotations

import pytest

from consult_evidence.ingest.consult_client import ConsultSubmitError
from consult_evidence.types import (
    APP_ACCEPTED,
    APP_DRAFT,
    APP_REJECTED,
    APP_SUBMITTED,
    STATUS_CONFIRMED,
    EvidenceItem,
)
from consult_evidence.writeback.submit import (
    GateError,
    InvalidTransition,
    Receipt,
    SubmissionFlow,
    check_gate,
)


def _item(doc_id: str = "emr-001", claim: str = "结论：指标异常") -> EvidenceItem:
    return EvidenceItem(
        claim=claim,
        source="EMR",
        doc_id=doc_id,
        offset={"start": 0, "end": 8},
        quote_hash=f"hash-{doc_id}",
        status=STATUS_CONFIRMED,
    )


def _receipt(no: str, status: str = APP_ACCEPTED) -> Receipt:
    return Receipt(request_no=no, accepted_at="2026-11-09T10:00:00+08:00", status=status)


def _flow(submit_fn, audit_sink=None):
    return SubmissionFlow(assemble_fn=lambda *a, **k: {}, submit_fn=submit_fn, audit_sink=audit_sink)


# ---- 闸门一：至少一条 ----

def test_gate_requires_at_least_one_selected() -> None:
    with pytest.raises(GateError) as exc:
        check_gate([], {}, "idem-123")
    assert any("勾选" in r for r in exc.value.reasons)
    assert exc.value.reasons, "reasons 不得为空"


# ---- 闸门二：全部回查定位成功，点名未定位的那条 ----

def test_gate_names_the_unverified_item() -> None:
    good = _item("good-doc", "结论：已定位")
    bad = _item("bad-doc", "结论：没定位到")
    with pytest.raises(GateError) as exc:
        check_gate([good, bad], {good.quote_hash: True}, "idem-123")
    joined = " ".join(exc.value.reasons)
    assert "bad-doc" in joined, "口语原因必须点名未定位的条目"
    assert "没定位到" not in joined or "bad-doc" in joined
    assert "good-doc" not in joined, "已定位的条目不应被点名"


def test_gate_accepts_doc_id_keyed_verification() -> None:
    item = _item()
    result = check_gate([item], {item.doc_id: True}, "idem-123")
    assert result["ok"] is True
    assert result["verified"] == 1


def test_gate_all_verified_passes() -> None:
    items = [_item("a"), _item("b")]
    result = check_gate(
        items, {items[0].quote_hash: True, items[1].quote_hash: True}, "idem-xyz"
    )
    assert result == {"ok": True, "reasons": [], "idempotency": "idem-xyz", "verified": 2}


# ---- 闸门三：幂等键可算 ----

@pytest.mark.parametrize("bad_key", ["", "   ", None])
def test_gate_requires_computable_idempotency(bad_key) -> None:  # type: ignore[arg-type]
    with pytest.raises(GateError) as exc:
        check_gate([_item()], {_item().quote_hash: True}, bad_key)
    assert any("幂等键" in r for r in exc.value.reasons)


def test_gate_collects_all_reasons_at_once() -> None:
    # 无勾选 + 幂等键缺失 → 两条原因一次性给出
    with pytest.raises(GateError) as exc:
        check_gate([], {}, "")
    assert len(exc.value.reasons) == 2


# ---- 状态机：合法与非法转换 ----

def test_illegal_transition_raises() -> None:
    flow = _flow(lambda payload, key: _receipt("R1"))
    with pytest.raises(InvalidTransition) as exc:
        flow.transition(APP_DRAFT, APP_ACCEPTED)
    assert "非法状态迁移" in str(exc.value)
    assert flow.state == APP_DRAFT, "非法转换不得改变状态"


def test_illegal_transition_from_terminal_state() -> None:
    flow = _flow(lambda payload, key: _receipt("R1"))
    with pytest.raises(InvalidTransition):
        flow.transition(APP_ACCEPTED, APP_SUBMITTED)
    with pytest.raises(InvalidTransition):
        flow.transition(APP_REJECTED, APP_SUBMITTED)


def test_valid_transition_sequence() -> None:
    flow = _flow(lambda payload, key: _receipt("R1"))
    assert flow.transition(APP_DRAFT, APP_SUBMITTED) == APP_SUBMITTED
    assert flow.transition(APP_SUBMITTED, APP_ACCEPTED) == APP_ACCEPTED
    assert flow.state == APP_ACCEPTED


# ---- 同 key 幂等 ----

def test_same_key_returns_same_request_no() -> None:
    calls = []

    def submit_fn(payload, key):
        calls.append(key)
        return _receipt("REQ-SAME")  # submit_fn 保证同 key 同 request_no

    flow = _flow(submit_fn)
    r1 = flow.submit({"v": 1}, "key-A")
    r2 = flow.submit({"v": 1}, "key-A")
    assert r1.request_no == r2.request_no == "REQ-SAME"
    assert len(calls) == 2, "同 key 重提仍调用出站，由幂等键去重"
    assert flow.revisions == [], "同 key 不是内容变更，不产生修订"


# ---- 新 key = 修订，保留前版 ----

def test_new_key_creates_revision_keeping_previous_payload_and_receipt() -> None:
    issued = iter(["REQ-1", "REQ-2"])

    def submit_fn(payload, key):
        return _receipt(next(issued))

    flow = _flow(submit_fn)
    p1 = {"claim": "v1"}
    r1 = flow.submit(p1, "key-1")
    p2 = {"claim": "v2"}
    r2 = flow.submit(p2, "key-2")

    assert r1.request_no == "REQ-1"
    assert r2.request_no == "REQ-2"
    assert len(flow.revisions) == 1
    prior = flow.revisions[0]
    assert prior["payload"] == p1
    assert prior["receipt"].request_no == "REQ-1"
    assert prior["idempotency_key"] == "key-1"
    # 修订后前版载荷未被覆盖
    assert p1 == {"claim": "v1"}


def test_two_revisions_keep_both_prior_versions() -> None:
    nums = iter(["REQ-1", "REQ-2", "REQ-3"])
    flow = _flow(lambda payload, key: _receipt(next(nums)))
    flow.submit({"v": 1}, "k1")
    flow.submit({"v": 2}, "k2")
    flow.submit({"v": 3}, "k3")
    assert [r["payload"]["v"] for r in flow.revisions] == [1, 2]
    assert [r["receipt"].request_no for r in flow.revisions] == ["REQ-1", "REQ-2"]


# ---- 4xx 不推进 accepted ----

def test_4xx_does_not_advance_to_accepted() -> None:
    def submit_fn(payload, key):
        raise ConsultSubmitError("4xx", "会诊系统拒绝", retryable=False)

    flow = _flow(submit_fn)
    with pytest.raises(ConsultSubmitError):
        flow.submit({"v": 1}, "key-1")

    assert flow.state == APP_DRAFT, "4xx 失败不得推进到 accepted"
    assert flow.revisions == [], "失败不产生修订存档"
    assert flow._latest_receipt is None, "失败不记回执"


def test_retryable_failure_then_success_advances_state() -> None:
    attempts = {"n": 0}

    def submit_fn(payload, key):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise ConsultSubmitError("5xx", "暂时不可用", retryable=True)
        return _receipt("REQ-OK")

    audit: list = []
    flow = _flow(submit_fn, audit_sink=audit)
    with pytest.raises(ConsultSubmitError):
        flow.submit({"v": 1}, "key-1")
    assert flow.state == APP_DRAFT

    receipt = flow.submit({"v": 1}, "key-1")
    assert receipt.request_no == "REQ-OK"
    assert flow.state == APP_ACCEPTED
    assert any(e.get("kind") == "5xx" for e in audit), "失败应留审计痕迹"


def test_rejected_receipt_goes_to_rejected_not_accepted() -> None:
    flow = _flow(lambda payload, key: _receipt("REQ-R", status=APP_REJECTED))
    flow.submit({"v": 1}, "key-1")
    assert flow.state == APP_REJECTED
    assert flow.state != APP_ACCEPTED


def test_submit_emits_receipt_audit_event() -> None:
    audit: list = []
    flow = _flow(lambda payload, key: _receipt("REQ-A"), audit_sink=audit)
    flow.submit({"v": 1}, "key-1")
    assert any(e.get("kind") == "submit_receipt" for e in audit)
