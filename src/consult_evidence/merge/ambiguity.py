"""主索引歧义处理：宁可拒绝，也不替人挑一个就诊当主索引。

院内同一患者可能有多条互斥主索引（多次住院/多个病案号）。当候选项不止一条时，
系统一律抛错并列清候选，交给人工用 ``chosen_index`` 指定；绝不按时间新旧
自动兜底——那等于替临床决定「哪次就诊算数」，是证据链里最危险的一类越权。

空候选是数据缺失，不是可选项，抛 ``MasterIndexMissingError``。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence


class AmbiguityError(Exception):
    """多条互斥主索引，需人工指定；候选清单随异常一起交出。"""

    def __init__(self, message: str, candidates: List[dict]) -> None:
        super().__init__(message)
        self.candidates = list(candidates)


class MasterIndexMissingError(Exception):
    """一条主索引候选都没有，无法继续归并。"""


def _candidate_label(candidate: Dict[str, Any], index: int) -> str:
    """候选的可读标识，只取非明细字段（就诊号/主索引号）。"""
    visit = candidate.get("visit_no") or candidate.get("index") or index
    master = candidate.get("master_index") or candidate.get("id") or ""
    return f"[{index}] visit_no={visit}" + (f" master_index={master}" if master else "")


def _select_by_index(candidates: Sequence[Dict[str, Any]], chosen_index: Any) -> Dict[str, Any]:
    """按人工给出的下标或候选标识选出唯一候选。"""
    if isinstance(chosen_index, bool):
        raise ValueError("chosen_index 必须是候选下标或候选标识，不能是布尔值")
    if isinstance(chosen_index, int) and 0 <= chosen_index < len(candidates):
        return candidates[chosen_index]
    for index, candidate in enumerate(candidates):
        if chosen_index in (
            candidate.get("index"),
            candidate.get("id"),
            candidate.get("master_index"),
        ):
            return candidate
    raise ValueError(f"chosen_index={chosen_index!r} 不在候选范围内")


def resolve_master_index(
    patient_ref: str,
    candidates: List[dict],
    *,
    chosen_index: Optional[Any] = None,
    audit_sink: Optional[list] = None,
) -> dict:
    """确定唯一主索引。

    - 候选为空 -> ``MasterIndexMissingError``；
    - 未指定且候选多条 -> ``AmbiguityError``，列出全部候选，不做任何自动选择；
    - 人工传 ``chosen_index`` -> 返回所选候选，并向 ``audit_sink`` 记一条审计事件；
    - 仅一条候选 -> 直接返回（无歧义）。
    """
    if not candidates:
        raise MasterIndexMissingError(
            f"患者 {patient_ref} 未提供任何主索引候选，无法归并；请补齐候选或人工指定。"
        )

    if chosen_index is not None:
        chosen = _select_by_index(candidates, chosen_index)
        if audit_sink is not None:
            audit_sink.append(
                {
                    "event": "master_index_chosen",
                    "patient_ref": patient_ref,
                    "chosen_index": chosen_index,
                    "candidate_count": len(candidates),
                    "actor": "human",
                    "detail": "人工指定主索引，系统未自动选择",
                }
            )
        return chosen

    if len(candidates) > 1:
        labels = ", ".join(_candidate_label(c, i) for i, c in enumerate(candidates))
        raise AmbiguityError(
            f"患者 {patient_ref} 存在 {len(candidates)} 条互斥主索引：{labels}；"
            "请人工指定 chosen_index，系统不自动择一。",
            candidates,
        )

    return candidates[0]


__all__ = [
    "AmbiguityError",
    "MasterIndexMissingError",
    "resolve_master_index",
]
