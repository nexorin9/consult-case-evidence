"""会诊申请载荷组装：确认证据 → spec 字段对齐的 POST body。

与 spec.md「写」方向逐项对齐：

- 顶层字段 ``patient_ref / visit_no / mdt_slot / chief_complaint / agenda / evidence_refs``；
- 每条 ``evidence_refs`` 含 ``source / doc_id / offset / quote_hash``，
  另附截断到 200 字的 ``claim`` 摘要——只带结论草稿的短摘要，
  绝不复制大段原文；
- 只有**人工确认**（``status == confirmed``）且结构完整（可回查）的条目才进载荷；
- agenda 每条话题的 ``evidence_refs`` 必须指回顶层引用，
  悬空即 ``AssemblyError`` 并在消息中**点名**该引用，不做「找不到就算了」。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Union

from ..types import STATUS_CONFIRMED, EvidenceItem

__all__ = ["AssemblyError", "build_payload", "CLAIM_MAX_CHARS"]

#: claim 摘要上限（字）。超出直接截断，不追加省略号，避免复制长原文。
CLAIM_MAX_CHARS = 200


class AssemblyError(ValueError):
    """载荷组装失败。``dangling`` 记录被点名的悬空引用。"""

    def __init__(self, message: str, *, dangling: Any = None) -> None:
        self.dangling = dangling
        super().__init__(message)


def _truncate(text: Any, limit: int = CLAIM_MAX_CHARS) -> str:
    """把结论草稿截到 ``limit`` 字；None / 空值统一成空串。"""
    return (str(text) if text is not None else "")[:limit]


def _ref_keys(ref: Dict[str, Any]) -> set:
    """一条引用可被 agenda 指认的键集合（指纹 / doc_id / 复合定位串）。"""
    keys = set()
    quote_hash = ref.get("quote_hash")
    doc_id = ref.get("doc_id")
    if quote_hash:
        keys.add(str(quote_hash))
    if doc_id:
        keys.add(str(doc_id))
    offset = ref.get("offset") or {}
    if isinstance(offset, dict):
        start, end = offset.get("start"), offset.get("end")
    else:  # 兼容 (start, end) 元组
        start, end = (tuple(offset) + (None, None))[:2]  # type: ignore[assignment]
    if doc_id and start is not None and end is not None:
        keys.add(f"{ref.get('source', '')}|{doc_id}|{start}|{end}")
    return keys


def _candidate_keys(value: Any) -> set:
    """agenda 中一个引用值可以是字符串 ID，也可以是完整引用对象。"""
    if isinstance(value, dict):
        return _ref_keys(value)
    if value is None:
        return set()
    return {str(value)}


def build_payload(
    patient_ref: str,
    visit_no: str,
    mdt_slot: str,
    chief_complaint: str,
    items: Sequence[EvidenceItem],
    agenda_topics: Optional[Sequence[Union[str, Dict[str, Any]]]] = None,
) -> Dict[str, Any]:
    """组装会诊申请载荷。

    参数
    ----
    items:
        候选证据。只收 ``status == confirmed`` 且 ``structurally_valid()``
        的条目；未确认 / 结构不完整（缺 offset 或 quote_hash）的一律排除。
    agenda_topics:
        议程话题。元素可为字符串（话题名），或
        ``{"topic": str, "evidence_refs": [...]}`` 字典以显式指定引用。
        字符串话题默认引用全部已确认证据；每个显式引用都必须命中顶层
        ``evidence_refs``，否则抛 ``AssemblyError``。

    返回
    ----
    与 spec 对齐的 POST body 字典。
    """
    confirmed = [
        item
        for item in (items or [])
        if item.status == STATUS_CONFIRMED and item.structurally_valid()
    ]

    refs: List[Dict[str, Any]] = []
    for item in confirmed:
        ref = item.ref().to_dict()  # source / doc_id / offset / quote_hash
        ref["claim"] = _truncate(item.claim)
        refs.append(ref)

    # 顶层可被引用的标识全集（指纹 + doc_id + 复合定位），用于悬空检测。
    valid_keys: set = set()
    for ref in refs:
        valid_keys |= _ref_keys(ref)
    default_ref_ids = [r["quote_hash"] for r in refs if r.get("quote_hash")]

    topics: Sequence[Union[str, Dict[str, Any]]] = (
        agenda_topics if agenda_topics is not None else []
    )
    agenda: List[Dict[str, Any]] = []
    for topic in topics:
        if isinstance(topic, dict):
            topic_name = str(topic.get("topic", ""))
            agenda_refs = list(topic.get("evidence_refs") or [])
        else:
            topic_name = str(topic)
            agenda_refs = list(default_ref_ids)

        for value in agenda_refs:
            if not (_candidate_keys(value) & valid_keys):
                shown = value.get("quote_hash") if isinstance(value, dict) else value
                raise AssemblyError(
                    f"议程「{topic_name}」引用了不存在的证据「{shown}」："
                    "顶层 evidence_refs 中找不到该引用，请检查 doc_id / quote_hash",
                    dangling=shown,
                )

        agenda.append({"topic": topic_name, "evidence_refs": agenda_refs})

    return {
        "patient_ref": patient_ref,
        "visit_no": visit_no,
        "mdt_slot": mdt_slot,
        "chief_complaint": chief_complaint,
        "agenda": agenda,
        "evidence_refs": refs,
    }
