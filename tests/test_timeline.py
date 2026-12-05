"""时间轴：升序、口径留痕、失败源留白、时间断层提示。"""

from __future__ import annotations

from consult_evidence.merge.timeline import assemble_timeline
from consult_evidence.types import BASIS_NARRATED, BASIS_SAMPLED, MergedEvent, SourceRef


def _event(time: str, raw: str, basis: str, source: str, doc_id: str, summary: str) -> MergedEvent:
    return MergedEvent(
        event_key=f"肌酐::{time}",
        time=time,
        time_basis=basis,
        sources=[SourceRef(source, doc_id, (0, 8))],
        values=[{"item_code": "肌酐", "value": "88", "unit": "μmol/L", "raw_time": raw}],
        summary=summary,
    )


def test_entries_sorted_ascending_and_keep_raw_time_and_basis() -> None:
    """真实条目按归一时间升序，逐条保留 raw_time 与 time_basis。"""
    events = [
        _event("2024-05-20T08:00:00", "2024/05/20 08:00", BASIS_SAMPLED, "LIS", "L3", "第三次"),
        _event("2024-01-01T08:00:00", "2024/01/01 08:00", BASIS_NARRATED, "EMR", "E1", "第一次"),
        _event("2024-01-20T08:00:00", "2024/01/20 08:00", BASIS_SAMPLED, "LIS", "L2", "第二次"),
    ]
    entries = assemble_timeline(events)
    assert [e.time for e in entries] == [
        "2024-01-01T08:00:00",
        "2024-01-20T08:00:00",
        "2024-05-20T08:00:00",
    ]
    assert entries[0].raw_time == "2024/01/01 08:00"
    assert entries[0].time_basis == BASIS_NARRATED
    assert entries[2].raw_time == "2024/05/20 08:00"
    assert entries[2].time_basis == BASIS_SAMPLED


def test_failed_source_inserts_non_selectable_blank_with_reason() -> None:
    """单源失败插留白条目，带原因且不可选；成功源条目不受影响。"""
    events = [
        _event("2024-01-01T08:00:00", "2024/01/01 08:00", BASIS_NARRATED, "EMR", "E1", "第一次"),
        _event("2024-01-20T08:00:00", "2024/01/20 08:00", BASIS_SAMPLED, "LIS", "L2", "第二次"),
    ]
    entries = assemble_timeline(events, {"LIS": "failed", "LIS_reason": "LIS 接口 5xx"})
    blanks = [e for e in entries if e.blank]
    assert len(blanks) == 1
    assert blanks[0].source == "LIS"
    assert "5xx" in blanks[0].blank_reason
    assert blanks[0].selectable is False
    # 其他源条目保持不变
    real = [e for e in entries if not e.blank]
    assert len(real) == 2
    assert all(e.selectable is True for e in real)
    assert all("5xx" not in e.summary for e in real)
    assert [s.doc_id for e in real for s in e.sources] == ["E1", "L2"]


def test_time_gap_over_30_days_appends_hint() -> None:
    """相邻两条间隔超过 30 天 -> 较晚条目摘要追加断层提示。"""
    events = [
        _event("2024-01-01T08:00:00", "2024/01/01", BASIS_NARRATED, "EMR", "E1", "早"),
        _event("2024-01-20T08:00:00", "2024/01/20", BASIS_SAMPLED, "LIS", "L2", "中"),
        _event("2024-05-20T08:00:00", "2024/05/20", BASIS_SAMPLED, "LIS", "L3", "晚"),
    ]
    entries = assemble_timeline(events)
    assert "该时段无" in entries[2].summary and "源记录" in entries[2].summary
    assert "该时段无" not in entries[1].summary, "19 天间隔不该提示断层"
