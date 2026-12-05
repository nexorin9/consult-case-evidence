"""制度要件判定：一条条款是不是「这条要求的依据」。

判定是**确定性**的：要件来自 ``rules/topics.py`` 里人工按官方条款拆解的要素表，
每一项都写清出处（文号 + 条款位置 + 原文摘录）。模型不参与这一步，
因此同一句话每次判定的结论都一样，判错了能回头查到是哪个要素没命中。

三档结论：

- ``basis``（构成依据）：全部必备要素命中，且未命中任何排除项；
- ``adjacent``（同主题但非依据）：命中主题锚点词，但要素不全或命中排除项；
- ``not_relevant``（不相关）：连主题锚点都没命中。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from ..rules.topics import Topic

VERDICT_BASIS = "basis"
VERDICT_ADJACENT = "adjacent"
VERDICT_NOT_RELEVANT = "not_relevant"

VERDICT_LABELS = {
    VERDICT_BASIS: "构成依据",
    VERDICT_ADJACENT: "同主题但非依据",
    VERDICT_NOT_RELEVANT: "不相关",
}


@dataclass(frozen=True)
class Verdict:
    """一条条款相对某个制度要件的判定结果。"""

    verdict: str
    matched: Dict[str, str]
    missing: Tuple[str, ...]
    excluded_by: Optional[str]
    reason: str

    @property
    def is_basis(self) -> bool:
        return self.verdict == VERDICT_BASIS

    @property
    def label(self) -> str:
        return VERDICT_LABELS.get(self.verdict, self.verdict)


def _first_hit(text: str, alternatives: Tuple[str, ...]) -> Optional[str]:
    for alt in alternatives:
        if alt in text:
            return alt
    return None


def judge(topic: Topic, text: str) -> Verdict:
    """判定一段文本相对 ``topic`` 的结论，并给出理由。"""
    matched: Dict[str, str] = {}
    missing: List[str] = []

    for element in topic.elements:
        hit = _first_hit(text, element.any_of)
        if hit is None:
            missing.append(element.label)
        else:
            matched[element.key] = hit

    anchor_hit = _first_hit(text, topic.anchor) if topic.anchor else None
    if topic.anchor and anchor_hit is None:
        missing.insert(0, "主题锚点")

    excluded_by: Optional[str] = None
    for exclude in topic.excludes:
        hit = _first_hit(text, exclude.any_of)
        if hit is not None:
            excluded_by = f"{exclude.label}（命中「{hit}」）"
            break

    if excluded_by is not None:
        reason = f"命中排除项：{excluded_by}，因此不作为该要件的依据"
        verdict = VERDICT_ADJACENT if anchor_hit else VERDICT_NOT_RELEVANT
        return Verdict(verdict, matched, tuple(missing), excluded_by, reason)

    if not missing:
        detail = "、".join(f"{el.label}={matched[el.key]}" for el in topic.elements if el.key in matched)
        reason = f"必备要素齐备：{detail}"
        return Verdict(VERDICT_BASIS, matched, (), None, reason)

    reason = f"缺少必备要素：{'、'.join(missing)}"
    verdict = VERDICT_ADJACENT if anchor_hit else VERDICT_NOT_RELEVANT
    return Verdict(verdict, matched, tuple(missing), None, reason)
