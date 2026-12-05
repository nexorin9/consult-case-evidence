"""跨源事件归并：同事件并出处，同名不同次不并，歧义显式标记。"""

from __future__ import annotations

from consult_evidence.merge.merge import merge_events
from consult_evidence.types import (
    BASIS_NARRATED,
    BASIS_REPORTED,
    BASIS_SAMPLED,
    MergedEvent,
    SourceRef,
)


def _event(
    indicator: str,
    time: str,
    source: str,
    doc_id: str,
    *,
    unit: str = "μmol/L",
    value: str = "88",
) -> MergedEvent:
    basis = { "EMR": BASIS_NARRATED, "LIS": BASIS_SAMPLED, "RIS": BASIS_REPORTED }[source]
    return MergedEvent(
        event_key=f"{indicator}::{time}",
        time=time,
        time_basis=basis,
        sources=[SourceRef(source, doc_id, (0, 10), f"hash-{doc_id}")],
        values=[{"item_code": indicator, "value": value, "unit": unit, "time": time}],
        summary=f"{source} 记录",
    )


def test_same_event_across_sources_merges_keeping_all_provenance() -> None:
    """同一临床事件跨 EMR/LIS/RIS：并成一条，三侧 doc_id/offset 全留。"""
    t = "2024-05-01T08:00:00"
    events = [
        _event("肌酐", t, "EMR", "E1"),
        _event("肌酐", t, "LIS", "L1"),
        _event("肌酐", t, "RIS", "R1"),
    ]
    merged = merge_events(events)
    assert len(merged) == 1, f"同事件未并成一条：{len(merged)}"
    doc_ids = {ref.doc_id for ref in merged[0].sources}
    assert doc_ids == {"E1", "L1", "R1"}
    srcs = {ref.source for ref in merged[0].sources}
    assert srcs == {"EMR", "LIS", "RIS"}
    assert all(ref.offset == (0, 10) for ref in merged[0].sources)
    assert len(merged[0].values) == 3, "并事件时每侧取值都要留下"
    assert not any("unmerged" in t for t in merged[0].tags)


def test_same_indicator_two_admissions_stay_separate() -> None:
    """两次住院的同名指标时间差远大于 1 天，必须保持两个独立事件。"""
    events = [
        _event("肌酐", "2024-01-10T08:00:00", "EMR", "E1"),
        _event("肌酐", "2024-06-15T08:00:00", "LIS", "L2"),
    ]
    merged = merge_events(events)
    assert len(merged) == 2, f"不同次住院被错并：{len(merged)}"
    assert {e.sources[0].doc_id for e in merged} == {"E1", "L2"}


def test_one_to_many_is_marked_not_silently_merged() -> None:
    """一个 EMR 事件对上两条 LIS 结果，无法一一对应 -> 标 one_to_many 等人工。"""
    t = "2024-05-01T08:00:00"
    events = [
        _event("肌酐", t, "EMR", "E1"),
        _event("肌酐", t, "LIS", "L1", value="88"),
        _event("肌酐", t, "LIS", "L2", value="92"),
    ]
    merged = merge_events(events)
    assert len(merged) == 3, "一对多不能并成一条"
    assert all("one_to_many" in e.tags for e in merged), [e.tags for e in merged]


def test_unmatched_event_is_marked_unmerged() -> None:
    """没有任何跨源匹配的事件标 unmerged。"""
    merged = merge_events([_event("血钾", "2024-05-01T08:00:00", "EMR", "E1")])
    assert len(merged) == 1
    assert "unmerged" in merged[0].tags


def test_merge_does_not_mutate_inputs() -> None:
    """归并只读入参，不在原事件上偷偷打标。"""
    events = [
        _event("肌酐", "2024-05-01T08:00:00", "EMR", "E1"),
        _event("肌酐", "2024-05-01T08:00:00", "LIS", "L1"),
    ]
    merge_events(events)
    assert all(e.tags == [] for e in events)
