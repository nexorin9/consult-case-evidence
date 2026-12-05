"""写回组装：字段对齐、悬空引用报错、未确认排除、claim 截断 200 字。"""

from __future__ import annotations

import pytest

from consult_evidence.types import (
    STATUS_CONFIRMED,
    STATUS_PENDING,
    STATUS_SUBMITTED,
    EvidenceItem,
)
from consult_evidence.writeback.assemble import AssemblyError, build_payload


def _item(
    claim: str = "结论：某项指标异常",
    *,
    status: str = STATUS_CONFIRMED,
    doc_id: str = "emr-001",
    quote_hash: str = "hash-0001",
    source: str = "EMR",
    offset: dict | None = None,
) -> EvidenceItem:
    """构造确认态证据条目；结构完整，可直接进载荷。"""
    return EvidenceItem(
        claim=claim,
        source=source,
        doc_id=doc_id,
        offset=offset if offset is not None else {"start": 10, "end": 26},
        quote_hash=quote_hash,
        status=status,
    )


def _payload(items, agenda_topics=None):
    return build_payload(
        "PAT-001", "V-2026-001", "MDT-AM", "反复头痛待查", items, agenda_topics
    )


# ---- 字段与 spec 逐项一致 ----

def test_payload_top_level_fields_match_spec() -> None:
    payload = _payload([_item()])
    assert set(payload) == {
        "patient_ref", "visit_no", "mdt_slot", "chief_complaint", "agenda", "evidence_refs"
    }
    assert payload["patient_ref"] == "PAT-001"
    assert payload["visit_no"] == "V-2026-001"
    assert payload["mdt_slot"] == "MDT-AM"
    assert payload["chief_complaint"] == "反复头痛待查"


def test_evidence_ref_shape_and_offset_match_spec() -> None:
    item = _item(doc_id="lis-009", source="LIS", quote_hash="abc123")
    payload = _payload([item])
    assert len(payload["evidence_refs"]) == 1
    ref = payload["evidence_refs"][0]
    assert ref["source"] == "LIS"
    assert ref["doc_id"] == "lis-009"
    assert ref["offset"] == {"start": 10, "end": 26}
    assert ref["quote_hash"] == "abc123"
    # spec 要求的四个字段全部存在
    assert {"source", "doc_id", "offset", "quote_hash"} <= set(ref)


def test_agenda_topic_shape() -> None:
    payload = _payload([_item()], ["诊断依据"])
    assert len(payload["agenda"]) == 1
    entry = payload["agenda"][0]
    assert set(entry) == {"topic", "evidence_refs"}
    assert entry["topic"] == "诊断依据"
    assert entry["evidence_refs"] == ["hash-0001"]


# ---- 只装 confirmed + structurally_valid ----

def test_unconfirmed_items_are_excluded() -> None:
    confirmed = _item(doc_id="confirmed-1", quote_hash="h1")
    pending = _item(doc_id="pending-1", quote_hash="h2", status=STATUS_PENDING)
    submitted = _item(doc_id="submitted-1", quote_hash="h3", status=STATUS_SUBMITTED)
    payload = _payload([pending, confirmed, submitted])
    assert [r["doc_id"] for r in payload["evidence_refs"]] == ["confirmed-1"]


def test_structurally_invalid_confirmed_items_are_excluded() -> None:
    good = _item(doc_id="good", quote_hash="h-good")
    no_hash = _item(doc_id="no-hash", quote_hash="")
    bad_offset = _item(doc_id="bad-offset", offset={"start": 30, "end": 10})
    payload = _payload([good, no_hash, bad_offset])
    assert [r["doc_id"] for r in payload["evidence_refs"]] == ["good"]


def test_no_confirmed_items_yields_empty_refs() -> None:
    payload = _payload([_item(status=STATUS_PENDING)])
    assert payload["evidence_refs"] == []
    # 无确认证据时，字符串话题也没有可引用的 ID
    assert _payload([_item(status=STATUS_PENDING)], ["x"])["agenda"][0]["evidence_refs"] == []


# ---- claim 截断，不复制大段原文 ----

def test_long_claim_is_truncated_to_200_chars() -> None:
    long_claim = "原" * 500
    payload = _payload([_item(claim=long_claim)])
    stored = payload["evidence_refs"][0]["claim"]
    assert len(stored) == 200
    assert stored == long_claim[:200]


def test_short_claim_is_preserved_and_original_item_unchanged() -> None:
    item = _item(claim="短结论")
    payload = _payload([item])
    assert payload["evidence_refs"][0]["claim"] == "短结论"
    assert item.claim == "短结论", "组装不得修改入参条目"


# ---- agenda 引用悬空检测 ----

def test_dangling_agenda_ref_raises_and_names_it() -> None:
    item = _item(doc_id="real-doc", quote_hash="real-hash")
    with pytest.raises(AssemblyError) as exc:
        _payload([item], [{"topic": "诊断依据", "evidence_refs": ["no-such-ref"]}])
    assert "no-such-ref" in str(exc.value), "错误消息必须点名悬空引用"
    assert exc.value.dangling == "no-such-ref"


def test_dangling_ref_in_second_topic_raises() -> None:
    item = _item(doc_id="real-doc", quote_hash="real-hash")
    with pytest.raises(AssemblyError, match="悬空引用|bad-ref"):
        _payload(
            [item],
            [
                {"topic": "合法", "evidence_refs": ["real-hash"]},
                {"topic": "越界", "evidence_refs": ["bad-ref"]},
            ],
        )


def test_valid_explicit_agenda_refs_are_kept() -> None:
    item = _item(doc_id="real-doc", quote_hash="real-hash")
    payload = _payload(
        [item],
        [{"topic": "依据一", "evidence_refs": ["real-hash", "real-doc"]}],
    )
    assert payload["agenda"][0]["evidence_refs"] == ["real-hash", "real-doc"]


def test_agenda_ref_by_full_object_quote_hash_is_accepted() -> None:
    item = _item(doc_id="real-doc", quote_hash="real-hash")
    ref_obj = {"source": "EMR", "doc_id": "real-doc", "offset": {"start": 10, "end": 26}, "quote_hash": "real-hash"}
    payload = _payload([item], [{"topic": "t", "evidence_refs": [ref_obj]}])
    assert payload["agenda"][0]["evidence_refs"] == [ref_obj]


def test_empty_agenda_when_no_topics_given() -> None:
    assert _payload([_item()])["agenda"] == []
