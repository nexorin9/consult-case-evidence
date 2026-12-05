"""出处回查：通过路径、五类边界的可读失败原因、批量降级标记。"""

from __future__ import annotations

from consult_evidence.evidence.quote import quote_hash
from consult_evidence.evidence.verify import (
    compute_quote_hash,
    mark_unselectable,
    verify_quote_at,
)
from consult_evidence.types import EvidenceItem, STATUS_PENDING

DOC = "第一段：患者主诉头痛。\n第二段：给予药物治疗。"
DOC_ID = "emr-001"
FRAGMENT = "患者主诉头痛"


def _item(fragment: str = FRAGMENT, *, doc: str = DOC, **overrides) -> EvidenceItem:
    """按片段在原文中的位置构造条目，指纹取原文真实值（通过场景）。"""
    start = doc.index(fragment)
    end = start + len(fragment)
    fields = dict(
        claim=f"结论：{fragment}",
        source="EMR",
        doc_id=DOC_ID,
        offset={"start": start, "end": end},
        quote_hash=compute_quote_hash(doc, start, end),
        status=STATUS_PENDING,
    )
    fields.update(overrides)
    return EvidenceItem(**fields)


def _assert_fail(reason: str, keyword: str) -> None:
    assert isinstance(reason, str)
    assert len(reason.strip()) > 0, "失败必须给出可读原因"
    assert keyword in reason, f"原因 {reason!r} 应包含关键字 {keyword!r}"


def test_compute_quote_hash_reuses_quote_module() -> None:
    start = DOC.index(FRAGMENT)
    end = start + len(FRAGMENT)
    assert compute_quote_hash(DOC, start, end) == quote_hash(FRAGMENT)


def test_verify_pass_returns_true_and_empty_reason() -> None:
    item = _item()
    assert verify_quote_at({DOC_ID: DOC}, item) == (True, "")


def test_boundary_offset_empty() -> None:
    """offset 为空：零长区间，不抛异常。"""
    item = _item(offset={"start": 4, "end": 4})
    ok, reason = verify_quote_at({DOC_ID: DOC}, item)
    assert ok is False
    _assert_fail(reason, "offset 为空")


def test_boundary_offset_out_of_range() -> None:
    """offset 越界：起点落在原文长度之外。"""
    item = _item(offset={"start": len(DOC) + 5, "end": len(DOC) + 10})
    ok, reason = verify_quote_at({DOC_ID: DOC}, item)
    assert ok is False
    _assert_fail(reason, "越界")


def test_boundary_beyond_paragraph() -> None:
    """越段落边界：区间跨过换行，指纹即使正确也不可勾选。"""
    start = DOC.index("头痛")
    end = DOC.index("给予") + 2
    cross = DOC[start:end]
    assert "\n" in cross  # 前置校验：确实横跨两个段落
    item = _item(
        "头痛",
        offset={"start": start, "end": end},
        quote_hash=compute_quote_hash(DOC, start, end),
    )
    ok, reason = verify_quote_at({DOC_ID: DOC}, item)
    assert ok is False
    _assert_fail(reason, "段落边界")


def test_boundary_text_replaced() -> None:
    """原文被替换：偏移仍有效，但区间指纹与记录不一致。"""
    item = _item()
    start = item.offset["start"]
    end = item.offset["end"]
    replacement = "改为其它表述"
    assert len(replacement) == len(FRAGMENT)  # 保证偏移仍指向同一段、不越界
    changed_doc = DOC[:start] + replacement + DOC[end:]
    ok, reason = verify_quote_at({DOC_ID: changed_doc}, item)
    assert ok is False
    _assert_fail(reason, "替换")


def test_boundary_paragraph_deleted_doc_missing() -> None:
    """段落被删：doc_id 已不在来源内存字典中。"""
    item = _item()
    ok, reason = verify_quote_at({}, item)
    assert ok is False
    _assert_fail(reason, "段落被删")


def test_boundary_paragraph_deleted_doc_empty() -> None:
    """段落被删：文档仍在但正文已清空。"""
    item = _item()
    ok, reason = verify_quote_at({DOC_ID: "   "}, item)
    assert ok is False
    _assert_fail(reason, "段落被删")


def test_mark_unselectable_degrades_only_failing_items() -> None:
    # good 指向未被改写的第二段，bad 指向被改写的第一段，两者共用同一 store
    good = _item("给予药物治疗")
    bad = _item()  # 默认指向 FRAGMENT，下面把它改成“原文被替换”场景
    start, end = bad.offset["start"], bad.offset["end"]
    replacement = "改为其它表述"
    assert len(replacement) == len(FRAGMENT)
    changed_doc = DOC[:start] + replacement + DOC[end:]

    result = mark_unselectable([good, bad], {DOC_ID: changed_doc})

    assert result == [good, bad]
    assert bad.selectable is False
    assert "替换" in bad.reason
    assert bad.status == STATUS_PENDING, "降级后状态保持 pending_review"

    assert good.selectable is True
    assert good.reason == ""
    assert good.status == STATUS_PENDING


def test_mark_unselectable_all_pass_keeps_items_unchanged() -> None:
    good = _item()
    mark_unselectable([good], {DOC_ID: DOC})
    assert good.selectable is True
    assert good.reason == ""
    assert good.status == STATUS_PENDING
