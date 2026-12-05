"""F 组上下文管理测试：3 轮不丢、换病人清空、超轮留摘要、落盘无明细。"""

from __future__ import annotations

import json

from consult_evidence.agent.context import ContextManager
from consult_evidence.common import contains_patient_identifier
from consult_evidence.events import SessionStore


def make_manager():
    store = SessionStore(operator_id="doc-1", operator_role="attending")
    return ContextManager(store), store


def test_three_turns_are_preserved_verbatim():
    manager, store = make_manager()
    for i in range(3):
        manager.append_turn(f"问题{i}", f"回答{i}")

    assert store.get("ask_history") == [
        {"question": "问题0", "answer": "回答0"},
        {"question": "问题1", "answer": "回答1"},
        {"question": "问题2", "answer": "回答2"},
    ]
    assert manager.snapshot()["ask_turns"] == 3
    assert manager.summaries() == []


def test_switch_patient_clears_everything_but_global_role():
    manager, store = make_manager()
    manager.append_turn("旧问题", "旧回答")
    store.set("selected", [{"doc_id": "D1"}])
    store.set("degraded", True)

    manager.switch_patient("PAT-2")

    snapshot = manager.snapshot()
    assert snapshot["current_patient"] == "PAT-2"
    assert snapshot["ask_turns"] == 0
    assert snapshot["selected_count"] == 0
    assert snapshot["degraded"] is False
    assert snapshot["operator_id"] == "doc-1"
    assert store.get("operator_role") == "attending"  # 全局角色保留
    assert manager.summaries() == []


def test_more_than_keep_turns_keeps_only_summaries():
    manager, store = make_manager()
    for i in range(5):
        manager.append_turn(f"问题{i}", f"回答{i}", keep=3)

    assert store.get("ask_history") == [
        {"question": "问题2", "answer": "回答2"},
        {"question": "问题3", "answer": "回答3"},
        {"question": "问题4", "answer": "回答4"},
    ]
    summaries = manager.summaries()
    assert len(summaries) == 2
    assert all("问:" in s and "答:" in s for s in summaries)
    assert "问题0" in summaries[0] and "问题1" in summaries[1]


def test_persisted_snapshot_has_no_patient_identifiers():
    manager, store = make_manager()
    manager.append_turn("患者姓名: 张三 的主诉？", "病人姓名：李四，电话 13800138000")
    store.set("selected", [{"doc_id": "D1", "claim": "患者姓名: 王伟"}])
    manager.switch_patient("PAT-9")

    snapshot = manager.snapshot()
    serialized = json.dumps(snapshot, ensure_ascii=False)

    assert not contains_patient_identifier(serialized)
    for token in ("张三", "李四", "王伟", "13800138000"):
        assert token not in serialized
    # 落盘视图只有计数与指纹类字段，不回灌正文或追问原文
    assert "question" not in serialized and "answer" not in serialized
    assert "claim" not in serialized
