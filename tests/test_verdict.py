"""要件判定：basis / adjacent / not_relevant 三档的判据与理由都要说得清。"""

from __future__ import annotations

import pytest

from consult_evidence.evidence.verdict import (
    VERDICT_ADJACENT,
    VERDICT_BASIS,
    VERDICT_NOT_RELEVANT,
    judge,
)
from consult_evidence.rules.topics import TOPICS, TOPICS_BY_ID, get_topic

DEADLINE_CLAUSE = (
    "2.按病情紧急程度，会诊分为急会诊和普通会诊。机构内急会诊应当在会诊请求发出后10分钟内到位，"
    "普通会诊应当在会诊发出后24小时内完成。"
)


def test_basis_requires_all_elements() -> None:
    topic = get_topic("consult_time_limit")
    verdict = judge(topic, DEADLINE_CLAUSE)
    assert verdict.verdict == VERDICT_BASIS
    assert verdict.missing == ()
    assert verdict.matched["deadline"]
    assert "必备要素齐备" in verdict.reason


def test_missing_element_downgrades_to_adjacent() -> None:
    topic = get_topic("consult_time_limit")
    verdict = judge(topic, "3.医疗机构应当统一会诊单格式及填写规范，明确各类会诊的具体流程。")
    assert verdict.verdict == VERDICT_ADJACENT
    assert "时限数值" in verdict.missing


def test_exclude_wins_over_elements() -> None:
    """命中排除项即不得作为依据，哪怕其它要素都齐。"""
    topic = get_topic("consult_time_limit")
    verdict = judge(
        topic,
        "机构外急会诊应当在会诊请求发出后10分钟内到位，普通会诊24小时内完成。",
    )
    assert verdict.verdict == VERDICT_ADJACENT
    assert verdict.excluded_by is not None
    assert "机构外" in verdict.excluded_by


def test_anchor_missing_is_not_relevant() -> None:
    topic = get_topic("consult_time_limit")
    verdict = judge(topic, "4.工作日每天至少查房2次，24小时内查房一次。")
    assert verdict.verdict == VERDICT_NOT_RELEVANT


def test_every_topic_has_citation() -> None:
    """每条要件都要有文号与条款出处——没有出处的规则不允许进表。"""
    for topic in TOPICS:
        assert topic.source_doc_no, f"{topic.id} 缺文号"
        assert topic.source_locator, f"{topic.id} 缺条款位置"
        assert topic.source_quote, f"{topic.id} 缺原文摘录"
        assert topic.elements, f"{topic.id} 没有要素"


def test_unknown_topic_raises() -> None:
    with pytest.raises(KeyError):
        get_topic("no_such_topic")
    assert "consult_time_limit" in TOPICS_BY_ID
