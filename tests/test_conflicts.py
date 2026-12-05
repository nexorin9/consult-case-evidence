"""冲突检测：三类硬冲突两侧出处齐全，信息不足只标复核。"""

from __future__ import annotations

from consult_evidence.merge.conflicts import detect_conflicts
from consult_evidence.types import SourceRef


def _ref(source: str, doc_id: str) -> SourceRef:
    return SourceRef(source, doc_id, (0, 20), f"hash-{doc_id}")


def test_unit_mismatch_carries_both_values_and_both_provenance() -> None:
    """同指标不同单位：硬冲突，两侧 value/unit/文档号齐全。"""
    values = [
        {"item_code": "CREA", "value": "1.2", "unit": "mg/dL", "source": "EMR", "doc_id": "E1"},
        {"item_code": "CREA", "value": "106", "unit": "μmol/L", "source": "LIS", "doc_id": "L1"},
    ]
    conflicts = detect_conflicts(values, [_ref("EMR", "E1"), _ref("LIS", "L1")])
    hits = [c for c in conflicts if c.kind == "unit_mismatch"]
    assert len(hits) == 1
    c = hits[0]
    assert c.needs_review is False
    assert {c.left["provenance"]["doc_id"], c.right["provenance"]["doc_id"]} == {"E1", "L1"}
    assert c.left["unit"] == "mg/dL" and c.right["unit"] == "μmol/L"
    assert {s.doc_id for s in c.sources} == {"E1", "L1"}
    assert {s.source for s in c.sources} == {"EMR", "LIS"}


def test_time_field_reported_before_sampled() -> None:
    """报告时间早于采样时间：time_field 硬冲突，两侧出处齐全。"""
    values = [
        {
            "item_code": "CREA",
            "value": "106",
            "unit": "μmol/L",
            "sampled_at": "2024-05-02T08:00:00",
            "source": "LIS",
            "doc_id": "L1",
        },
        {
            "item_code": "CREA",
            "value": "报告",
            "unit": "μmol/L",
            "reported_at": "2024-05-01T10:00:00",
            "source": "RIS",
            "doc_id": "R1",
        },
    ]
    conflicts = detect_conflicts(values, [_ref("LIS", "L1"), _ref("RIS", "R1")])
    hits = [c for c in conflicts if c.kind == "time_field"]
    assert len(hits) == 1
    c = hits[0]
    assert c.needs_review is False
    assert c.left["field"] == "sampled_at" and c.right["field"] == "reported_at"
    assert {s.doc_id for s in c.sources} == {"L1", "R1"}
    assert "早于" in c.explanation


def test_narrated_says_yesterday_but_sample_three_days_earlier() -> None:
    """叙述说相对时间词、采样早 3 天：narrated_vs_sampled，只陈述差异。"""
    values = [
        {
            "value": "较昨日升高",
            "text": "肌酐较昨日明显升高",
            "basis": "narrated",
            "time": "2024-05-04T08:00:00",
            "source": "EMR",
            "doc_id": "E1",
        },
        {
            "item_code": "CREA",
            "value": "106",
            "unit": "μmol/L",
            "sampled_at": "2024-05-01T08:00:00",
            "source": "LIS",
            "doc_id": "L1",
        },
    ]
    conflicts = detect_conflicts(values, [_ref("EMR", "E1"), _ref("LIS", "L1")])
    hits = [c for c in conflicts if c.kind == "narrated_vs_sampled"]
    assert len(hits) == 1
    c = hits[0]
    assert c.needs_review is False
    assert {s.doc_id for s in c.sources} == {"E1", "L1"}
    assert "3 天" in c.explanation
    assert "临床判断" in c.explanation, "解释需点明不下临床判断"


def test_insufficient_information_yields_needs_review_not_hard_conflict() -> None:
    """信息不足：needs_review 类、needs_review=True，不作硬判。"""
    values = [
        {"item_code": "CREA", "value": "1.2", "unit": "mg/dL", "source": "EMR", "doc_id": "E1"},
        {"item_code": "CREA", "value": "", "unit": "μmol/L", "source": "LIS", "doc_id": "L1"},
    ]
    conflicts = detect_conflicts(values, [_ref("EMR", "E1"), _ref("LIS", "L1")])
    assert not any(c.kind == "unit_mismatch" for c in conflicts), "信息不足不该硬判单位冲突"
    reviews = [c for c in conflicts if c.needs_review]
    assert reviews and all(c.kind == "needs_review" for c in reviews)
    assert {s.doc_id for s in reviews[0].sources} == {"E1", "L1"}


def test_no_conflict_when_units_match() -> None:
    """同指标同单位、无时间矛盾 -> 不误报。"""
    values = [
        {"item_code": "K", "value": "4.0", "unit": "mmol/L", "source": "EMR", "doc_id": "E1"},
        {"item_code": "K", "value": "4.1", "unit": "mmol/L", "source": "LIS", "doc_id": "L1"},
    ]
    assert detect_conflicts(values, [_ref("EMR", "E1"), _ref("LIS", "L1")]) == []
