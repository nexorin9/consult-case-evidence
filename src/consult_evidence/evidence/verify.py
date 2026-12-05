"""证据出处回查：按 offset 指回内存中的原文并核对指纹。

回查是确定性的，只读 ``source_store``（``{doc_id: 原文}``）这一个内存来源，
不重新出站访问任何院内系统。任何一处边界不满足，都返回 ``(False, 可读原因)``
而不是抛异常——上游据此把条目降级为不可勾选，由人工复核。
"""

from __future__ import annotations

from typing import Dict, List, Tuple

from .quote import quote_hash
from ..types import EvidenceItem

__all__ = ["compute_quote_hash", "verify_quote_at", "mark_unselectable"]


def compute_quote_hash(doc_text: str, start: int, end: int) -> str:
    """对原文 ``[start, end)`` 片段计算引文指纹。

    复用 ``evidence.quote.quote_hash``（NFC 归一 + 去首尾空白后 sha256），
    与写入条目时的算法完全一致，保证同一段正文算出同一指纹。
    Python 切片对越界区间只会截断而不会抛错，因此本函数本身是安全的；
    边界判定由 ``verify_quote_at`` 在调用前完成。
    """
    return quote_hash(doc_text[start:end])


def verify_quote_at(
    source_store: Dict[str, str], item: EvidenceItem
) -> Tuple[bool, str]:
    """按条目 offset 在内存原文中回查引文，返回 ``(ok, reason)``。

    ``source_store`` 为 ``{doc_id: 原文全文}``。覆盖五类边界，全部返回
    ``(False, 可读原因)``，不抛异常；通过时返回 ``(True, "")``：

    1. offset 为空/无效（缺端点、倒挂、零长）；
    2. offset 越界（超出原文长度）；
    3. 越段落边界（区间横跨换行，指回的不止一个段落）；
    4. 段落被删（doc_id 不在来源中、正文已空或区间指向空白）；
    5. 原文被替换（区间指纹与条目记录不一致）。
    """
    start = item.offset.get("start")
    end = item.offset.get("end")

    # 1) offset 为空或无效：端点缺失、倒挂或零长，区间不构成片段。
    if start is None or end is None or start < 0 or end <= start:
        return False, (
            f"offset 为空或无效：区间 [{start}, {end}) 不构成有效的原文片段"
        )

    doc_id = item.doc_id
    if doc_id not in source_store:
        # 4) 段落（整篇出处）已从来源移除，无从回查。
        return False, f"段落被删：出处文档「{doc_id}」已从来源中移除，无法回查原文"

    doc_text = source_store[doc_id]
    if not doc_text.strip():
        return False, f"段落被删：出处文档「{doc_id}」正文已空，无法回查原文"

    # 2) offset 越界：起点或终点落在原文之外。
    if start >= len(doc_text) or end > len(doc_text):
        return False, (
            f"offset 越界：区间 [{start}, {end}) 超出原文长度 {len(doc_text)}"
        )

    fragment = doc_text[start:end]

    # 3) 越段落边界：区间跨过换行，不能指回单一段落原文。
    if "\n" in fragment:
        return False, "越段落边界：区间横跨段落分隔，不能指回单一段落原文"

    # 4) 段落被删后残留空白：区间非空但回查到的是空白内容。
    if not fragment.strip():
        return False, "段落被删：区间指向空白内容，原文段落可能已被删除"

    # 5) 原文被替换：区间正文可定位，但指纹与记录不符。
    actual = compute_quote_hash(doc_text, start, end)
    if actual != item.quote_hash:
        return False, (
            f"原文被替换：回查指纹 {actual[:16]}… 与记录指纹 "
            f"{item.quote_hash[:16]}… 不一致"
        )

    return True, ""


def mark_unselectable(
    items: List[EvidenceItem], store: Dict[str, str]
) -> List[EvidenceItem]:
    """把回查失败的条目标记为不可勾选。

    失败条目：``selectable=False``、``reason`` 写入可读回查原因，
    ``status`` 保持原值（新建条目即 pending_review），不推进到已确认。
    回查通过的条目保持原样。原地修改并返回同一列表，保持顺序。
    """
    for item in items:
        ok, reason = verify_quote_at(store, item)
        if not ok:
            item.selectable = False
            item.reason = reason
            # status 保持 pending_review，不因降级而进入已确认/已提交。
    return items
