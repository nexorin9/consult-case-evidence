"""证据数据模型：re-export、字段齐备、可勾选筛选与无效证据异常。"""

from __future__ import annotations

import pytest

from consult_evidence.evidence.model import (
    EvidenceItem,
    InvalidEvidence,
    selectable_items,
)
from consult_evidence.types import EvidenceItem as TypesEvidenceItem
from consult_evidence.types import STATUS_CONFIRMED, STATUS_PENDING


def _valid_item(**overrides) -> EvidenceItem:
    base = dict(
        claim="患者主诉头痛，给予药物治疗",
        source="EMR",
        doc_id="emr-001",
        offset={"start": 4, "end": 12},
        quote_hash="abc123hash",
        confidence=0.9,
        time="2026-01-01T08:00:00",
        time_basis="narrated",
    )
    base.update(overrides)
    return EvidenceItem(**base)


def test_reexport_is_same_class_as_types() -> None:
    """model.EvidenceItem 必须就是 types.EvidenceItem，不能另起一份定义。"""
    assert EvidenceItem is TypesEvidenceItem


def test_invalid_evidence_is_value_error() -> None:
    assert issubclass(InvalidEvidence, ValueError)


def test_fields_complete_in_to_dict() -> None:
    item = _valid_item(status=STATUS_CONFIRMED, draft=False)
    data = item.to_dict()
    for key in (
        "claim", "source", "doc_id", "offset", "quote_hash", "confidence",
        "conflicts", "status", "selectable", "reason", "time", "time_basis",
        "draft",
    ):
        assert key in data, f"to_dict 缺字段 {key}"
    assert data["status"] == STATUS_CONFIRMED
    assert data["selectable"] is True
    assert data["draft"] is False


def test_structurally_valid_conditions() -> None:
    """缺 quote_hash 或 offset 倒挂/零长都判为结构无效。"""
    assert _valid_item().structurally_valid() is True
    assert _valid_item(quote_hash="").structurally_valid() is False
    assert _valid_item(offset={"start": 10, "end": 10}).structurally_valid() is False
    assert _valid_item(offset={"start": 12, "end": 4}).structurally_valid() is False
    assert _valid_item(offset={}).structurally_valid() is False


def test_ref_uses_offset_and_hash() -> None:
    ref = _valid_item().ref()
    assert ref.source == "EMR"
    assert ref.doc_id == "emr-001"
    assert ref.offset == (4, 12)
    assert ref.quote_hash == "abc123hash"


def test_selectable_items_filters_both_gates() -> None:
    good = _valid_item(doc_id="good")
    unselectable = _valid_item(doc_id="unselectable", selectable=False)
    no_hash = _valid_item(doc_id="no-hash", quote_hash="")
    bad_offset = _valid_item(doc_id="bad-offset", offset={"start": 9, "end": 3})

    result = selectable_items([good, unselectable, no_hash, bad_offset])

    assert [it.doc_id for it in result] == ["good"]
    assert result[0] is good


def test_selectable_items_empty_when_none_qualify() -> None:
    items = [
        _valid_item(doc_id="a", selectable=False),
        _valid_item(doc_id="b", quote_hash=""),
    ]
    assert selectable_items(items) == []


def test_selectable_items_does_not_mutate_input() -> None:
    item = _valid_item(selectable=False)
    before = item.selectable
    selectable_items([item])
    assert item.selectable is before
