"""证据数据模型：可勾选集合的筛选与无效证据异常。

本模块不重新定义证据结构，统一从 ``types.EvidenceItem`` re-export，
保证全工程只有一份证据条目定义，避免字段漂移。
"""

from __future__ import annotations

from typing import List

from ..types import EvidenceItem

__all__ = ["EvidenceItem", "InvalidEvidence", "selectable_items"]


class InvalidEvidence(ValueError):
    """证据条目不满足可提交条件时抛出。

    典型触发场景：试图把结构不完整（缺 offset / quote_hash）或已被判为
    不可勾选的条目纳入提交载荷。继承 ``ValueError`` 便于上层统一归类。
    """


def selectable_items(items: List[EvidenceItem]) -> List[EvidenceItem]:
    """只返回既可勾选、又结构完整的证据条目。

    两道门槛缺一不可：

    - ``structurally_valid()``：offset 区间合法且带 quote_hash，能指回原文；
    - ``selectable``：未被回查判定为不可勾选（见 ``verify.mark_unselectable``）。

    只读筛选，不修改入参条目，保持顺序。
    """
    return [item for item in items if item.structurally_valid() and item.selectable]
