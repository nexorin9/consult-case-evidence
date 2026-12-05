"""主索引歧义：拒绝自动择一，人工指定留审计，候选为空报错。"""

from __future__ import annotations

from pathlib import Path

import pytest

from consult_evidence.merge.ambiguity import (
    AmbiguityError,
    MasterIndexMissingError,
    resolve_master_index,
)

# 禁用兜底字样用拼接构造，避免在被测代码或测试里出现这些字面串
_BANNED_A = "最近" + "一次"
_BANNED_B = "最新" + "就诊"


def _candidates() -> list[dict]:
    return [
        {"index": 0, "visit_no": "V20240101", "master_index": "M1"},
        {"index": 1, "visit_no": "V20240601", "master_index": "M2"},
    ]


def test_multiple_candidates_raise_with_candidate_list() -> None:
    """多条互斥主索引 -> AmbiguityError，并列出全部候选。"""
    with pytest.raises(AmbiguityError) as exc:
        resolve_master_index("P001", _candidates())
    assert len(exc.value.candidates) == 2
    msg = str(exc.value)
    assert "V20240101" in msg and "V20240601" in msg
    assert "chosen_index" in msg
    assert _BANNED_A not in msg and _BANNED_B not in msg


def test_source_contains_no_automatic_fallback_words() -> None:
    """代码级断言：实现里绝不出现按新旧择一的兜底字样。"""
    src = (
        Path(__file__).resolve().parents[1]
        / "src/consult_evidence/merge/ambiguity.py"
    ).read_text(encoding="utf-8")
    assert _BANNED_A not in src
    assert _BANNED_B not in src


def test_human_chosen_index_recovers_and_writes_audit() -> None:
    """人工指定 chosen_index -> 返回所选候选并记一条审计事件。"""
    audit: list = []
    chosen = resolve_master_index("P001", _candidates(), chosen_index=1, audit_sink=audit)
    assert chosen["visit_no"] == "V20240601"
    assert len(audit) == 1
    assert audit[0]["event"] == "master_index_chosen"
    assert audit[0]["chosen_index"] == 1
    assert audit[0]["candidate_count"] == 2
    assert audit[0]["actor"] == "human"


def test_invalid_chosen_index_is_rejected() -> None:
    """越界的 chosen_index 不静默退化为择一。"""
    with pytest.raises(ValueError):
        resolve_master_index("P001", _candidates(), chosen_index=99)


def test_empty_candidates_raise_missing_error() -> None:
    """无候选是数据缺失，不是可选项。"""
    with pytest.raises(MasterIndexMissingError):
        resolve_master_index("P002", [])


def test_single_candidate_returns_without_ambiguity() -> None:
    """仅一条候选无歧义，直接返回，不产审计。"""
    audit: list = []
    chosen = resolve_master_index("P003", [_candidates()[0]], audit_sink=audit)
    assert chosen["visit_no"] == "V20240101"
    assert audit == []
